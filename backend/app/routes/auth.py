"""Authentication, role signup, OTP, Google Sign-In, guest SOS OTP, preferences & consent."""

from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, session
from flask_wtf.csrf import generate_csrf

from app.services.dynamodb_service import (
    find_user_by_email,
    find_user_by_google_sub,
    find_user_by_phone,
    get_setting,
)
from app.services.google_auth_service import verify_google_id_token
from app.utils.geo import encode_geohash
from app.utils.security import (
    generate_otp_code,
    get_client_ip,
    hash_otp,
    hash_password,
    is_demo_mode,
    require_auth,
    verify_otp_hash,
    verify_password,
)
from app.utils.validation import (
    PUBLIC_ROLES,
    clean_text,
    normalize_email,
    normalize_phone,
    validate_blood_group,
    validate_coords,
    validate_language,
    validate_password,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")

# Per-IP sliding window for OTP sends (process-local; pair with Redis/WAF in multi-node prod)
_ip_otp_lock = threading.RLock()
_ip_otp_hits: dict[str, list[float]] = {}

# Per-email failed login throttling
_login_fail_lock = threading.RLock()
_login_fails: dict[str, list[float]] = {}


def _check_ip_otp_limit(ip: str, max_hits: int, window_sec: int = 900) -> bool:
    now = time.time()
    with _ip_otp_lock:
        hits = [t for t in _ip_otp_hits.get(ip, []) if now - t < window_sec]
        if len(hits) >= max_hits:
            _ip_otp_hits[ip] = hits
            return False
        hits.append(now)
        _ip_otp_hits[ip] = hits
        return True


def _check_login_throttle(key: str, max_fails: int = 7, window_sec: int = 900) -> bool:
    now = time.time()
    with _login_fail_lock:
        fails = [t for t in _login_fails.get(key, []) if now - t < window_sec]
        _login_fails[key] = fails
        return len(fails) < max_fails


def _record_login_fail(key: str) -> None:
    with _login_fail_lock:
        _login_fails.setdefault(key, []).append(time.time())


def _clear_login_fail(key: str) -> None:
    with _login_fail_lock:
        _login_fails.pop(key, None)


def _public_user(user: dict) -> dict:
    return {
        "user_id": user["user_id"],
        "name": user.get("name", ""),
        "role": user.get("role", "recipient"),
        "email": user.get("email"),
        "phone_e164": user.get("phone_e164"),
        "city": user.get("city", ""),
        "organization_name": user.get("organization_name"),
        "language": user.get("language", "en"),
        "high_contrast": bool(user.get("high_contrast", False)),
        "large_text": bool(user.get("large_text", False)),
        "sms_consent": bool(user.get("sms_consent", False)),
        "consent_location": bool(user.get("consent_location_at")),
        "consent_health": bool(user.get("consent_health_at")),
        "auth_provider": user.get("auth_provider", "local"),
    }


def _set_user_session(user: dict) -> None:
    session.clear()
    session["user_id"] = user["user_id"]
    session["role"] = user["role"]
    session["language"] = user.get("language", "en")
    session["user_name"] = user.get("name", "")
    session.permanent = True


@auth_bp.route("/csrf", methods=["GET"])
def get_csrf_token():
    return jsonify({"csrf_token": generate_csrf()})


@auth_bp.route("/config", methods=["GET"])
def get_public_config():
    repo = current_app.extensions["repo"]
    demo = is_demo_mode()
    return jsonify(
        {
            "demo_mode": demo,
            "blood_bank_name": get_setting(repo, "blood_bank_name", current_app.config["BLOOD_BANK_NAME"]),
            "blood_bank_city": get_setting(repo, "blood_bank_city", current_app.config["BLOOD_BANK_CITY"]),
            "blood_bank_phone": get_setting(repo, "blood_bank_phone", current_app.config["BLOOD_BANK_PHONE"]),
            "eligibility_gap_days": int(
                get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"])
            ),
            "enabled_languages": get_setting(
                repo, "enabled_languages", list(current_app.config["SUPPORTED_LANGUAGES"])
            ),
            "google_client_id": current_app.config.get("GOOGLE_CLIENT_ID", ""),
            "google_demo_enabled": demo and not bool(current_app.config.get("GOOGLE_CLIENT_ID")),
            "chatbot_provider": current_app.config.get("CHATBOT_PROVIDER", "rule"),
            "sms_provider": "demo" if demo else current_app.config.get("SMS_PROVIDER", "sns"),
        }
    )


@auth_bp.route("/me", methods=["GET"])
def get_me():
    uid = session.get("user_id")
    if uid:
        repo = current_app.extensions["repo"]
        user = repo.get_item("users", uid)
        if user:
            data = _public_user(user)
            if user.get("role") == "donor":
                profile = repo.get_item("donor_profiles", uid)
                if profile:
                    data["donor_profile"] = {
                        "blood_group": profile.get("blood_group"),
                        "available": bool(profile.get("available")),
                        "next_eligible_date": profile.get("next_eligible_date"),
                        "donation_count": int(profile.get("donation_count", 0)),
                        "card_token": profile.get("card_token"),
                    }
            return jsonify({"authenticated": True, "user": data})
        session.clear()

    guest_phone = session.get("guest_verified_phone")
    return jsonify(
        {
            "authenticated": False,
            "guest_verified": bool(guest_phone),
            "guest_phone": guest_phone,
            "language": session.get("language", "en"),
        }
    )


@auth_bp.route("/preferences", methods=["PATCH"])
def update_preferences():
    payload = request.get_json(silent=True) or {}
    lang = validate_language(payload.get("language")) if "language" in payload else None
    if lang:
        session["language"] = lang

    uid = session.get("user_id")
    if not uid:
        return jsonify({"ok": True, "language": session.get("language", "en")})

    repo = current_app.extensions["repo"]
    updates = {}
    if lang:
        updates["language"] = lang
    if "high_contrast" in payload:
        updates["high_contrast"] = bool(payload["high_contrast"])
    if "large_text" in payload:
        updates["large_text"] = bool(payload["large_text"])
    if "sms_consent" in payload:
        updates["sms_consent"] = bool(payload["sms_consent"])
    if payload.get("consent_location") is True:
        updates["consent_location_at"] = datetime.now(timezone.utc).isoformat()
    if payload.get("consent_health") is True:
        updates["consent_health_at"] = datetime.now(timezone.utc).isoformat()

    user = repo.update_item("users", uid, updates)
    return jsonify({"ok": True, "user": _public_user(user) if user else None})


@auth_bp.route("/signup/<role>", methods=["POST"])
def signup_public_role(role: str):
    role_clean = (role or "").strip().lower()
    if role_clean == "admin" or role_clean not in PUBLIC_ROLES:
        current_app.extensions["audit"].log(
            "signup_forbidden_role",
            ip=get_client_ip(request),
            details={"attempted_role": role_clean},
        )
        return (
            jsonify(
                {
                    "error": "Admin accounts cannot be created from public pages.",
                    "code": "admin_signup_forbidden",
                }
            ),
            403,
        )

    payload = request.get_json(silent=True) or {}
    name = clean_text(payload.get("name"), 120)
    email = normalize_email(payload.get("email"))
    phone = normalize_phone(payload.get("phone"))
    password = payload.get("password")
    city = clean_text(payload.get("city"), 80)
    language = validate_language(payload.get("language", session.get("language", "en")))

    if not name or len(name) < 2:
        return jsonify({"error": "Please enter your full name (or hospital name)."}), 400
    if not email and not phone:
        return jsonify({"error": "Please provide a valid email address or mobile number."}), 400
    if payload.get("email") and not email:
        return jsonify({"error": "Invalid email address."}), 400
    if payload.get("phone") and not phone:
        return jsonify({"error": "Invalid mobile number. Use 10 digits or +91 format."}), 400

    pw_ok, pw_err = validate_password(password)
    if not pw_ok:
        return jsonify({"error": pw_err}), 400

    consent_location = bool(payload.get("consent_location"))
    consent_health = bool(payload.get("consent_health"))
    sms_consent = bool(payload.get("sms_consent", False))

    lat, lng = validate_coords(payload.get("lat"), payload.get("lng"))
    if (lat is not None or lng is not None) and not consent_location:
        return jsonify({"error": "Location consent is required before saving coordinates."}), 400

    donor_blood_group = None
    if role_clean == "donor":
        donor_blood_group = validate_blood_group(payload.get("blood_group"))
        if not donor_blood_group:
            return jsonify({"error": "Please select your blood group."}), 400
        if not consent_health:
            return jsonify({"error": "Please give consent before saving health/donation details."}), 400

    repo = current_app.extensions["repo"]
    if email and find_user_by_email(repo, email):
        return jsonify({"error": "An account with this email already exists."}), 409
    if phone and find_user_by_phone(repo, phone):
        return jsonify({"error": "An account with this mobile number already exists."}), 409

    now_iso = datetime.now(timezone.utc).isoformat()
    uid = f"USR-{uuid.uuid4().hex[:10].upper()}"
    user_record = {
        "user_id": uid,
        "name": name,
        "email": email,
        "phone_e164": phone,
        "password_hash": hash_password(password),
        "role": role_clean,
        "auth_provider": "local",
        "language": language,
        "city": city,
        "sms_consent": sms_consent,
        "consent_location_at": now_iso if consent_location else None,
        "consent_health_at": now_iso if consent_health else None,
        "high_contrast": bool(payload.get("high_contrast", False)),
        "large_text": bool(payload.get("large_text", False)),
        "status": "active",
        "created_at": now_iso,
    }

    if role_clean == "hospital":
        user_record["organization_name"] = clean_text(payload.get("organization_name") or name, 140)
        user_record["license_id"] = clean_text(payload.get("license_id"), 60)

    repo.put_item("users", user_record)

    if role_clean == "donor":
        last_don = clean_text(payload.get("last_donation_date"), 16) or None
        gap_days = int(
            get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"])
        )
        next_elig = None
        is_avail = True
        if last_don:
            try:
                from datetime import date

                last_d = date.fromisoformat(last_don)
                next_elig = (last_d + timedelta(days=gap_days)).isoformat()
                is_avail = date.fromisoformat(next_elig) <= date.today()
            except ValueError:
                last_don = None
        gh = encode_geohash(lat, lng, 5) if (lat is not None and lng is not None and consent_location) else "00000"
        repo.put_item(
            "donor_profiles",
            {
                "user_id": uid,
                "name": name,
                "blood_group": donor_blood_group,
                "city": city,
                "lat": lat if consent_location else None,
                "lng": lng if consent_location else None,
                "geohash": gh,
                "available": is_avail,
                "avail_geo_key": f"{'YES' if is_avail else 'NO'}#{gh}",
                "last_donation_date": last_don,
                "next_eligible_date": next_elig,
                "donation_count": 0,
                "sms_alert_consent": sms_consent,
                "consent_location_at": now_iso if consent_location else None,
                "consent_health_at": now_iso,
                "card_token": f"CARD-{uuid.uuid4().hex[:8].upper()}",
                "updated_at": now_iso,
            },
        )

    _set_user_session(user_record)
    current_app.extensions["audit"].log(
        "user_signup",
        actor_id=uid,
        actor_role=role_clean,
        target_type="user",
        target_id=uid,
        ip=get_client_ip(request),
        details={"auth_provider": "local", "city": city},
    )
    return jsonify({"ok": True, "user": _public_user(user_record)}), 201


@auth_bp.route("/login", methods=["POST"])
def login_email_password():
    payload = request.get_json(silent=True) or {}
    email = normalize_email(payload.get("email"))
    password = payload.get("password") or ""
    if not email or not password:
        return jsonify({"error": "Email and password are required."}), 400

    throttle_key = f"{get_client_ip(request)}:{email}"
    if not _check_login_throttle(throttle_key):
        current_app.extensions["audit"].log(
            "login_rate_limited", ip=get_client_ip(request), details={"email": email}
        )
        return jsonify({"error": "Too many failed attempts. Try again in 15 minutes."}), 429

    repo = current_app.extensions["repo"]
    user = find_user_by_email(repo, email)
    if not user or not verify_password(user.get("password_hash", ""), password):
        _record_login_fail(throttle_key)
        current_app.extensions["audit"].log(
            "login_failed", ip=get_client_ip(request), details={"email": email}
        )
        return jsonify({"error": "Invalid email or password."}), 401

    if user.get("status") == "disabled":
        return jsonify({"error": "This account is currently disabled."}), 403

    _clear_login_fail(throttle_key)
    _set_user_session(user)
    current_app.extensions["audit"].log(
        "login_success",
        actor_id=user["user_id"],
        actor_role=user["role"],
        ip=get_client_ip(request),
        details={"method": "password"},
    )
    return jsonify({"ok": True, "user": _public_user(user)})


@auth_bp.route("/otp/send", methods=["POST"])
def send_otp():
    payload = request.get_json(silent=True) or {}
    phone = normalize_phone(payload.get("phone"))
    purpose = clean_text(payload.get("purpose", "login"), 20).lower()
    if purpose not in {"login", "guest_sos", "signup"}:
        return jsonify({"error": "Invalid OTP purpose."}), 400
    if not phone:
        return jsonify({"error": "Please enter a valid mobile number (10 digits or +91...)."}), 400

    ip = get_client_ip(request)
    if not _check_ip_otp_limit(ip, current_app.config["OTP_MAX_SENDS_PER_IP_15M"]):
        current_app.extensions["audit"].log(
            "otp_ip_rate_limited", ip=ip, details={"purpose": purpose}
        )
        return jsonify({"error": "Too many OTP requests from this network. Please wait 15 minutes."}), 429

    repo = current_app.extensions["repo"]
    now = int(time.time())
    existing = repo.get_item("otp_codes", phone, purpose)
    window_start = int(existing.get("window_start", now)) if existing else now
    resend_count = int(existing.get("resend_count", 0)) if existing else 0
    if now - window_start > 900:
        window_start = now
        resend_count = 0

    if resend_count >= current_app.config["OTP_MAX_SENDS_PER_DEST_15M"]:
        current_app.extensions["audit"].log(
            "otp_dest_rate_limited", ip=ip, details={"phone": phone, "purpose": purpose}
        )
        return jsonify({"error": "Maximum OTPs sent for this number. Please try again in 15 minutes."}), 429

    code = generate_otp_code(6)
    otp_record = {
        "destination": phone,
        "purpose": purpose,
        "code_hash": hash_otp(phone, purpose, code, current_app.config["SECRET_KEY"]),
        "attempts": 0,
        "resend_count": resend_count + 1,
        "window_start": window_start,
        "expires_at": now + int(current_app.config["OTP_EXPIRY_SECONDS"]),
    }
    repo.put_item("otp_codes", otp_record)

    sms_text = f"BloodBridge OTP: {code}. Valid for 5 minutes. Do not share this code with anyone."
    sms_res = current_app.extensions["sms"].send_sms(
        phone, sms_text, purpose=f"otp_{purpose}", metadata={"purpose": purpose}
    )

    current_app.extensions["audit"].log(
        "otp_sent",
        ip=ip,
        details={"purpose": purpose, "provider": sms_res.get("provider"), "demo": bool(sms_res.get("demo"))},
    )

    resp = {
        "ok": True,
        "phone": phone,
        "purpose": purpose,
        "expires_in_seconds": int(current_app.config["OTP_EXPIRY_SECONDS"]),
        "provider": sms_res.get("provider"),
    }
    # Strictly only expose demo_otp in non-production Demo Mode
    if is_demo_mode():
        resp["demo_otp"] = code
        resp["demo_notice"] = "Demo mode: SMS is simulated locally (no cost)."
    elif not sms_res.get("sent"):
        return jsonify({"error": "Could not send SMS right now. Please call the blood bank."}), 502

    return jsonify(resp)


@auth_bp.route("/otp/verify", methods=["POST"])
def verify_otp():
    payload = request.get_json(silent=True) or {}
    phone = normalize_phone(payload.get("phone"))
    purpose = clean_text(payload.get("purpose", "login"), 20).lower()
    code = clean_text(payload.get("code"), 10)
    if not phone or not code.isdigit() or len(code) != 6:
        return jsonify({"error": "Enter a valid mobile number and 6-digit OTP."}), 400

    repo = current_app.extensions["repo"]
    record = repo.get_item("otp_codes", phone, purpose)
    if not record:
        return jsonify({"error": "OTP expired or not found. Please request a new code."}), 400

    now = int(time.time())
    if int(record.get("expires_at", 0)) < now:
        repo.delete_item("otp_codes", phone, purpose)
        return jsonify({"error": "OTP has expired. Please request a new code."}), 400

    attempts = int(record.get("attempts", 0))
    if attempts >= current_app.config["OTP_MAX_ATTEMPTS"]:
        repo.delete_item("otp_codes", phone, purpose)
        current_app.extensions["audit"].log(
            "otp_max_attempts", ip=get_client_ip(request), details={"purpose": purpose}
        )
        return jsonify({"error": "Too many wrong attempts. Please request a new OTP."}), 429

    if not verify_otp_hash(record.get("code_hash", ""), phone, purpose, code, current_app.config["SECRET_KEY"]):
        repo.update_item("otp_codes", phone, {"attempts": attempts + 1}, sk=purpose)
        return jsonify({"error": "Incorrect OTP code. Please try again."}), 401

    # Single-use OTP: delete immediately on success
    repo.delete_item("otp_codes", phone, purpose)

    if purpose == "guest_sos":
        session["guest_verified_phone"] = phone
        session["guest_verified_at"] = datetime.now(timezone.utc).isoformat()
        current_app.extensions["audit"].log(
            "guest_otp_verified", ip=get_client_ip(request), details={"phone_verified": True}
        )
        return jsonify({"ok": True, "guest_verified": True, "guest_phone": phone})

    if purpose == "signup":
        session["signup_verified_phone"] = phone
        return jsonify({"ok": True, "phone_verified": True, "phone": phone})

    # purpose == "login"
    user = find_user_by_phone(repo, phone)
    if not user:
        return (
            jsonify(
                {
                    "error": "No account found for this mobile number. Please sign up first.",
                    "code": "user_not_found",
                }
            ),
            404,
        )
    if user.get("status") == "disabled":
        return jsonify({"error": "This account is currently disabled."}), 403

    _set_user_session(user)
    current_app.extensions["audit"].log(
        "login_success",
        actor_id=user["user_id"],
        actor_role=user["role"],
        ip=get_client_ip(request),
        details={"method": "otp"},
    )
    return jsonify({"ok": True, "user": _public_user(user)})


@auth_bp.route("/google", methods=["POST"])
def google_sign_in():
    payload = request.get_json(silent=True) or {}
    id_token = clean_text(payload.get("id_token"), 4096)
    requested_role = clean_text(payload.get("role", "recipient"), 20).lower()
    if requested_role not in PUBLIC_ROLES:
        requested_role = "recipient"

    profile, err = verify_google_id_token(
        id_token=id_token,
        expected_client_id=current_app.config.get("GOOGLE_CLIENT_ID", ""),
        demo_mode=is_demo_mode(),
    )
    if not profile:
        return jsonify({"error": err}), 401

    repo = current_app.extensions["repo"]
    user = find_user_by_google_sub(repo, profile["sub"]) or find_user_by_email(repo, profile["email"])
    created = False
    if not user:
        now_iso = datetime.now(timezone.utc).isoformat()
        uid = f"USR-{uuid.uuid4().hex[:10].upper()}"
        user = {
            "user_id": uid,
            "name": clean_text(profile["name"], 120),
            "email": profile["email"],
            "phone_e164": None,
            "password_hash": "",
            "google_sub": profile["sub"],
            "role": requested_role,  # Never allows admin via Google sign-in
            "auth_provider": "google",
            "language": validate_language(session.get("language", "en")),
            "city": "",
            "sms_consent": False,
            "high_contrast": False,
            "large_text": False,
            "status": "active",
            "created_at": now_iso,
        }
        repo.put_item("users", user)
        created = True
    elif not user.get("google_sub"):
        repo.update_item("users", user["user_id"], {"google_sub": profile["sub"]})

    _set_user_session(user)
    current_app.extensions["audit"].log(
        "login_success",
        actor_id=user["user_id"],
        actor_role=user["role"],
        ip=get_client_ip(request),
        details={"method": "google", "created": created, "demo": bool(profile.get("demo"))},
    )
    return jsonify({"ok": True, "created": created, "user": _public_user(user)})


@auth_bp.route("/logout", methods=["POST"])
def logout():
    uid = session.get("user_id")
    role = session.get("role")
    lang = session.get("language", "en")
    session.clear()
    session["language"] = lang
    if uid:
        current_app.extensions["audit"].log(
            "logout", actor_id=uid, actor_role=role, ip=get_client_ip(request)
        )
    return jsonify({"ok": True})


@auth_bp.route("/demo-outbox", methods=["GET"])
def demo_outbox():
    if not is_demo_mode():
        return jsonify({"error": "Not found"}), 404
    return jsonify({"messages": current_app.extensions["sms"].get_demo_outbox(30)})


@auth_bp.route("/whoami-protected", methods=["GET"])
@require_auth
def whoami_protected():
    return jsonify({"user_id": session["user_id"], "role": session["role"]})

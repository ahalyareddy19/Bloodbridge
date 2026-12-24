"""Donor profile, QR digital card, eligibility, donation scheduling & incoming alerts."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, session

from app.services.dynamodb_service import get_setting
from app.services.matching_service import is_donor_eligible
from app.services.qr_service import generate_qr_svg
from app.services.realtime_service import publish_event
from app.utils.geo import encode_geohash
from app.utils.security import get_client_ip, require_roles
from app.utils.validation import clean_text, validate_blood_group, validate_coords

donors_bp = Blueprint("donors", __name__, url_prefix="/api/donors")


def _compute_next_eligible(last_donation_iso: str | None, gap_days: int) -> tuple[str | None, bool]:
    if not last_donation_iso:
        return None, True
    try:
        last_d = date.fromisoformat(last_donation_iso)
    except ValueError:
        return None, True
    next_d = last_d + timedelta(days=gap_days)
    return next_d.isoformat(), next_d <= date.today()


@donors_bp.route("/profile", methods=["GET"])
@require_roles("donor")
def get_my_profile():
    uid = session["user_id"]
    repo = current_app.extensions["repo"]
    profile = repo.get_item("donor_profiles", uid)
    user = repo.get_item("users", uid)
    gap_days = int(get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"]))
    if not profile:
        return jsonify({"profile": None, "eligibility_gap_days": gap_days})
    next_elig, eligible = _compute_next_eligible(profile.get("last_donation_date"), gap_days)
    return jsonify(
        {
            "profile": {
                **profile,
                "next_eligible_date": next_elig,
                "is_eligible_now": eligible and bool(profile.get("available", True)),
                "phone_e164": user.get("phone_e164") if user else None,
            },
            "eligibility_gap_days": gap_days,
        }
    )


@donors_bp.route("/profile", methods=["PATCH"])
@require_roles("donor")
def update_my_profile():
    uid = session["user_id"]
    payload = request.get_json(silent=True) or {}
    repo = current_app.extensions["repo"]
    existing = repo.get_item("donor_profiles", uid)
    if not existing:
        user = repo.get_item("users", uid)
        now_iso = datetime.now(timezone.utc).isoformat()
        existing = {
            "user_id": uid,
            "name": user.get("name", "Donor") if user else "Donor",
            "blood_group": validate_blood_group(payload.get("blood_group")) or "O+",
            "city": clean_text(payload.get("city"), 80),
            "lat": None,
            "lng": None,
            "geohash": "00000",
            "available": True,
            "avail_geo_key": "YES#00000",
            "donation_count": 0,
            "sms_alert_consent": False,
            "card_token": f"CARD-{uuid.uuid4().hex[:8].upper()}",
            "updated_at": now_iso,
        }
        repo.put_item("donor_profiles", existing)

    updates: dict = {"updated_at": datetime.now(timezone.utc).isoformat()}
    if "blood_group" in payload:
        grp = validate_blood_group(payload.get("blood_group"))
        if not grp:
            return jsonify({"error": "Invalid blood group."}), 400
        updates["blood_group"] = grp
    if "city" in payload:
        updates["city"] = clean_text(payload.get("city"), 80)
    if "available" in payload:
        updates["available"] = bool(payload["available"])
    if "sms_alert_consent" in payload:
        updates["sms_alert_consent"] = bool(payload["sms_alert_consent"])
    if "lat" in payload or "lng" in payload:
        if not payload.get("consent_location") and not existing.get("consent_location_at"):
            return jsonify({"error": "Location consent is required before saving coordinates."}), 400
        lat, lng = validate_coords(payload.get("lat"), payload.get("lng"))
        if lat is None or lng is None:
            return jsonify({"error": "Invalid coordinates."}), 400
        gh = encode_geohash(lat, lng, 5)
        updates["lat"] = lat
        updates["lng"] = lng
        updates["geohash"] = gh
        updates["consent_location_at"] = datetime.now(timezone.utc).isoformat()
    if "last_donation_date" in payload and payload["last_donation_date"]:
        if not payload.get("consent_health") and not existing.get("consent_health_at"):
            return jsonify({"error": "Health consent is required before saving donation history."}), 400
        try:
            date.fromisoformat(payload["last_donation_date"])
        except ValueError:
            return jsonify({"error": "Use YYYY-MM-DD date format."}), 400
        gap_days = int(get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"]))
        next_elig, _ = _compute_next_eligible(payload["last_donation_date"], gap_days)
        updates["last_donation_date"] = payload["last_donation_date"]
        updates["next_eligible_date"] = next_elig
        updates["consent_health_at"] = datetime.now(timezone.utc).isoformat()

    merged = {**existing, **updates}
    updates["avail_geo_key"] = f"{'YES' if merged.get('available') else 'NO'}#{merged.get('geohash', '00000')}"
    updated = repo.update_item("donor_profiles", uid, updates)
    return jsonify({"ok": True, "profile": updated})


@donors_bp.route("/card", methods=["GET"])
@require_roles("donor")
def get_digital_card():
    uid = session["user_id"]
    repo = current_app.extensions["repo"]
    profile = repo.get_item("donor_profiles", uid)
    user = repo.get_item("users", uid)
    if not profile:
        return jsonify({"error": "Complete your donor profile first to generate a digital card."}), 404
    token = profile.get("card_token") or f"CARD-{uuid.uuid4().hex[:8].upper()}"
    if not profile.get("card_token"):
        repo.update_item("donor_profiles", uid, {"card_token": token})

    verify_url = f"{request.url_root.rstrip('/')}/pages/verify-card.html?token={token}"
    qr_svg = generate_qr_svg(verify_url, box_size=5, border=3, color="#A61C3C")
    gap_days = int(get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"]))
    next_elig, eligible = _compute_next_eligible(profile.get("last_donation_date"), gap_days)

    return jsonify(
        {
            "card": {
                "card_token": token,
                "name": profile.get("name") or (user.get("name") if user else "Donor"),
                "blood_group": profile.get("blood_group"),
                "city": profile.get("city", ""),
                "donation_count": int(profile.get("donation_count", 0)),
                "last_donation_date": profile.get("last_donation_date"),
                "next_eligible_date": next_elig,
                "eligible": eligible,
                "verify_url": verify_url,
                "qr_svg": qr_svg,
            }
        }
    )


@donors_bp.route("/verify/<token>", methods=["GET"])
def verify_card_public(token: str):
    """Public QR verification endpoint — strictly never leaks donor phone or email."""
    clean_tok = clean_text(token, 40)
    repo = current_app.extensions["repo"]
    matches = repo.list_items("donor_profiles", card_token=clean_tok)
    if not matches:
        return jsonify({"valid": False, "error": "Donor card not found."}), 404
    prof = matches[0]
    gap_days = int(get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"]))
    next_elig, eligible = _compute_next_eligible(prof.get("last_donation_date"), gap_days)
    return jsonify(
        {
            "valid": True,
            "name": prof.get("name"),
            "blood_group": prof.get("blood_group"),
            "city": prof.get("city", ""),
            "donation_count": int(prof.get("donation_count", 0)),
            "eligible": eligible and bool(prof.get("available", True)),
            "next_eligible_date": next_elig,
            "note": "Verified BloodBridge donor card. Contact details are private until donor accepts a request.",
        }
    )


@donors_bp.route("/alerts", methods=["GET"])
@require_roles("donor")
def list_donor_alerts():
    uid = session["user_id"]
    repo = current_app.extensions["repo"]
    matches = repo.list_items("request_matches", donor_id=uid)
    alerts = []
    for m in matches:
        req = repo.get_item("requests", m["request_id"])
        if not req:
            continue
        alerts.append(
            {
                **m,
                "request_status": req.get("status"),
                "blood_group_needed": req.get("blood_group"),
                "component": req.get("component"),
                "units_needed": req.get("units_needed"),
                "urgency": req.get("urgency"),
                "hospital_name": req.get("hospital_name"),
                "city": req.get("city"),
                "created_at": req.get("created_at"),
            }
        )
    alerts.sort(key=lambda a: a.get("notified_at", ""), reverse=True)
    return jsonify({"alerts": alerts})


@donors_bp.route("/alerts/<request_id>/respond", methods=["POST"])
@require_roles("donor")
def respond_to_alert(request_id: str):
    uid = session["user_id"]
    payload = request.get_json(silent=True) or {}
    decision = clean_text(payload.get("decision"), 20).lower()
    if decision not in {"accept", "decline"}:
        return jsonify({"error": "Decision must be 'accept' or 'decline'."}), 400

    repo = current_app.extensions["repo"]
    match = repo.get_item("request_matches", request_id, uid)
    if not match:
        return jsonify({"error": "Alert not found for this donor."}), 404
    req = repo.get_item("requests", request_id)
    if not req:
        return jsonify({"error": "Request not found."}), 404

    now_iso = datetime.now(timezone.utc).isoformat()
    new_match_status = "accepted" if decision == "accept" else "declined"
    updated_match = repo.update_item(
        "request_matches",
        request_id,
        {
            "match_status": new_match_status,
            "status_updated_key": f"{new_match_status}#{now_iso}",
            "responded_at": now_iso,
        },
        sk=uid,
    )

    if decision == "accept":
        updated_req = repo.update_item(
            "requests",
            request_id,
            {
                "status": "accepted",
                "matched_donor_id": uid,
                "donor_accepted_at": now_iso,
                "updated_at": now_iso,
            },
        )
        current_app.extensions["audit"].log(
            "donor_accepted_request",
            actor_id=uid,
            actor_role="donor",
            target_type="request",
            target_id=request_id,
            ip=get_client_ip(request),
            details={"phone_reveal_enabled": True},
        )
        publish_event(
            "request_updated",
            {"request_id": request_id, "status": "accepted", "matched_donor_id": uid},
            rooms=[f"request:{request_id}", f"user:{req.get('requester_id')}", "admin", "hospital"],
        )
        return jsonify({"ok": True, "match": updated_match, "request_status": updated_req["status"]})

    current_app.extensions["audit"].log(
        "donor_declined_request",
        actor_id=uid,
        actor_role="donor",
        target_type="request",
        target_id=request_id,
        ip=get_client_ip(request),
    )
    return jsonify({"ok": True, "match": updated_match, "request_status": req["status"]})


@donors_bp.route("/donations", methods=["GET"])
@require_roles("donor", "admin")
def list_donations():
    repo = current_app.extensions["repo"]
    role = session.get("role")
    if role == "admin":
        items = repo.list_items("donations")
    else:
        items = repo.list_items("donations", donor_id=session["user_id"])
    items.sort(key=lambda d: d.get("scheduled_at", ""), reverse=True)
    return jsonify({"donations": items})


@donors_bp.route("/donations", methods=["POST"])
@require_roles("donor")
def schedule_donation():
    uid = session["user_id"]
    payload = request.get_json(silent=True) or {}
    sched_date_str = clean_text(payload.get("scheduled_date"), 16)
    slot_label = clean_text(payload.get("slot_label", "10:00 AM - 10:30 AM"), 40)
    center_name = clean_text(payload.get("center_name"), 120)

    try:
        sched_date = date.fromisoformat(sched_date_str)
    except ValueError:
        return jsonify({"error": "Please pick a valid date (YYYY-MM-DD)."}), 400
    if sched_date < date.today():
        return jsonify({"error": "Cannot schedule a donation in the past."}), 400

    repo = current_app.extensions["repo"]
    profile = repo.get_item("donor_profiles", uid)
    if not profile:
        return jsonify({"error": "Complete your donor profile first."}), 400
    if not is_donor_eligible(profile, today=sched_date):
        return (
            jsonify(
                {
                    "error": f"You are not yet eligible to donate on {sched_date_str}. Next eligible date: {profile.get('next_eligible_date')}."
                }
            ),
            400,
        )

    now_iso = datetime.now(timezone.utc).isoformat()
    apt_id = f"APT-{uuid.uuid4().hex[:8].upper()}"
    item = {
        "appointment_id": apt_id,
        "donor_id": uid,
        "donor_name": profile.get("name", "Donor"),
        "blood_group": profile.get("blood_group"),
        "scheduled_date": sched_date_str,
        "scheduled_at": f"{sched_date_str}T10:00:00+05:30",
        "slot_label": slot_label,
        "center_name": center_name or get_setting(repo, "blood_bank_name", current_app.config["BLOOD_BANK_NAME"]),
        "status": "scheduled",
        "created_at": now_iso,
    }
    repo.put_item("donations", item)
    current_app.extensions["audit"].log(
        "donation_scheduled",
        actor_id=uid,
        actor_role="donor",
        target_type="donation",
        target_id=apt_id,
        ip=get_client_ip(request),
    )
    return jsonify({"ok": True, "donation": item}), 201


@donors_bp.route("/donations/<appointment_id>/complete", methods=["POST"])
@require_roles("admin")
def complete_donation(appointment_id: str):
    """Staff marks donation complete and auto-updates donor's eligibility gap."""
    repo = current_app.extensions["repo"]
    apt = repo.get_item("donations", appointment_id)
    if not apt:
        return jsonify({"error": "Appointment not found."}), 404
    now_iso = datetime.now(timezone.utc).isoformat()
    today_iso = date.today().isoformat()
    gap_days = int(get_setting(repo, "eligibility_gap_days", current_app.config["DEFAULT_ELIGIBILITY_GAP_DAYS"]))
    next_elig = (date.today() + timedelta(days=gap_days)).isoformat()

    updated_apt = repo.update_item(
        "donations", appointment_id, {"status": "completed", "completed_at": now_iso}
    )
    prof = repo.get_item("donor_profiles", apt["donor_id"])
    if prof:
        repo.update_item(
            "donor_profiles",
            apt["donor_id"],
            {
                "last_donation_date": today_iso,
                "next_eligible_date": next_elig,
                "available": False,
                "avail_geo_key": f"NO#{prof.get('geohash', '00000')}",
                "donation_count": int(prof.get("donation_count", 0)) + 1,
                "updated_at": now_iso,
            },
        )
    current_app.extensions["audit"].log(
        "donation_completed",
        actor_id=session["user_id"],
        actor_role="admin",
        target_type="donation",
        target_id=appointment_id,
        ip=get_client_ip(request),
        details={"eligibility_gap_days": gap_days, "next_eligible_date": next_elig},
    )
    return jsonify({"ok": True, "donation": updated_apt, "next_eligible_date": next_elig})

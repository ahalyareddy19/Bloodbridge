"""Blood requests, guest SOS, Bridge tracker status, privacy-gated phone reveal & staff confirm."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from flask import Blueprint, current_app, jsonify, request, session

from app.services.matching_service import create_matches_and_alert
from app.services.realtime_service import publish_event
from app.utils.security import (
    get_client_ip,
    mask_phone,
    require_auth_or_verified_guest,
    require_roles,
)
from app.utils.validation import (
    clean_text,
    parse_positive_int,
    validate_blood_group,
    validate_component,
    validate_coords,
    validate_urgency,
)

requests_bp = Blueprint("requests", __name__, url_prefix="/api/requests")


def _serialize_request_for_viewer(req_item: dict, repo, viewer_id: str | None, viewer_role: str | None) -> dict:
    """Apply donor phone-number privacy gate before returning request details."""
    req_id = req_item["request_id"]
    is_owner = (viewer_id and req_item.get("requester_id") == viewer_id) or (
        not viewer_id and session.get("guest_verified_phone") and req_item.get("guest_phone") == session.get("guest_verified_phone")
    )
    is_admin = viewer_role == "admin"

    matches_raw = repo.list_items("request_matches", request_id=req_id)
    matches_out = []
    donor_phone_revealed = False
    revealed_phone = None

    for m in matches_raw:
        m_status = m.get("match_status", "notified")
        donor_user = repo.get_item("users", m["donor_id"])
        raw_phone = donor_user.get("phone_e164") if donor_user else None

        can_reveal = (m_status in {"accepted", "staff_confirmed"}) and (is_owner or is_admin)
        if can_reveal and raw_phone:
            display_phone = raw_phone
            phone_hidden = False
            if m["donor_id"] == req_item.get("matched_donor_id"):
                donor_phone_revealed = True
                revealed_phone = raw_phone
        else:
            display_phone = mask_phone(raw_phone)
            phone_hidden = True

        matches_out.append(
            {
                "donor_id": m["donor_id"],
                "donor_name": m.get("donor_name", "Verified Donor"),
                "donor_blood_group": m.get("donor_blood_group"),
                "city": m.get("city", ""),
                "distance_km": m.get("distance_km"),
                "compatibility_score": m.get("compatibility_score"),
                "match_status": m_status,
                "notified_at": m.get("notified_at"),
                "responded_at": m.get("responded_at"),
                "phone": display_phone,
                "phone_hidden": phone_hidden,
            }
        )

    out = dict(req_item)
    # Do not expose raw guest phone to non-owners/non-admins
    if not (is_owner or is_admin) and "guest_phone" in out:
        out["guest_phone"] = mask_phone(out["guest_phone"])
    out["matches"] = matches_out
    out["donor_phone_revealed"] = donor_phone_revealed
    out["matched_donor_phone"] = revealed_phone if donor_phone_revealed else None
    out["staff_confirmation_notice"] = (
        "Confirmed by blood bank staff."
        if out.get("staff_confirmed")
        else "Final blood matching and cross-match must be confirmed by blood bank staff."
    )
    return out


@requests_bp.route("", methods=["GET"])
def list_requests():
    repo = current_app.extensions["repo"]
    uid = session.get("user_id")
    role = session.get("role")
    guest_phone = session.get("guest_verified_phone")
    if not uid and not guest_phone:
        return jsonify({"error": "Authentication or guest OTP verification required."}), 401

    all_reqs = repo.list_items("requests")
    if role == "admin":
        filtered = all_reqs
    elif uid:
        filtered = [r for r in all_reqs if r.get("requester_id") == uid]
    else:
        filtered = [r for r in all_reqs if r.get("is_guest") and r.get("guest_phone") == guest_phone]

    filtered.sort(key=lambda r: r.get("created_at", ""), reverse=True)
    return jsonify(
        {
            "requests": [_serialize_request_for_viewer(r, repo, uid, role) for r in filtered]
        }
    )


@requests_bp.route("/<request_id>", methods=["GET"])
@require_auth_or_verified_guest
def get_request_detail(request_id: str):
    repo = current_app.extensions["repo"]
    req_item = repo.get_item("requests", request_id)
    if not req_item:
        return jsonify({"error": "Request not found."}), 404
    uid = session.get("user_id")
    role = session.get("role")
    is_owner = (uid and req_item.get("requester_id") == uid) or (
        not uid and req_item.get("guest_phone") == session.get("guest_verified_phone")
    )
    is_matched_donor = bool(uid and repo.get_item("request_matches", request_id, uid))
    if not (is_owner or role == "admin" or is_matched_donor):
        return jsonify({"error": "Forbidden."}), 403

    data = _serialize_request_for_viewer(req_item, repo, uid, role)
    if data.get("donor_phone_revealed") and is_owner:
        current_app.extensions["audit"].log(
            "donor_phone_revealed",
            actor_id=uid or "guest",
            actor_role=role or "guest",
            target_type="request",
            target_id=request_id,
            ip=get_client_ip(request),
        )
    return jsonify({"request": data})


@requests_bp.route("", methods=["POST"])
@require_auth_or_verified_guest
def create_request():
    payload = request.get_json(silent=True) or {}
    blood_group = validate_blood_group(payload.get("blood_group"))
    component = validate_component(payload.get("component", "whole_blood"))
    urgency = validate_urgency(payload.get("urgency", "normal"))
    units_needed = parse_positive_int(payload.get("units_needed", 1), min_val=1, max_val=20)
    hospital_name = clean_text(payload.get("hospital_name"), 140)
    city = clean_text(payload.get("city"), 80)
    patient_label = clean_text(payload.get("patient_label"), 80)
    notes = clean_text(payload.get("notes"), 300)

    if not blood_group:
        return jsonify({"error": "Please select a valid blood group."}), 400
    if not component:
        return jsonify({"error": "Please select a valid blood component."}), 400
    if not urgency:
        return jsonify({"error": "Please select urgency level."}), 400
    if units_needed is None:
        return jsonify({"error": "Units needed must be between 1 and 20."}), 400
    if not hospital_name:
        return jsonify({"error": "Please enter the hospital or blood bank name."}), 400

    lat, lng = validate_coords(payload.get("lat"), payload.get("lng"))
    if (lat is not None or lng is not None) and not payload.get("consent_location"):
        return jsonify({"error": "Location consent is required to share coordinates."}), 400

    uid = session.get("user_id")
    role = session.get("role")
    guest_phone = session.get("guest_verified_phone")
    is_guest = not bool(uid)

    if is_guest:
        urgency = "sos"  # Guest verified flow is dedicated to emergency SOS requests
        requester_name = clean_text(payload.get("requester_name") or "Emergency Guest", 100)
        requester_id = f"GUEST-{guest_phone[-4:]}"
        requester_role = "guest"
    else:
        requester_name = session.get("user_name") or "User"
        requester_id = uid
        requester_role = role

    repo = current_app.extensions["repo"]
    now_iso = datetime.now(timezone.utc).isoformat()
    req_id = f"REQ-{uuid.uuid4().hex[:8].upper()}"
    new_req = {
        "request_id": req_id,
        "requester_id": requester_id,
        "requester_role": requester_role,
        "requester_name": requester_name,
        "patient_label": patient_label,
        "blood_group": blood_group,
        "component": component,
        "units_needed": units_needed,
        "urgency": urgency,
        "hospital_name": hospital_name,
        "city": city,
        "lat": lat,
        "lng": lng,
        "notes": notes,
        "status": "requested",
        "matched_donor_id": None,
        "staff_confirmed": False,
        "is_guest": is_guest,
        "guest_phone": guest_phone if is_guest else None,
        "created_at": now_iso,
        "updated_at": now_iso,
    }
    repo.put_item("requests", new_req)

    # Match compatible donors and send SNS/demo alerts
    matches = create_matches_and_alert(repo, current_app.extensions["sms"], new_req, limit=5)
    if matches:
        new_req = repo.update_item(
            "requests",
            req_id,
            {
                "status": "donor_found",
                "matched_donor_id": matches[0]["donor_id"],
                "updated_at": datetime.now(timezone.utc).isoformat(),
            },
        )

    current_app.extensions["audit"].log(
        "blood_request_created",
        actor_id=requester_id,
        actor_role=requester_role,
        target_type="request",
        target_id=req_id,
        ip=get_client_ip(request),
        details={
            "blood_group": blood_group,
            "component": component,
            "urgency": urgency,
            "matches_notified": len(matches),
            "is_guest": is_guest,
        },
    )

    rooms = ["admin", "hospital", f"request:{req_id}"]
    if uid:
        rooms.append(f"user:{uid}")
    for m in matches:
        rooms.append(f"donor:{m['donor_id']}")

    publish_event(
        "request_created",
        {
            "request_id": req_id,
            "blood_group": blood_group,
            "component": component,
            "urgency": urgency,
            "status": new_req["status"],
            "hospital_name": hospital_name,
            "matches_count": len(matches),
        },
        rooms=rooms,
    )

    serialized = _serialize_request_for_viewer(new_req, repo, uid, role)
    return jsonify({"ok": True, "request": serialized, "matches_notified": len(matches)}), 201


@requests_bp.route("/<request_id>/confirm", methods=["POST"])
@require_roles("admin")
def staff_confirm_match(request_id: str):
    """Final blood matching & release is ALWAYS confirmed by blood bank staff."""
    payload = request.get_json(silent=True) or {}
    action = clean_text(payload.get("action", "confirm"), 20).lower()
    if action not in {"confirm", "complete", "reject"}:
        return jsonify({"error": "Action must be confirm, complete, or reject."}), 400

    repo = current_app.extensions["repo"]
    req_item = repo.get_item("requests", request_id)
    if not req_item:
        return jsonify({"error": "Request not found."}), 404

    now_iso = datetime.now(timezone.utc).isoformat()
    admin_id = session["user_id"]

    if action == "reject":
        updated = repo.update_item(
            "requests",
            request_id,
            {"status": "rejected", "staff_confirmed": False, "updated_at": now_iso, "staff_notes": clean_text(payload.get("notes"), 250)},
        )
    else:
        donor_id = clean_text(payload.get("donor_id") or req_item.get("matched_donor_id"), 40) or None
        new_status = "completed" if action == "complete" else "accepted"
        updated = repo.update_item(
            "requests",
            request_id,
            {
                "status": new_status,
                "matched_donor_id": donor_id,
                "staff_confirmed": True,
                "staff_confirmed_by": admin_id,
                "staff_confirmed_at": now_iso,
                "staff_notes": clean_text(payload.get("notes"), 250),
                "updated_at": now_iso,
            },
        )
        if donor_id:
            existing_match = repo.get_item("request_matches", request_id, donor_id)
            if existing_match:
                repo.update_item(
                    "request_matches",
                    request_id,
                    {"match_status": "staff_confirmed", "status_updated_key": f"staff_confirmed#{now_iso}"},
                    sk=donor_id,
                )

    current_app.extensions["audit"].log(
        f"staff_request_{action}",
        actor_id=admin_id,
        actor_role="admin",
        target_type="request",
        target_id=request_id,
        ip=get_client_ip(request),
    )

    publish_event(
        "request_updated",
        {
            "request_id": request_id,
            "status": updated["status"],
            "staff_confirmed": bool(updated.get("staff_confirmed")),
        },
        rooms=[f"request:{request_id}", f"user:{req_item.get('requester_id')}", "admin", "hospital"],
    )
    return jsonify({"ok": True, "request": _serialize_request_for_viewer(updated, repo, admin_id, "admin")})

"""Donor matching engine: blood component compatibility + Haversine distance + SNS alerts."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.services.dynamodb_service import get_setting
from app.utils.compatibility import COMPONENT_LABELS, compatibility_score
from app.utils.geo import haversine_km


def is_donor_eligible(profile: dict, today: date | None = None) -> bool:
    today = today or date.today()
    if not profile.get("available", True):
        return False
    next_elig = profile.get("next_eligible_date")
    if next_elig:
        try:
            if date.fromisoformat(next_elig) > today:
                return False
        except ValueError:
            pass
    return True


def find_matching_donors(
    repo,
    blood_group: str,
    component: str = "whole_blood",
    req_lat: float | None = None,
    req_lng: float | None = None,
    max_radius_km: float | None = None,
    exclude_user_id: str | None = None,
    limit: int = 10,
) -> list[dict]:
    """Return ranked compatible, eligible donors (NO phone numbers exposed here)."""
    radius = float(max_radius_km or get_setting(repo, "search_radius_km", 25))
    profiles = repo.list_items("donor_profiles")
    candidates: list[dict] = []

    for prof in profiles:
        uid = prof.get("user_id")
        if not uid or uid == exclude_user_id:
            continue
        if not is_donor_eligible(prof):
            continue
        score = compatibility_score(prof.get("blood_group", ""), blood_group, component)
        if score <= 0:
            continue

        dist_km = None
        if (
            req_lat is not None
            and req_lng is not None
            and prof.get("lat") is not None
            and prof.get("lng") is not None
        ):
            dist_km = haversine_km(req_lat, req_lng, float(prof["lat"]), float(prof["lng"]))
            if dist_km > radius:
                continue

        candidates.append(
            {
                "donor_id": uid,
                "donor_name": prof.get("name", "Verified Donor"),
                "donor_blood_group": prof.get("blood_group"),
                "city": prof.get("city", ""),
                "compatibility_score": score,
                "distance_km": dist_km,
                "sms_alert_consent": bool(prof.get("sms_alert_consent", False)),
            }
        )

    # Sort: exact match first, then closest distance
    candidates.sort(
        key=lambda c: (-c["compatibility_score"], c["distance_km"] if c["distance_km"] is not None else 9999.0)
    )
    return candidates[:limit]


def create_matches_and_alert(repo, sms_service, blood_request: dict, limit: int = 5) -> list[dict]:
    """Persist request_matches and notify consenting compatible donors via SNS/demo SMS."""
    req_id = blood_request["request_id"]
    urgency = blood_request.get("urgency", "normal")
    comp = blood_request.get("component", "whole_blood")
    candidates = find_matching_donors(
        repo,
        blood_group=blood_request["blood_group"],
        component=comp,
        req_lat=blood_request.get("lat"),
        req_lng=blood_request.get("lng"),
        exclude_user_id=blood_request.get("requester_id"),
        limit=limit,
    )

    now_iso = datetime.now(timezone.utc).isoformat()
    created_matches: list[dict] = []
    comp_label = COMPONENT_LABELS.get(comp, comp)

    for cand in candidates:
        donor_user = repo.get_item("users", cand["donor_id"])
        sns_msg_id = None
        if donor_user and cand["sms_alert_consent"] and donor_user.get("phone_e164"):
            prefix = "SOS EMERGENCY" if urgency == "sos" else ("URGENT" if urgency == "urgent" else "Blood Request")
            dist_txt = f" (~{cand['distance_km']} km away)" if cand["distance_km"] is not None else ""
            msg = (
                f"BloodBridge {prefix}: {blood_request['blood_group']} ({comp_label}) needed at "
                f"{blood_request.get('hospital_name', 'Blood Bank')}{dist_txt}. "
                f"Open BloodBridge to accept. Your phone stays hidden until you accept."
            )
            res = sms_service.send_sms(
                donor_user["phone_e164"],
                msg,
                purpose=f"alert_{urgency}",
                dedup_key=f"req:{req_id}:donor:{cand['donor_id']}",
                metadata={"request_id": req_id, "donor_id": cand["donor_id"]},
            )
            sns_msg_id = res.get("message_id")

        match = {
            "request_id": req_id,
            "donor_id": cand["donor_id"],
            "donor_name": cand["donor_name"],
            "donor_blood_group": cand["donor_blood_group"],
            "city": cand["city"],
            "distance_km": cand["distance_km"],
            "compatibility_score": cand["compatibility_score"],
            "match_status": "notified",
            "status_updated_key": f"notified#{now_iso}",
            "notified_at": now_iso,
            "responded_at": None,
            "sns_message_id": sns_msg_id,
        }
        repo.put_item("request_matches", match)
        created_matches.append(match)

    return created_matches

"""Blood inventory (unit-level expiry + low-stock warnings) and Admin dashboard/settings."""

from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, request, session

from app.services.dynamodb_service import get_setting, set_setting
from app.services.realtime_service import publish_event
from app.utils.compatibility import COMPONENT_SHELF_LIFE_DAYS, compatible_donor_groups
from app.utils.security import get_client_ip, require_roles
from app.utils.validation import (
    BLOOD_GROUPS,
    COMPONENTS,
    clean_text,
    parse_positive_int,
    validate_blood_group,
    validate_component,
)

inventory_bp = Blueprint("inventory", __name__, url_prefix="/api/inventory")


def build_inventory_summary(repo, near_expiry_days: int = 5) -> dict:
    today = date.today()
    soon = today + timedelta(days=near_expiry_days)
    thresholds = get_setting(
        repo,
        "low_stock_thresholds",
        {"A+": 4, "A-": 2, "B+": 4, "B-": 2, "AB+": 3, "AB-": 2, "O+": 5, "O-": 4},
    )

    all_units = repo.list_items("inventory")
    by_group: dict[str, dict] = {
        g: {
            "blood_group": g,
            "available_units": 0,
            "near_expiry_units": 0,
            "expired_units": 0,
            "threshold": int(thresholds.get(g, 3)),
            "capacity": max(10, int(thresholds.get(g, 3)) * 3),
            "components": {c: 0 for c in COMPONENTS},
            "low_stock": False,
        }
        for g in BLOOD_GROUPS
    }
    total_available = 0
    total_near_expiry = 0
    total_expired = 0

    for u in all_units:
        grp = u.get("blood_group")
        if grp not in by_group:
            continue
        status = u.get("status", "available")
        exp_str = u.get("expiry_date")
        is_expired = False
        is_near = False
        if exp_str:
            try:
                exp_d = date.fromisoformat(exp_str)
                if exp_d < today:
                    is_expired = True
                elif exp_d <= soon:
                    is_near = True
            except ValueError:
                pass

        if status == "available":
            if is_expired:
                by_group[grp]["expired_units"] += 1
                total_expired += 1
            else:
                by_group[grp]["available_units"] += 1
                total_available += 1
                comp = u.get("component", "whole_blood")
                if comp in by_group[grp]["components"]:
                    by_group[grp]["components"][comp] += 1
                if is_near:
                    by_group[grp]["near_expiry_units"] += 1
                    total_near_expiry += 1

    low_stock_groups = []
    for g, row in by_group.items():
        row["low_stock"] = row["available_units"] < row["threshold"]
        row["fill_percent"] = min(100, round((row["available_units"] / max(1, row["capacity"])) * 100))
        if row["low_stock"]:
            low_stock_groups.append(g)

    return {
        "blood_groups": [by_group[g] for g in BLOOD_GROUPS],
        "totals": {
            "available_units": total_available,
            "near_expiry_units": total_near_expiry,
            "expired_units": total_expired,
            "low_stock_groups": low_stock_groups,
        },
        "near_expiry_window_days": near_expiry_days,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


@inventory_bp.route("/summary", methods=["GET"])
def public_inventory_summary():
    """Public stock overview (safe for guests & filling blood-bag graphics)."""
    repo = current_app.extensions["repo"]
    summary = build_inventory_summary(repo)
    blood_group = validate_blood_group(request.args.get("blood_group"))
    component = validate_component(request.args.get("component", "whole_blood"))
    if blood_group:
        compat = list(compatible_donor_groups(blood_group, component or "whole_blood"))
        summary["query"] = {
            "blood_group": blood_group,
            "component": component,
            "compatible_donor_groups": compat,
            "total_compatible_units": sum(
                row["available_units"]
                for row in summary["blood_groups"]
                if row["blood_group"] in compat
            ),
        }
    return jsonify(summary)


@inventory_bp.route("/units", methods=["GET"])
@require_roles("admin", "hospital")
def list_units():
    repo = current_app.extensions["repo"]
    grp = validate_blood_group(request.args.get("blood_group"))
    status = clean_text(request.args.get("status"), 20).lower() or None
    units = repo.list_items("inventory")
    if grp:
        units = [u for u in units if u.get("blood_group") == grp]
    if status:
        units = [u for u in units if u.get("status") == status]
    today = date.today()
    for u in units:
        try:
            exp_d = date.fromisoformat(u.get("expiry_date", ""))
            u["days_until_expiry"] = (exp_d - today).days
            u["is_expired"] = exp_d < today
            u["is_near_expiry"] = 0 <= u["days_until_expiry"] <= 5
        except ValueError:
            u["days_until_expiry"] = None
            u["is_expired"] = False
            u["is_near_expiry"] = False
    units.sort(key=lambda x: x.get("expiry_date", "9999-12-31"))
    return jsonify({"units": units})


@inventory_bp.route("/units", methods=["POST"])
@require_roles("admin")
def add_unit():
    payload = request.get_json(silent=True) or {}
    grp = validate_blood_group(payload.get("blood_group"))
    comp = validate_component(payload.get("component", "whole_blood"))
    volume_ml = parse_positive_int(payload.get("volume_ml", 350), min_val=50, max_val=600)
    if not grp or not comp:
        return jsonify({"error": "Valid blood group and component are required."}), 400
    if volume_ml is None:
        return jsonify({"error": "Volume must be between 50 and 600 ml."}), 400

    today = date.today()
    collected_str = clean_text(payload.get("collected_date"), 16) or today.isoformat()
    try:
        collected_d = date.fromisoformat(collected_str)
    except ValueError:
        return jsonify({"error": "Invalid collected_date (use YYYY-MM-DD)."}), 400

    exp_str = clean_text(payload.get("expiry_date"), 16)
    if exp_str:
        try:
            exp_d = date.fromisoformat(exp_str)
        except ValueError:
            return jsonify({"error": "Invalid expiry_date (use YYYY-MM-DD)."}), 400
    else:
        exp_d = collected_d + timedelta(days=COMPONENT_SHELF_LIFE_DAYS.get(comp, 35))

    repo = current_app.extensions["repo"]
    now_iso = datetime.now(timezone.utc).isoformat()
    unit_id = clean_text(payload.get("bag_number"), 32) or f"BAG-{uuid.uuid4().hex[:6].upper()}"
    item = {
        "unit_id": unit_id,
        "bag_number": unit_id,
        "blood_group": grp,
        "component": comp,
        "group_component": f"{grp}#{comp}",
        "volume_ml": volume_ml,
        "collected_date": collected_d.isoformat(),
        "expiry_date": exp_d.isoformat(),
        "storage_temp": clean_text(payload.get("storage_temp"), 20)
        or ("2-6°C" if comp in ("whole_blood", "prbc") else ("20-24°C" if comp == "platelets" else "-18°C")),
        "status": "available",
        "notes": clean_text(payload.get("notes"), 160),
        "created_at": now_iso,
        "created_by": session["user_id"],
    }
    repo.put_item("inventory", item)
    current_app.extensions["audit"].log(
        "inventory_unit_added",
        actor_id=session["user_id"],
        actor_role="admin",
        target_type="inventory",
        target_id=unit_id,
        ip=get_client_ip(request),
        details={"blood_group": grp, "component": comp, "expiry_date": item["expiry_date"]},
    )
    summary = build_inventory_summary(repo)
    publish_event("inventory_updated", summary, rooms=["inventory"])
    return jsonify({"ok": True, "unit": item, "summary": summary}), 201


@inventory_bp.route("/units/<unit_id>", methods=["PATCH"])
@require_roles("admin")
def update_unit_status(unit_id: str):
    payload = request.get_json(silent=True) or {}
    new_status = clean_text(payload.get("status"), 20).lower()
    if new_status not in {"available", "reserved", "issued", "expired", "discarded"}:
        return jsonify({"error": "Invalid status."}), 400
    repo = current_app.extensions["repo"]
    updated = repo.update_item(
        "inventory",
        unit_id,
        {"status": new_status, "notes": clean_text(payload.get("notes"), 160)},
    )
    if not updated:
        return jsonify({"error": "Blood unit not found."}), 404
    current_app.extensions["audit"].log(
        "inventory_unit_status",
        actor_id=session["user_id"],
        actor_role="admin",
        target_type="inventory",
        target_id=unit_id,
        ip=get_client_ip(request),
        details={"status": new_status},
    )
    summary = build_inventory_summary(repo)
    publish_event("inventory_updated", summary, rooms=["inventory"])
    return jsonify({"ok": True, "unit": updated, "summary": summary})


@inventory_bp.route("/admin/dashboard", methods=["GET"])
@require_roles("admin")
def admin_dashboard():
    repo = current_app.extensions["repo"]
    summary = build_inventory_summary(repo)
    all_requests = repo.list_items("requests")
    all_users = repo.list_items("users")
    all_donors = repo.list_items("donor_profiles")
    all_donations = repo.list_items("donations")

    status_counts: dict[str, int] = {"requested": 0, "donor_found": 0, "accepted": 0, "completed": 0, "rejected": 0}
    urgency_counts: dict[str, int] = {"normal": 0, "urgent": 0, "sos": 0}
    for r in all_requests:
        st = r.get("status", "requested")
        status_counts[st] = status_counts.get(st, 0) + 1
        urg = r.get("urgency", "normal")
        urgency_counts[urg] = urgency_counts.get(urg, 0) + 1

    role_counts = {"donor": 0, "recipient": 0, "hospital": 0, "admin": 0}
    for u in all_users:
        rl = u.get("role", "recipient")
        role_counts[rl] = role_counts.get(rl, 0) + 1

    return jsonify(
        {
            "inventory": summary,
            "kpis": {
                "total_donors": len(all_donors),
                "total_users": len(all_users),
                "active_requests": status_counts["requested"] + status_counts["donor_found"] + status_counts["accepted"],
                "sos_requests": urgency_counts["sos"],
                "completed_requests": status_counts["completed"],
                "scheduled_donations": sum(1 for d in all_donations if d.get("status") == "scheduled"),
            },
            "charts": {
                "stock_by_group": {
                    "labels": [r["blood_group"] for r in summary["blood_groups"]],
                    "available": [r["available_units"] for r in summary["blood_groups"]],
                    "thresholds": [r["threshold"] for r in summary["blood_groups"]],
                },
                "requests_by_status": status_counts,
                "requests_by_urgency": urgency_counts,
                "users_by_role": role_counts,
            },
            "settings": {
                "eligibility_gap_days": int(get_setting(repo, "eligibility_gap_days", 90)),
                "search_radius_km": int(get_setting(repo, "search_radius_km", 25)),
                "blood_bank_name": get_setting(repo, "blood_bank_name", current_app.config["BLOOD_BANK_NAME"]),
                "blood_bank_phone": get_setting(repo, "blood_bank_phone", current_app.config["BLOOD_BANK_PHONE"]),
                "low_stock_thresholds": get_setting(repo, "low_stock_thresholds", {}),
            },
            "audit_logs": current_app.extensions["audit"].recent(40),
        }
    )


@inventory_bp.route("/admin/settings", methods=["PATCH"])
@require_roles("admin")
def update_admin_settings():
    payload = request.get_json(silent=True) or {}
    repo = current_app.extensions["repo"]
    admin_id = session["user_id"]
    changed = {}

    if "eligibility_gap_days" in payload:
        gap = parse_positive_int(payload["eligibility_gap_days"], min_val=30, max_val=365)
        if gap is None:
            return jsonify({"error": "Eligibility gap must be between 30 and 365 days."}), 400
        set_setting(repo, "eligibility_gap_days", gap, updated_by=admin_id)
        changed["eligibility_gap_days"] = gap

    if "search_radius_km" in payload:
        rad = parse_positive_int(payload["search_radius_km"], min_val=5, max_val=200)
        if rad is None:
            return jsonify({"error": "Search radius must be between 5 and 200 km."}), 400
        set_setting(repo, "search_radius_km", rad, updated_by=admin_id)
        changed["search_radius_km"] = rad

    if "blood_bank_phone" in payload:
        phone = clean_text(payload["blood_bank_phone"], 20)
        set_setting(repo, "blood_bank_phone", phone, updated_by=admin_id)
        changed["blood_bank_phone"] = phone

    if "low_stock_thresholds" in payload and isinstance(payload["low_stock_thresholds"], dict):
        clean_t = {}
        for g in BLOOD_GROUPS:
            val = parse_positive_int(payload["low_stock_thresholds"].get(g, 3), min_val=0, max_val=100)
            if val is not None:
                clean_t[g] = val
        set_setting(repo, "low_stock_thresholds", clean_t, updated_by=admin_id)
        changed["low_stock_thresholds"] = clean_t

    current_app.extensions["audit"].log(
        "admin_settings_updated",
        actor_id=admin_id,
        actor_role="admin",
        target_type="settings",
        ip=get_client_ip(request),
        details=changed,
    )
    return jsonify({"ok": True, "updated": changed})

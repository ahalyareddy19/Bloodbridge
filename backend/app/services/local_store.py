"""Thread-safe local JSON repository implementing DynamoDB table contracts for Demo Mode."""

from __future__ import annotations

import copy
import json
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from app.utils.geo import encode_geohash
from app.utils.security import hash_password

TABLE_NAMES = (
    "users",
    "donor_profiles",
    "otp_codes",
    "requests",
    "request_matches",
    "inventory",
    "donations",
    "settings",
    "audit_logs",
)

TABLE_KEYS: dict[str, tuple[str, str | None]] = {
    "users": ("user_id", None),
    "donor_profiles": ("user_id", None),
    "otp_codes": ("destination", "purpose"),
    "requests": ("request_id", None),
    "request_matches": ("request_id", "donor_id"),
    "inventory": ("unit_id", None),
    "donations": ("appointment_id", None),
    "settings": ("setting_key", None),
    "audit_logs": ("log_date", "ts_event_id"),
}


class LocalStore:
    """Zero-AWS-cost local persistence for development, demos, and automated tests."""

    def __init__(self, data_dir: str, persist: bool = True):
        self.data_dir = Path(data_dir)
        self.persist = persist
        self.data_path = self.data_dir / "bloodbridge_local_db.json"
        self._lock = threading.RLock()
        self._tables: dict[str, dict[str, dict]] = {name: {} for name in TABLE_NAMES}
        if self.persist:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            self._load()

    def _compound_key(self, table: str, pk: str, sk: str | None = None) -> str:
        _, sk_name = TABLE_KEYS[table]
        if sk_name:
            return f"{pk}||{sk or ''}"
        return str(pk)

    def _load(self) -> None:
        if not self.data_path.exists():
            return
        try:
            raw = json.loads(self.data_path.read_text(encoding="utf-8"))
            for name in TABLE_NAMES:
                if isinstance(raw.get(name), dict):
                    self._tables[name] = raw[name]
        except (OSError, json.JSONDecodeError):
            pass

    def _save(self) -> None:
        if not self.persist:
            return
        tmp = self.data_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._tables, indent=2, default=str), encoding="utf-8")
        tmp.replace(self.data_path)

    def _prune_expired_otp(self) -> None:
        now = int(time.time())
        expired = [
            k
            for k, v in self._tables["otp_codes"].items()
            if int(v.get("expires_at", 0)) and int(v.get("expires_at", 0)) < now
        ]
        for k in expired:
            self._tables["otp_codes"].pop(k, None)

    def put_item(self, table: str, item: dict) -> dict:
        pk_name, sk_name = TABLE_KEYS[table]
        with self._lock:
            key = self._compound_key(table, item[pk_name], item.get(sk_name) if sk_name else None)
            self._tables[table][key] = copy.deepcopy(item)
            self._save()
            return copy.deepcopy(item)

    def get_item(self, table: str, pk: str, sk: str | None = None) -> dict | None:
        with self._lock:
            if table == "otp_codes":
                self._prune_expired_otp()
            key = self._compound_key(table, pk, sk)
            val = self._tables[table].get(key)
            return copy.deepcopy(val) if val is not None else None

    def delete_item(self, table: str, pk: str, sk: str | None = None) -> bool:
        with self._lock:
            key = self._compound_key(table, pk, sk)
            existed = key in self._tables[table]
            self._tables[table].pop(key, None)
            if existed:
                self._save()
            return existed

    def update_item(self, table: str, pk: str, updates: dict, sk: str | None = None) -> dict | None:
        with self._lock:
            key = self._compound_key(table, pk, sk)
            item = self._tables[table].get(key)
            if item is None:
                return None
            item.update(copy.deepcopy(updates))
            self._tables[table][key] = item
            self._save()
            return copy.deepcopy(item)

    def list_items(self, table: str, **equals_filter) -> list[dict]:
        with self._lock:
            if table == "otp_codes":
                self._prune_expired_otp()
            results: list[dict] = []
            for item in self._tables[table].values():
                if all(item.get(k) == v for k, v in equals_filter.items()):
                    results.append(copy.deepcopy(item))
            return results

    def reset_all(self) -> None:
        with self._lock:
            self._tables = {name: {} for name in TABLE_NAMES}
            self._save()


def seed_demo_data(repo, config) -> bool:
    """Populate realistic local demo data. STRICTLY blocked in production."""
    if config.get("IS_PRODUCTION"):
        raise RuntimeError("Refusing to seed demo accounts in production environment.")

    if repo.get_item("settings", "seeded_demo_v1"):
        return False

    now_iso = datetime.now(timezone.utc).isoformat()
    today = date.today()

    # Settings
    default_settings = {
        "eligibility_gap_days": int(config.get("DEFAULT_ELIGIBILITY_GAP_DAYS", 90)),
        "search_radius_km": int(config.get("DEFAULT_SEARCH_RADIUS_KM", 25)),
        "blood_bank_name": config.get("BLOOD_BANK_NAME", "BloodBridge Central Blood Bank"),
        "blood_bank_city": config.get("BLOOD_BANK_CITY", "Hyderabad"),
        "blood_bank_phone": config.get("BLOOD_BANK_PHONE", "+914012345678"),
        "low_stock_thresholds": {
            "A+": 4, "A-": 2, "B+": 4, "B-": 2, "AB+": 3, "AB-": 2, "O+": 5, "O-": 4
        },
        "enabled_languages": ["en", "te", "hi", "ta", "kn"],
    }
    for k, v in default_settings.items():
        repo.put_item("settings", {"setting_key": k, "value": v, "updated_at": now_iso})

    # Demo Users (strictly non-production)
    demo_users = [
        {
            "user_id": "demo-donor-1",
            "name": "Ravi Kumar",
            "email": "donor@bloodbridge.demo",
            "phone_e164": "+919000000001",
            "password_hash": hash_password("Donor@123"),
            "role": "donor",
            "auth_provider": "local",
            "language": "en",
            "city": "Hyderabad",
            "consent_location_at": now_iso,
            "consent_health_at": now_iso,
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "demo-donor-2",
            "name": "Lakshmi Devi",
            "email": "donor2@bloodbridge.demo",
            "phone_e164": "+919000000002",
            "password_hash": hash_password("Donor@123"),
            "role": "donor",
            "auth_provider": "local",
            "language": "te",
            "city": "Hyderabad",
            "consent_location_at": now_iso,
            "consent_health_at": now_iso,
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "demo-donor-3",
            "name": "Arjun Nair",
            "email": "donor3@bloodbridge.demo",
            "phone_e164": "+919000000003",
            "password_hash": hash_password("Donor@123"),
            "role": "donor",
            "auth_provider": "local",
            "language": "hi",
            "city": "Secunderabad",
            "consent_location_at": now_iso,
            "consent_health_at": now_iso,
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "demo-recipient-1",
            "name": "Meera Reddy",
            "email": "recipient@bloodbridge.demo",
            "phone_e164": "+919000000010",
            "password_hash": hash_password("Recipient@123"),
            "role": "recipient",
            "auth_provider": "local",
            "language": "en",
            "city": "Hyderabad",
            "consent_location_at": now_iso,
            "consent_health_at": now_iso,
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "demo-hospital-1",
            "name": "City Care Hospital",
            "organization_name": "City Care Hospital",
            "license_id": "TS-HOSP-2026-041",
            "email": "hospital@bloodbridge.demo",
            "phone_e164": "+919000000020",
            "password_hash": hash_password("Hospital@123"),
            "role": "hospital",
            "auth_provider": "local",
            "language": "en",
            "city": "Hyderabad",
            "consent_location_at": now_iso,
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
        {
            "user_id": "demo-admin-1",
            "name": "Dr. Kavitha Rao (Staff Admin)",
            "email": "admin@bloodbridge.demo",
            "phone_e164": "+919000000099",
            "password_hash": hash_password("Admin@123"),
            "role": "admin",
            "auth_provider": "local",
            "language": "en",
            "city": "Hyderabad",
            "sms_consent": True,
            "high_contrast": False,
            "large_text": False,
            "is_demo": True,
            "status": "active",
            "created_at": now_iso,
        },
    ]
    for u in demo_users:
        repo.put_item("users", u)

    # Donor profiles
    donors = [
        ("demo-donor-1", "Ravi Kumar", "O-", 17.3850, 78.4867, (today - timedelta(days=120)).isoformat(), 6, "CARD-DEMO-O001"),
        ("demo-donor-2", "Lakshmi Devi", "A+", 17.4239, 78.4738, (today - timedelta(days=110)).isoformat(), 4, "CARD-DEMO-A002"),
        ("demo-donor-3", "Arjun Nair", "AB+", 17.4399, 78.4983, (today - timedelta(days=30)).isoformat(), 3, "CARD-DEMO-AB03"),
    ]
    gap = default_settings["eligibility_gap_days"]
    for uid, name, grp, lat, lng, last_don, count, card_tok in donors:
        gh = encode_geohash(lat, lng, 5)
        next_elig = (date.fromisoformat(last_don) + timedelta(days=gap)).isoformat()
        is_avail = date.fromisoformat(next_elig) <= today
        repo.put_item(
            "donor_profiles",
            {
                "user_id": uid,
                "name": name,
                "blood_group": grp,
                "city": "Hyderabad" if uid != "demo-donor-3" else "Secunderabad",
                "lat": lat,
                "lng": lng,
                "geohash": gh,
                "available": is_avail,
                "avail_geo_key": f"{'YES' if is_avail else 'NO'}#{gh}",
                "last_donation_date": last_don,
                "next_eligible_date": next_elig,
                "donation_count": count,
                "sms_alert_consent": True,
                "consent_location_at": now_iso,
                "consent_health_at": now_iso,
                "card_token": card_tok,
                "updated_at": now_iso,
            },
        )

    # Seed inventory units (mix of healthy stock, low stock, and near-expiry)
    stock_plan = [
        ("A+", "whole_blood", 6, 20),
        ("A+", "platelets", 2, 3),     # near expiry!
        ("A-", "whole_blood", 2, 18),
        ("B+", "whole_blood", 7, 25),
        ("B+", "plasma", 4, 180),
        ("B-", "prbc", 1, 12),         # low stock!
        ("AB+", "whole_blood", 4, 22),
        ("AB+", "plasma", 3, 120),
        ("AB-", "whole_blood", 1, 4),  # low stock + near expiry!
        ("O+", "whole_blood", 8, 28),
        ("O+", "prbc", 3, 30),
        ("O-", "whole_blood", 2, 14),  # low stock (threshold 3)
        ("O-", "prbc", 1, 3),          # near expiry
    ]
    unit_num = 1001
    for grp, comp, count, days_left in stock_plan:
        for i in range(count):
            unit_id = f"BAG-{unit_num}"
            unit_num += 1
            exp_offset = days_left + (i % 5 if days_left > 10 else 0)
            repo.put_item(
                "inventory",
                {
                    "unit_id": unit_id,
                    "bag_number": unit_id,
                    "blood_group": grp,
                    "component": comp,
                    "group_component": f"{grp}#{comp}",
                    "volume_ml": 350 if comp != "platelets" else 200,
                    "collected_date": (today - timedelta(days=5)).isoformat(),
                    "expiry_date": (today + timedelta(days=exp_offset)).isoformat(),
                    "storage_temp": "2-6°C" if comp in ("whole_blood", "prbc") else ("20-24°C" if comp == "platelets" else "-18°C"),
                    "status": "available",
                    "notes": "Demo unit",
                    "created_at": now_iso,
                },
            )

    # Sample requests showing Bridge Tracker stages
    sample_requests = [
        {
            "request_id": "REQ-DEMO-101",
            "requester_id": "demo-recipient-1",
            "requester_role": "recipient",
            "requester_name": "Meera Reddy",
            "patient_label": "Emergency Ward Bed 4",
            "blood_group": "O-",
            "component": "whole_blood",
            "units_needed": 1,
            "urgency": "sos",
            "hospital_name": "City Care Hospital",
            "city": "Hyderabad",
            "lat": 17.3920,
            "lng": 78.4810,
            "status": "donor_found",
            "matched_donor_id": "demo-donor-1",
            "staff_confirmed": False,
            "is_guest": False,
            "created_at": (datetime.now(timezone.utc) - timedelta(minutes=35)).isoformat(),
            "updated_at": now_iso,
        },
        {
            "request_id": "REQ-DEMO-102",
            "requester_id": "demo-hospital-1",
            "requester_role": "hospital",
            "requester_name": "City Care Hospital",
            "patient_label": "OT Surgery Unit B",
            "blood_group": "A+",
            "component": "prbc",
            "units_needed": 2,
            "urgency": "urgent",
            "hospital_name": "City Care Hospital",
            "city": "Hyderabad",
            "lat": 17.4100,
            "lng": 78.4750,
            "status": "completed",
            "matched_donor_id": "demo-donor-2",
            "staff_confirmed": True,
            "staff_confirmed_by": "demo-admin-1",
            "staff_confirmed_at": now_iso,
            "is_guest": False,
            "created_at": (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(),
            "updated_at": now_iso,
        },
    ]
    for r in sample_requests:
        repo.put_item("requests", r)

    repo.put_item(
        "request_matches",
        {
            "request_id": "REQ-DEMO-101",
            "donor_id": "demo-donor-1",
            "donor_name": "Ravi Kumar",
            "donor_blood_group": "O-",
            "distance_km": 0.99,
            "compatibility_score": 100,
            "match_status": "notified",
            "status_updated_key": f"notified#{now_iso}",
            "notified_at": now_iso,
            "responded_at": None,
            "sns_message_id": "demo-seed-msg-1",
        },
    )
    repo.put_item(
        "request_matches",
        {
            "request_id": "REQ-DEMO-102",
            "donor_id": "demo-donor-2",
            "donor_name": "Lakshmi Devi",
            "donor_blood_group": "A+",
            "distance_km": 1.55,
            "compatibility_score": 100,
            "match_status": "staff_confirmed",
            "status_updated_key": f"staff_confirmed#{now_iso}",
            "notified_at": now_iso,
            "responded_at": now_iso,
            "sns_message_id": "demo-seed-msg-2",
        },
    )

    repo.put_item(
        "donations",
        {
            "appointment_id": f"APT-{uuid.uuid4().hex[:6].upper()}",
            "donor_id": "demo-donor-1",
            "donor_name": "Ravi Kumar",
            "blood_group": "O-",
            "scheduled_date": (today + timedelta(days=3)).isoformat(),
            "scheduled_at": f"{(today + timedelta(days=3)).isoformat()}T10:30:00+05:30",
            "slot_label": "10:30 AM - 11:00 AM",
            "center_name": default_settings["blood_bank_name"],
            "status": "scheduled",
            "created_at": now_iso,
        },
    )

    repo.put_item("settings", {"setting_key": "seeded_demo_v1", "value": True, "updated_at": now_iso})
    return True

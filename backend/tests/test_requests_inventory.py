"""Phase 2 tests: compatibility matrix, matching, phone privacy gate, staff confirmation, expiry, eligibility gap, QR."""

from __future__ import annotations

from datetime import date, timedelta

from app.services.qr_service import generate_qr_svg
from app.utils.compatibility import compatible_donor_groups, is_compatible
from tests.conftest import api_headers, login_as


def test_component_compatibility_rules():
    # Whole blood / PRBC: O- is universal donor, AB+ is universal recipient
    assert is_compatible("O-", "AB+", "whole_blood") is True
    assert is_compatible("AB+", "O-", "prbc") is False
    assert "O-" in compatible_donor_groups("A+", "whole_blood")

    # Plasma (FFP): reverse ABO compatibility (AB donor -> O recipient)
    assert is_compatible("AB+", "O-", "plasma") is True
    assert is_compatible("O-", "AB+", "plasma") is False


def test_qr_svg_generated_and_public_verify_hides_phone(client):
    svg = generate_qr_svg("https://bloodbridge.example/verify?token=CARD-DEMO-O001")
    assert svg.startswith("<svg")
    assert "<rect" in svg

    login_as(client, "donor@bloodbridge.demo", "Donor@123")
    r = client.get("/api/donors/card")
    assert r.status_code == 200
    card = r.get_json()["card"]
    assert card["card_token"] == "CARD-DEMO-O001"
    assert "<svg" in card["qr_svg"]

    # Public verification must NEVER leak donor phone or email
    client.post("/api/auth/logout", headers=api_headers(client))
    v = client.get("/api/donors/verify/CARD-DEMO-O001")
    assert v.status_code == 200
    body = v.get_json()
    assert body["valid"] is True
    assert "phone" not in body
    assert "phone_e164" not in body
    assert "email" not in body


def test_donor_phone_hidden_until_accepted_and_staff_confirms(client):
    # Recipient creates O- request -> matches demo-donor-1 (Ravi Kumar)
    login_as(client, "recipient@bloodbridge.demo", "Recipient@123")
    cr = client.post(
        "/api/requests",
        json={
            "blood_group": "O-",
            "component": "whole_blood",
            "units_needed": 1,
            "urgency": "sos",
            "hospital_name": "Apollo Jubilee",
            "city": "Hyderabad",
            "lat": 17.390,
            "lng": 78.485,
            "consent_location": True,
        },
        headers=api_headers(client),
    )
    assert cr.status_code == 201, cr.get_json()
    req_data = cr.get_json()["request"]
    req_id = req_data["request_id"]
    assert req_data["status"] == "donor_found"
    assert req_data["donor_phone_revealed"] is False
    assert req_data["matched_donor_phone"] is None
    assert req_data["matches"][0]["phone_hidden"] is True
    assert "+919000000001" not in str(req_data)

    # Donor accepts alert
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "donor@bloodbridge.demo", "Donor@123")
    acc = client.post(
        f"/api/donors/alerts/{req_id}/respond",
        json={"decision": "accept"},
        headers=api_headers(client),
    )
    assert acc.status_code == 200
    assert acc.get_json()["request_status"] == "accepted"

    # Recipient can now see donor phone, but staff_confirmed is still False
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "recipient@bloodbridge.demo", "Recipient@123")
    det = client.get(f"/api/requests/{req_id}").get_json()["request"]
    assert det["donor_phone_revealed"] is True
    assert det["matched_donor_phone"] == "+919000000001"
    assert det["staff_confirmed"] is False

    # Admin performs final staff confirmation & completion
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "admin@bloodbridge.demo", "Admin@123")
    conf = client.post(
        f"/api/requests/{req_id}/confirm",
        json={"action": "complete", "notes": "Cross-match negative, unit released."},
        headers=api_headers(client),
    )
    assert conf.status_code == 200
    final_req = conf.get_json()["request"]
    assert final_req["status"] == "completed"
    assert final_req["staff_confirmed"] is True


def test_inventory_expiry_low_stock_and_admin_eligibility_gap(client):
    # Public summary works without login
    s = client.get("/api/inventory/summary?blood_group=O-&component=whole_blood").get_json()
    assert s["totals"]["available_units"] > 0
    assert s["totals"]["near_expiry_units"] > 0
    assert "O-" in s["totals"]["low_stock_groups"]
    assert s["query"]["compatible_donor_groups"] == ["O-"]

    # Non-admin cannot add inventory units or update eligibility gap
    login_as(client, "donor@bloodbridge.demo", "Donor@123")
    assert client.post("/api/inventory/units", json={"blood_group": "O+"}, headers=api_headers(client)).status_code == 403
    assert client.patch("/api/inventory/admin/settings", json={"eligibility_gap_days": 120}, headers=api_headers(client)).status_code == 403

    # Admin adds an expired unit and updates eligibility gap
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "admin@bloodbridge.demo", "Admin@123")
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    add = client.post(
        "/api/inventory/units",
        json={"blood_group": "O+", "component": "platelets", "expiry_date": yesterday, "volume_ml": 200},
        headers=api_headers(client),
    )
    assert add.status_code == 201
    assert add.get_json()["summary"]["totals"]["expired_units"] >= 1

    upd = client.patch(
        "/api/inventory/admin/settings",
        json={"eligibility_gap_days": 120},
        headers=api_headers(client),
    )
    assert upd.status_code == 200
    assert upd.get_json()["updated"]["eligibility_gap_days"] == 120

    dash = client.get("/api/inventory/admin/dashboard").get_json()
    assert dash["settings"]["eligibility_gap_days"] == 120
    assert len(dash["charts"]["stock_by_group"]["labels"]) == 8
    assert len(dash["audit_logs"]) > 0


def test_ineligible_donor_blocked_from_scheduling(client):
    # demo-donor-3 donated 30 days ago (90-day gap -> ineligible)
    login_as(client, "donor3@bloodbridge.demo", "Donor@123")
    r = client.post(
        "/api/donors/donations",
        json={"scheduled_date": (date.today() + timedelta(days=2)).isoformat()},
        headers=api_headers(client),
    )
    assert r.status_code == 400
    assert "not yet eligible" in r.get_json()["error"].lower()

"""Phase 5 end-to-end flow: Guest SOS OTP -> Donor Alert -> Accept -> Phone Reveal -> Staff Confirm."""

from __future__ import annotations

from tests.conftest import api_headers, login_as


def test_full_guest_sos_to_staff_completed_bridge_flow(client):
    # 1. Guest requests OTP and verifies phone for emergency SOS
    send = client.post(
        "/api/auth/otp/send",
        json={"phone": "9998887776", "purpose": "guest_sos"},
        headers=api_headers(client),
    )
    assert send.status_code == 200
    otp = send.get_json()["demo_otp"]

    ver = client.post(
        "/api/auth/otp/verify",
        json={"phone": "9998887776", "purpose": "guest_sos", "code": otp},
        headers=api_headers(client),
    )
    assert ver.status_code == 200

    # 2. Guest raises emergency O- SOS request -> donor-1 alerted, phone stays hidden
    req_resp = client.post(
        "/api/requests",
        json={
            "requester_name": "Kiran Guest",
            "hospital_name": "NIMS Emergency",
            "blood_group": "O-",
            "component": "whole_blood",
            "units_needed": 1,
            "urgency": "sos",
        },
        headers=api_headers(client),
    )
    assert req_resp.status_code == 201
    req = req_resp.get_json()["request"]
    req_id = req["request_id"]
    assert req["is_guest"] is True
    assert req["status"] == "donor_found"
    assert req["donor_phone_revealed"] is False

    # 3. Matching donor signs in and accepts alert
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "donor@bloodbridge.demo", "Donor@123")
    alerts = client.get("/api/donors/alerts").get_json()["alerts"]
    assert any(a["request_id"] == req_id for a in alerts)

    acc = client.post(
        f"/api/donors/alerts/{req_id}/respond",
        json={"decision": "accept"},
        headers=api_headers(client),
    )
    assert acc.status_code == 200

    # 4. Admin verifies final cross-match and completes bridge lifecycle
    client.post("/api/auth/logout", headers=api_headers(client))
    login_as(client, "admin@bloodbridge.demo", "Admin@123")
    conf = client.post(
        f"/api/requests/{req_id}/confirm",
        json={"action": "complete"},
        headers=api_headers(client),
    )
    assert conf.status_code == 200
    assert conf.get_json()["request"]["status"] == "completed"
    assert conf.get_json()["request"]["staff_confirmed"] is True

    # 5. Demo outbox & audit logs capture the whole flow
    outbox = client.get("/api/auth/demo-outbox").get_json()["messages"]
    assert len(outbox) >= 2
    audit = client.get("/api/inventory/admin/dashboard").get_json()["audit_logs"]
    actions = {a["action"] for a in audit}
    assert {"guest_otp_verified", "blood_request_created", "donor_accepted_request", "staff_request_complete"}.issubset(actions)


def test_production_config_rejects_demo_mode():
    from config import Config
    import pytest

    class BadProd(Config):
        IS_PRODUCTION = True
        APP_ENV = "production"
        DEMO_MODE = True

    with pytest.raises(RuntimeError):
        BadProd.validate_for_production()

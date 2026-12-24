"""Phase 1 tests: Roles, no public admin, password hashing, OTP rate limits, CSRF, Google, consent."""

from __future__ import annotations

from tests.conftest import api_headers, login_as


def test_health_and_public_config(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.get_json()["status"] == "ok"

    cfg = client.get("/api/auth/config").get_json()
    assert cfg["demo_mode"] is True
    assert "te" in cfg["enabled_languages"]
    assert "SECRET_KEY" not in cfg


def test_admin_signup_blocked_publicly(client):
    headers = api_headers(client)
    r = client.post(
        "/api/auth/signup/admin",
        json={
            "name": "Fake Admin",
            "email": "evil@bloodbridge.demo",
            "phone": "+919888877777",
            "password": "Password123",
        },
        headers=headers,
    )
    assert r.status_code == 403
    assert r.get_json()["code"] == "admin_signup_forbidden"


def test_csrf_required_on_state_change(client):
    r = client.post(
        "/api/auth/login",
        json={"email": "donor@bloodbridge.demo", "password": "Donor@123"},
    )
    assert r.status_code == 400
    assert r.get_json()["code"] == "csrf_error"


def test_donor_signup_requires_health_and_location_consent(client):
    headers = api_headers(client)
    # Missing health consent
    r = client.post(
        "/api/auth/signup/donor",
        json={
            "name": "New Donor",
            "email": "newdonor@test.org",
            "phone": "9876543210",
            "password": "Password1",
            "blood_group": "O+",
            "consent_health": False,
        },
        headers=headers,
    )
    assert r.status_code == 400

    # Coordinates without location consent rejected
    r2 = client.post(
        "/api/auth/signup/donor",
        json={
            "name": "New Donor",
            "email": "newdonor@test.org",
            "phone": "9876543210",
            "password": "Password1",
            "blood_group": "O+",
            "consent_health": True,
            "consent_location": False,
            "lat": 17.38,
            "lng": 78.48,
        },
        headers=headers,
    )
    assert r2.status_code == 400

    # Valid donor signup
    r3 = client.post(
        "/api/auth/signup/donor",
        json={
            "name": "Sita Rama",
            "email": "sita@test.org",
            "phone": "9876543210",
            "password": "Password1",
            "blood_group": "B+",
            "city": "Hyderabad",
            "consent_health": True,
            "consent_location": True,
            "sms_consent": True,
            "lat": 17.385,
            "lng": 78.486,
        },
        headers=headers,
    )
    assert r3.status_code == 201, r3.get_json()
    data = r3.get_json()["user"]
    assert data["role"] == "donor"
    assert data["phone_e164"] == "+919876543210"
    assert data["consent_health"] is True
    assert data["consent_location"] is True


def test_recipient_and_hospital_signup(client):
    headers = api_headers(client)
    r_rec = client.post(
        "/api/auth/signup/recipient",
        json={
            "name": "Anitha Rao",
            "email": "anitha@test.org",
            "phone": "9876500001",
            "password": "Password1",
        },
        headers=headers,
    )
    assert r_rec.status_code == 201
    assert r_rec.get_json()["user"]["role"] == "recipient"

    client.post("/api/auth/logout", headers=api_headers(client))
    r_hosp = client.post(
        "/api/auth/signup/hospital",
        json={
            "name": "Sunrise Care Hospital",
            "email": "sunrise@test.org",
            "phone": "9876500002",
            "password": "Password1",
            "license_id": "TS-HOSP-998",
        },
        headers=api_headers(client),
    )
    assert r_hosp.status_code == 201
    assert r_hosp.get_json()["user"]["role"] == "hospital"


def test_otp_login_guest_sos_and_rate_limit(client):
    headers = api_headers(client)
    # 1. Guest SOS OTP flow
    send_r = client.post(
        "/api/auth/otp/send",
        json={"phone": "9123456789", "purpose": "guest_sos"},
        headers=headers,
    )
    assert send_r.status_code == 200
    demo_code = send_r.get_json()["demo_otp"]

    # Wrong OTP fails
    bad = client.post(
        "/api/auth/otp/verify",
        json={"phone": "9123456789", "purpose": "guest_sos", "code": "000000" if demo_code != "000000" else "111111"},
        headers=headers,
    )
    assert bad.status_code == 401

    # Correct OTP verifies guest
    ok = client.post(
        "/api/auth/otp/verify",
        json={"phone": "9123456789", "purpose": "guest_sos", "code": demo_code},
        headers=headers,
    )
    assert ok.status_code == 200
    assert ok.get_json()["guest_verified"] is True

    # 2. OTP send rate limit per destination (max 3 per 15 min)
    for i in range(3):
        r = client.post(
            "/api/auth/otp/send",
            json={"phone": "9000000001", "purpose": "login"},
            headers=headers,
        )
        assert r.status_code == 200, f"send {i} failed"
    blocked = client.post(
        "/api/auth/otp/send",
        json={"phone": "9000000001", "purpose": "login"},
        headers=headers,
    )
    assert blocked.status_code == 429


def test_password_hashed_and_not_returned(client, app):
    user = login_as(client, "donor@bloodbridge.demo", "Donor@123")
    assert "password_hash" not in user
    stored = app.extensions["repo"].get_item("users", user["user_id"])
    assert stored["password_hash"] != "Donor@123"
    assert stored["password_hash"].startswith("scrypt:")


def test_google_demo_signin_cannot_create_admin(client):
    headers = api_headers(client)
    r = client.post(
        "/api/auth/google",
        json={"id_token": "demo-google-token:guser@test.org:Google User", "role": "admin"},
        headers=headers,
    )
    assert r.status_code == 200
    assert r.get_json()["user"]["role"] == "recipient"

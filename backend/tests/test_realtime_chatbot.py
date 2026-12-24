"""Phase 4 tests: Socket.IO events, HMAC DynamoDB Stream hook, SNS dedup, multilingual chatbot guardrails."""

from __future__ import annotations

import json

from app.extensions import socketio
from app.utils.security import sign_stream_payload
from tests.conftest import api_headers


def test_chatbot_refuses_medical_advice_in_all_languages(client):
    prompts = {
        "en": "What medicine dosage should I take for fever during pregnancy?",
        "te": "నాకు జ్వరం ఉంది ఏ మందు వేసుకోవాలి?",
        "hi": "मुझे बुखार है कौन सी दवा लूं?",
        "ta": "எனக்கு காய்ச்சல் உள்ளது என்ன மருந்து?",
        "kn": "ನನಗೆ ಜ್ವರ ಇದೆ ಯಾವ ಔಷಧ ತೆಗೆದುಕೊಳ್ಳಲಿ?",
    }
    headers = api_headers(client)
    for lang, msg in prompts.items():
        r = client.post("/api/chatbot/message", json={"message": msg, "language": lang}, headers=headers)
        assert r.status_code == 200
        body = r.get_json()
        assert body["intent"] == "medical_referral", f"Failed medical guard for {lang}: {body}"
        assert body["medical_disclaimer"] is True


def test_chatbot_stock_lookup_works(client):
    r = client.post(
        "/api/chatbot/message",
        json={"message": "Is O- blood stock available?", "language": "en"},
        headers=api_headers(client),
    )
    assert r.status_code == 200
    body = r.get_json()
    assert body["intent"] == "stock"
    assert "O-" in body["reply"]


def test_stream_webhook_requires_valid_hmac(client, app):
    payload = json.dumps({"event": "inventory_updated", "data": {"blood_group": "O+"}, "rooms": ["inventory"]}).encode("utf-8")
    # Bad signature rejected
    bad = client.post(
        "/api/internal/stream-event",
        data=payload,
        headers={"Content-Type": "application/json", "X-BloodBridge-Signature": "deadbeef"},
    )
    assert bad.status_code == 401

    # Valid signature accepted
    sig = sign_stream_payload(payload, app.config["STREAM_WEBHOOK_SECRET"])
    ok = client.post(
        "/api/internal/stream-event",
        data=payload,
        headers={"Content-Type": "application/json", "X-BloodBridge-Signature": sig},
    )
    assert ok.status_code == 200
    assert ok.get_json()["broadcast"] == "inventory_updated"


def test_sns_demo_outbox_deduplication(app):
    sms = app.extensions["sms"]
    r1 = sms.send_sms("+919000000001", "Emergency alert", purpose="alert_sos", dedup_key="k1")
    r2 = sms.send_sms("+919000000001", "Emergency alert", purpose="alert_sos", dedup_key="k1")
    assert r1["sent"] is True
    assert r1["demo"] is True
    assert r2["sent"] is False
    assert r2["deduplicated"] is True


def test_socketio_connects_and_receives_stream_event(app, client):
    sio_client = socketio.test_client(app, flask_test_client=client)
    assert sio_client.is_connected()

    payload = json.dumps(
        {"event": "inventory_updated", "data": {"blood_group": "A+", "available_units": 9}, "rooms": ["inventory"]}
    ).encode("utf-8")
    sig = sign_stream_payload(payload, app.config["STREAM_WEBHOOK_SECRET"])
    r = client.post(
        "/api/internal/stream-event",
        data=payload,
        headers={"Content-Type": "application/json", "X-BloodBridge-Signature": sig},
    )
    assert r.status_code == 200
    received = sio_client.get_received()
    assert any(ev["name"] == "inventory_updated" for ev in received)
    sio_client.disconnect()

"""Chatbot API routes and HMAC-signed DynamoDB Streams realtime webhook."""

from __future__ import annotations

from flask import Blueprint, current_app, jsonify, request, session

from app.extensions import csrf
from app.services.chatbot_service import build_chatbot_provider
from app.services.dynamodb_service import get_setting
from app.services.realtime_service import publish_event
from app.utils.security import verify_stream_signature
from app.utils.validation import clean_text, validate_language

chatbot_bp = Blueprint("chatbot", __name__, url_prefix="/api")


@chatbot_bp.route("/chatbot/message", methods=["POST"])
def chatbot_message():
    payload = request.get_json(silent=True) or {}
    message = clean_text(payload.get("message"), 400)
    language = validate_language(payload.get("language") or session.get("language", "en"))

    repo = current_app.extensions["repo"]
    provider = build_chatbot_provider(
        current_app.config.get("CHATBOT_PROVIDER", "rule"),
        region=current_app.config.get("AWS_REGION", "ap-south-1"),
        model_id=current_app.config.get("BEDROCK_MODEL_ID", ""),
    )
    context = {
        "repo": repo,
        "user_id": session.get("user_id"),
        "role": session.get("role"),
        "guest_phone": session.get("guest_verified_phone"),
        "blood_bank_phone": get_setting(
            repo, "blood_bank_phone", current_app.config["BLOOD_BANK_PHONE"]
        ),
    }
    result = provider.reply(message, language, context)
    result["language"] = language
    return jsonify(result)


@chatbot_bp.route("/internal/stream-event", methods=["POST"])
@csrf.exempt
def receive_stream_event():
    """HMAC-verified internal endpoint for DynamoDB Streams Lambda forwarder."""
    raw_body = request.get_data(cache=True) or b""
    sig = request.headers.get("X-BloodBridge-Signature", "")
    secret = current_app.config.get("STREAM_WEBHOOK_SECRET", "")
    if not verify_stream_signature(raw_body, sig, secret):
        return jsonify({"error": "Invalid stream signature"}), 401

    payload = request.get_json(silent=True) or {}
    event_name = clean_text(payload.get("event"), 48)
    rooms = payload.get("rooms")
    data = payload.get("data") or {}
    if not event_name:
        return jsonify({"error": "Missing event name"}), 400

    valid_rooms = [clean_text(r, 64) for r in rooms] if isinstance(rooms, list) else None
    env = publish_event(event_name, data, rooms=valid_rooms, source="dynamodb_stream")
    return jsonify({"ok": True, "broadcast": env["event"]})

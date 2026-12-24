"""Security helpers: password hashing, HMAC OTP, webhook signing, RBAC, phone masking."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from functools import wraps
from typing import Callable

from flask import current_app, jsonify, session
from werkzeug.security import check_password_hash, generate_password_hash


def hash_password(plain_password: str) -> str:
    return generate_password_hash(plain_password, method="scrypt")


def verify_password(password_hash: str, plain_password: str) -> bool:
    if not password_hash or not plain_password:
        return False
    return check_password_hash(password_hash, plain_password)


def generate_otp_code(length: int = 6) -> str:
    return "".join(str(secrets.randbelow(10)) for _ in range(length))


def hash_otp(destination: str, purpose: str, code: str, secret_key: str) -> str:
    payload = f"{destination.strip().lower()}:{purpose.strip().lower()}:{code.strip()}"
    return hmac.new(
        secret_key.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def verify_otp_hash(
    stored_hash: str, destination: str, purpose: str, code: str, secret_key: str
) -> bool:
    expected = hash_otp(destination, purpose, code, secret_key)
    return hmac.compare_digest(stored_hash or "", expected)


def sign_stream_payload(raw_body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()


def verify_stream_signature(raw_body: bytes, signature: str, secret: str) -> bool:
    if not signature or not secret:
        return False
    expected = sign_stream_payload(raw_body, secret)
    return hmac.compare_digest(signature.strip(), expected)


def mask_phone(phone_e164: str | None) -> str:
    """Mask donor phone number until donor accepts the request."""
    if not phone_e164:
        return "Hidden"
    cleaned = str(phone_e164).strip()
    if len(cleaned) <= 4:
        return "••••"
    prefix = cleaned[:3] if cleaned.startswith("+") else ""
    last4 = cleaned[-4:]
    dots = "•" * max(4, len(cleaned) - len(prefix) - 4)
    return f"{prefix} {dots}{last4}".strip()


def current_user_id() -> str | None:
    return session.get("user_id")


def current_user_role() -> str | None:
    return session.get("role")


def require_auth(fn: Callable) -> Callable:
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return jsonify({"error": "Authentication required", "code": "auth_required"}), 401
        return fn(*args, **kwargs)

    return wrapper


def require_roles(*allowed_roles: str) -> Callable:
    allowed = {r.lower() for r in allowed_roles}

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args, **kwargs):
            uid = session.get("user_id")
            role = (session.get("role") or "").lower()
            if not uid:
                return jsonify({"error": "Authentication required", "code": "auth_required"}), 401
            if role not in allowed:
                return jsonify({"error": "Forbidden for your role", "code": "forbidden"}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_auth_or_verified_guest(fn: Callable) -> Callable:
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if session.get("user_id") or session.get("guest_verified_phone"):
            return fn(*args, **kwargs)
        return (
            jsonify(
                {
                    "error": "Please sign in or verify your phone with OTP first.",
                    "code": "verification_required",
                }
            ),
            401,
        )

    return wrapper


def get_client_ip(request_obj) -> str:
    # Behind Nginx reverse proxy, use X-Real-IP when present
    real_ip = request_obj.headers.get("X-Real-IP")
    if real_ip:
        return real_ip.strip()
    forwarded = request_obj.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request_obj.remote_addr or "unknown"


def is_demo_mode() -> bool:
    return bool(current_app.config.get("DEMO_MODE") and not current_app.config.get("IS_PRODUCTION"))

"""Environment-driven configuration for BloodBridge with production safety checks."""

from __future__ import annotations

import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
FRONTEND_DIR = PROJECT_ROOT / "frontend"

# Load local .env if present (never overrides explicit environment variables)
load_dotenv(BACKEND_DIR / ".env", override=False)


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _as_int(value: str | None, default: int) -> int:
    try:
        return int(value) if value is not None else default
    except ValueError:
        return default


class Config:
    APP_ENV: str = os.getenv("APP_ENV", "development").strip().lower()
    IS_PRODUCTION: bool = APP_ENV == "production"

    DEMO_MODE: bool = _as_bool(os.getenv("DEMO_MODE"), default=not IS_PRODUCTION)
    SERVE_FRONTEND_LOCALLY: bool = _as_bool(
        os.getenv("SERVE_FRONTEND_LOCALLY"), default=not IS_PRODUCTION
    )
    STORAGE_BACKEND: str = os.getenv(
        "STORAGE_BACKEND", "dynamodb" if IS_PRODUCTION else "local"
    ).strip().lower()
    SEED_DEMO_DATA: bool = _as_bool(os.getenv("SEED_DEMO_DATA"), default=DEMO_MODE)

    SECRET_KEY: str = os.getenv("SECRET_KEY", "") or (
        "" if IS_PRODUCTION else "dev-local-bloodbridge-secret-change-in-prod-9f2a"
    )
    STREAM_WEBHOOK_SECRET: str = os.getenv("STREAM_WEBHOOK_SECRET", "") or (
        "" if IS_PRODUCTION else "dev-stream-webhook-secret-change-in-prod"
    )

    # AWS configuration (uses EC2 IAM instance role; never hardcode AWS keys)
    AWS_REGION: str = os.getenv("AWS_REGION", "ap-south-1")
    DYNAMODB_TABLE_PREFIX: str = os.getenv("DYNAMODB_TABLE_PREFIX", "bloodbridge_")
    CLOUDWATCH_ENABLED: bool = _as_bool(os.getenv("CLOUDWATCH_ENABLED"), default=False)
    CLOUDWATCH_LOG_GROUP: str = os.getenv("CLOUDWATCH_LOG_GROUP", "/bloodbridge/app")

    # Messaging / SNS
    SMS_PROVIDER: str = os.getenv(
        "SMS_PROVIDER", "sns" if IS_PRODUCTION else "demo"
    ).strip().lower()
    SNS_SENDER_ID: str = os.getenv("SNS_SENDER_ID", "BLDBRG")
    SNS_EMERGENCY_TOPIC_ARN: str = os.getenv("SNS_EMERGENCY_TOPIC_ARN", "")

    # Realtime & Chatbot
    REALTIME_SOURCE: str = os.getenv("REALTIME_SOURCE", "direct").strip().lower()
    CHATBOT_PROVIDER: str = os.getenv("CHATBOT_PROVIDER", "rule").strip().lower()
    BEDROCK_MODEL_ID: str = os.getenv(
        "BEDROCK_MODEL_ID", "anthropic.claude-3-haiku-20240307-v1:0"
    )

    # Google Sign-In
    GOOGLE_CLIENT_ID: str = os.getenv("GOOGLE_CLIENT_ID", "").strip()

    # Blood bank defaults
    BLOOD_BANK_NAME: str = os.getenv("BLOOD_BANK_NAME", "BloodBridge Central Blood Bank")
    BLOOD_BANK_CITY: str = os.getenv("BLOOD_BANK_CITY", "Hyderabad")
    BLOOD_BANK_PHONE: str = os.getenv("BLOOD_BANK_PHONE", "+914012345678")
    DEFAULT_ELIGIBILITY_GAP_DAYS: int = _as_int(
        os.getenv("DEFAULT_ELIGIBILITY_GAP_DAYS"), 90
    )
    DEFAULT_SEARCH_RADIUS_KM: int = _as_int(os.getenv("DEFAULT_SEARCH_RADIUS_KM"), 25)

    # OTP security limits
    OTP_EXPIRY_SECONDS: int = _as_int(os.getenv("OTP_EXPIRY_SECONDS"), 300)
    OTP_MAX_ATTEMPTS: int = _as_int(os.getenv("OTP_MAX_ATTEMPTS"), 5)
    OTP_MAX_SENDS_PER_DEST_15M: int = _as_int(os.getenv("OTP_MAX_SENDS_PER_DEST_15M"), 3)
    OTP_MAX_SENDS_PER_IP_15M: int = _as_int(os.getenv("OTP_MAX_SENDS_PER_IP_15M"), 10)

    # Session & CSRF cookies
    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_SECURE: bool = IS_PRODUCTION
    WTF_CSRF_TIME_LIMIT: int = 3600
    WTF_CSRF_HEADERS: list[str] = ["X-CSRFToken", "X-CSRF-Token"]
    MAX_CONTENT_LENGTH: int = 1 * 1024 * 1024  # 1 MB request cap

    # Paths
    FRONTEND_DIR: str = str(FRONTEND_DIR)
    DEMO_DATA_DIR: str = str(
        Path(os.getenv("DEMO_DATA_DIR", str(BACKEND_DIR / ".demo_data")))
    )
    TESTING: bool = False

    SUPPORTED_LANGUAGES: tuple[str, ...] = ("en", "te", "hi", "ta", "kn")
    PUBLIC_ROLES: tuple[str, ...] = ("donor", "recipient", "hospital")
    ALL_ROLES: tuple[str, ...] = ("donor", "recipient", "hospital", "admin")

    @classmethod
    def validate_for_production(cls) -> None:
        if not cls.IS_PRODUCTION:
            return
        if cls.DEMO_MODE:
            raise RuntimeError("DEMO_MODE must be false in production.")
        if cls.SEED_DEMO_DATA:
            raise RuntimeError("SEED_DEMO_DATA must be false in production.")
        if not cls.SECRET_KEY or len(cls.SECRET_KEY) < 32 or "change-this" in cls.SECRET_KEY:
            raise RuntimeError("A strong SECRET_KEY (>=32 chars) is required in production.")
        if not cls.STREAM_WEBHOOK_SECRET or "change-this" in cls.STREAM_WEBHOOK_SECRET:
            raise RuntimeError("A strong STREAM_WEBHOOK_SECRET is required in production.")
        if cls.STORAGE_BACKEND != "dynamodb":
            raise RuntimeError("STORAGE_BACKEND must be 'dynamodb' in production.")


class TestConfig(Config):
    APP_ENV = "testing"
    IS_PRODUCTION = False
    TESTING = True
    DEMO_MODE = True
    STORAGE_BACKEND = "local"
    SEED_DEMO_DATA = True
    SMS_PROVIDER = "demo"
    CLOUDWATCH_ENABLED = False
    SECRET_KEY = secrets.token_hex(32)
    STREAM_WEBHOOK_SECRET = secrets.token_hex(32)
    SESSION_COOKIE_SECURE = False
    WTF_CSRF_ENABLED = True

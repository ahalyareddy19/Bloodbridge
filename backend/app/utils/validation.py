"""Strict input validation and normalization helpers."""

from __future__ import annotations

import re

BLOOD_GROUPS = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")
COMPONENTS = ("whole_blood", "prbc", "platelets", "plasma", "cryo")
URGENCY_LEVELS = ("normal", "urgent", "sos")
SUPPORTED_LANGUAGES = ("en", "te", "hi", "ta", "kn")
PUBLIC_ROLES = ("donor", "recipient", "hospital")

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_text(value, max_len: int = 200, default: str = "") -> str:
    if value is None:
        return default
    text = _CONTROL_CHARS_RE.sub("", str(value)).strip()
    return text[:max_len]


def normalize_email(value: str | None) -> str | None:
    if not value:
        return None
    email = clean_text(value, 160).lower()
    return email if _EMAIL_RE.match(email) else None


def normalize_phone(value: str | None, default_country: str = "+91") -> str | None:
    if not value:
        return None
    raw = re.sub(r"[\s\-()]", "", str(value).strip())
    if raw.startswith("+"):
        return raw if _E164_RE.match(raw) else None
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10 and digits[0] in "6789":
        candidate = f"{default_country}{digits}"
        return candidate if _E164_RE.match(candidate) else None
    if len(digits) == 12 and digits.startswith("91"):
        candidate = f"+{digits}"
        return candidate if _E164_RE.match(candidate) else None
    if 8 <= len(digits) <= 15:
        candidate = f"+{digits}"
        return candidate if _E164_RE.match(candidate) else None
    return None


def validate_password(password: str | None, min_length: int = 8) -> tuple[bool, str]:
    if not password or len(password) < min_length:
        return False, f"Password must be at least {min_length} characters long."
    if not re.search(r"[A-Za-z]", password):
        return False, "Password must include at least one letter."
    if not re.search(r"\d", password):
        return False, "Password must include at least one number."
    return True, ""


def validate_blood_group(value: str | None) -> str | None:
    if not value:
        return None
    normalized = str(value).strip().upper().replace(" ", "")
    return normalized if normalized in BLOOD_GROUPS else None


def validate_component(value: str | None) -> str | None:
    if not value:
        return "whole_blood"
    normalized = str(value).strip().lower().replace(" ", "_")
    aliases = {
        "whole": "whole_blood",
        "rbc": "prbc",
        "packed_rbc": "prbc",
        "packed_red_cells": "prbc",
        "ffp": "plasma",
        "platelet": "platelets",
        "cryoprecipitate": "cryo",
    }
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in COMPONENTS else None


def validate_urgency(value: str | None) -> str | None:
    if not value:
        return "normal"
    normalized = str(value).strip().lower()
    aliases = {"emergency": "sos", "critical": "sos", "high": "urgent", "routine": "normal"}
    normalized = aliases.get(normalized, normalized)
    return normalized if normalized in URGENCY_LEVELS else None


def validate_language(value: str | None) -> str:
    if not value:
        return "en"
    lang = str(value).strip().lower()[:5]
    return lang if lang in SUPPORTED_LANGUAGES else "en"


def validate_coords(lat, lng) -> tuple[float | None, float | None]:
    if lat is None or lng is None or lat == "" or lng == "":
        return None, None
    try:
        lat_f = float(lat)
        lng_f = float(lng)
    except (TypeError, ValueError):
        return None, None
    if not (-90.0 <= lat_f <= 90.0 and -180.0 <= lng_f <= 180.0):
        return None, None
    return round(lat_f, 5), round(lng_f, 5)


def parse_positive_int(value, min_val: int = 1, max_val: int = 50, default: int | None = None):
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    if n < min_val or n > max_val:
        return None
    return n

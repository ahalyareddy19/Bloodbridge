"""Phase 3 tests: 5-language translation parity, PWA manifest/SW, accessibility structure."""

from __future__ import annotations

import json
from pathlib import Path

FRONTEND_DIR = Path(__file__).resolve().parent.parent.parent / "frontend"
LOCALES_DIR = FRONTEND_DIR / "locales"
LANGS = ("en", "te", "hi", "ta", "kn")


def test_all_five_locales_have_exact_key_parity():
    en = json.loads((LOCALES_DIR / "en.json").read_text(encoding="utf-8"))
    en_keys = set(en.keys())
    assert len(en_keys) >= 50

    for lang in LANGS:
        path = LOCALES_DIR / f"{lang}.json"
        assert path.exists(), f"Missing locale file: {path}"
        data = json.loads(path.read_text(encoding="utf-8"))
        missing = en_keys - set(data.keys())
        extra = set(data.keys()) - en_keys
        assert not missing, f"{lang}.json missing keys: {missing}"
        assert not extra, f"{lang}.json unexpected extra keys: {extra}"
        assert all(isinstance(v, str) and v.strip() for v in data.values()), f"{lang}.json has empty values"


def test_pwa_manifest_and_service_worker_valid():
    manifest = json.loads((FRONTEND_DIR / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["name"].startswith("BloodBridge")
    assert manifest["display"] == "standalone"
    assert len(manifest["icons"]) >= 1

    sw = (FRONTEND_DIR / "sw.js").read_text(encoding="utf-8")
    # Ensure auth/API responses are never cached by service worker
    assert "/api/" in sw
    assert "/socket.io" in sw


def test_accessibility_features_present_and_no_aws_in_frontend():
    a11y_js = (FRONTEND_DIR / "js" / "a11y.js").read_text(encoding="utf-8")
    assert "sos_blood" in a11y_js
    assert "call_blood_bank" in a11y_js
    assert "bb-speak-btn" in a11y_js
    assert "bb-mic-btn" in a11y_js
    assert "high-contrast" in a11y_js
    assert "large-text" in a11y_js

    # Verify zero AWS SDK or DB code leaked anywhere into frontend/
    forbidden = ("boto3", "dynamodb", "AWS_SECRET_ACCESS_KEY", "AWS_ACCESS_KEY_ID")
    for p in FRONTEND_DIR.rglob("*"):
        if p.is_file() and p.suffix in {".html", ".js", ".css", ".json"}:
            txt = p.read_text(encoding="utf-8")
            for bad in forbidden:
                assert bad not in txt, f"Forbidden token {bad} found in {p}"

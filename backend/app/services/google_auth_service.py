"""Google Sign-In ID token verification with non-production demo mode fallback."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request


def verify_google_id_token(id_token: str, expected_client_id: str, demo_mode: bool = False) -> tuple[dict | None, str]:
    """Verify Google ID token server-side via Google tokeninfo endpoint.

    Returns (profile_dict, error_message).
    """
    if not id_token or len(id_token) < 10:
        return None, "Missing Google ID token."

    if demo_mode and not expected_client_id and id_token.startswith("demo-google-token:"):
        parts = id_token.split(":", 2)
        email = (parts[1] if len(parts) > 1 else "google.demo@bloodbridge.demo").strip().lower()
        name = (parts[2] if len(parts) > 2 else "Demo Google User").strip()
        return {
            "sub": f"demo-google-{email}",
            "email": email,
            "name": name,
            "email_verified": True,
            "demo": True,
        }, ""

    if not expected_client_id:
        return None, "Google Sign-In is not configured on this server."

    url = "https://oauth2.googleapis.com/tokeninfo?" + urllib.parse.urlencode({"id_token": id_token})
    try:
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError):
        return None, "Could not verify Google token right now."

    if payload.get("aud") != expected_client_id:
        return None, "Google token audience mismatch."
    if str(payload.get("email_verified", "")).lower() not in {"true", "1"}:
        return None, "Google account email is not verified."

    return {
        "sub": str(payload.get("sub", "")),
        "email": str(payload.get("email", "")).lower(),
        "name": str(payload.get("name") or payload.get("email", "User")),
        "email_verified": True,
        "demo": False,
    }, ""

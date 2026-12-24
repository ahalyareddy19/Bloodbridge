"""WSGI entry point and CLI commands for BloodBridge."""

from __future__ import annotations

import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

import click

# Ensure backend directory is importable regardless of cwd
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import create_app
from app.extensions import socketio
from app.services.dynamodb_service import find_user_by_email
from app.services.local_store import seed_demo_data
from app.utils.security import hash_password
from app.utils.validation import normalize_email, normalize_phone, validate_password

app = create_app()


@app.cli.command("create-admin")
@click.option("--email", envvar="INITIAL_ADMIN_EMAIL", prompt=True)
@click.option("--name", envvar="INITIAL_ADMIN_NAME", prompt=True)
@click.option("--phone", envvar="INITIAL_ADMIN_PHONE", prompt=True)
@click.option("--password", envvar="INITIAL_ADMIN_PASSWORD", prompt=True, hide_input=True, confirmation_prompt=True)
def create_admin(email: str, name: str, phone: str, password: str) -> None:
    """Create a Blood Bank Admin account (the ONLY allowed way to create admins)."""
    norm_email = normalize_email(email)
    norm_phone = normalize_phone(phone)
    if not norm_email:
        raise click.ClickException("Invalid email address.")
    if not norm_phone:
        raise click.ClickException("Invalid phone number.")
    pw_ok, pw_err = validate_password(password, min_length=10)
    if not pw_ok:
        raise click.ClickException(pw_err)

    repo = app.extensions["repo"]
    if find_user_by_email(repo, norm_email):
        raise click.ClickException("An account with this email already exists.")

    now_iso = datetime.now(timezone.utc).isoformat()
    uid = f"ADM-{uuid.uuid4().hex[:8].upper()}"
    repo.put_item(
        "users",
        {
            "user_id": uid,
            "name": name.strip(),
            "email": norm_email,
            "phone_e164": norm_phone,
            "password_hash": hash_password(password),
            "role": "admin",
            "auth_provider": "local",
            "language": "en",
            "city": app.config.get("BLOOD_BANK_CITY", "Hyderabad"),
            "sms_consent": True,
            "status": "active",
            "created_at": now_iso,
        },
    )
    app.extensions["audit"].log(
        "admin_created_cli", actor_id="cli", actor_role="system", target_type="user", target_id=uid
    )
    click.echo(f"Admin account created: {norm_email} ({uid})")


@app.cli.command("seed-demo")
def seed_demo() -> None:
    """Seed local demo data (strictly refused in production)."""
    if app.config.get("IS_PRODUCTION"):
        raise click.ClickException("Cannot seed demo data in production.")
    created = seed_demo_data(app.extensions["repo"], app.config)
    click.echo("Demo data seeded." if created else "Demo data already present.")


if __name__ == "__main__":
    port = int(os.getenv("PORT", "5000"))
    host = os.getenv("HOST", "127.0.0.1")
    debug = not app.config.get("IS_PRODUCTION")
    socketio.run(app, host=host, port=port, debug=debug, allow_unsafe_werkzeug=debug)

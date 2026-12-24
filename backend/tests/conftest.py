"""Shared pytest fixtures for BloodBridge backend tests."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import create_app
from app.services.local_store import LocalStore, seed_demo_data
from config import TestConfig


@pytest.fixture()
def app():
    repo = LocalStore(data_dir=str(BACKEND_DIR / ".test_tmp"), persist=False)
    seed_demo_data(repo, {"IS_PRODUCTION": False, "DEFAULT_ELIGIBILITY_GAP_DAYS": 90})
    application = create_app(TestConfig, repo=repo)
    yield application


@pytest.fixture()
def client(app):
    return app.test_client()


def get_csrf(client) -> str:
    resp = client.get("/api/auth/csrf")
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def api_headers(client) -> dict[str, str]:
    return {"X-CSRFToken": get_csrf(client), "Content-Type": "application/json"}


def login_as(client, email: str, password: str) -> dict:
    headers = api_headers(client)
    resp = client.post("/api/auth/login", json={"email": email, "password": password}, headers=headers)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["user"]

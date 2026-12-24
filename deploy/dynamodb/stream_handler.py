"""AWS Lambda handler forwarding DynamoDB Streams events to BloodBridge's Flask-SocketIO hook.

Attach this Lambda to `bloodbridge_requests` and `bloodbridge_inventory` Streams.
Environment variables:
  BLOODBRIDGE_STREAM_URL   e.g. https://bloodbridge.example.com/api/internal/stream-event
  STREAM_WEBHOOK_SECRET    same secret configured on EC2
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import urllib.request


def _sign(body: bytes, secret: str) -> str:
    return hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()


def _forward(event_name: str, data: dict, rooms: list[str]) -> None:
    url = os.environ["BLOODBRIDGE_STREAM_URL"]
    secret = os.environ["STREAM_WEBHOOK_SECRET"]
    raw = json.dumps({"event": event_name, "data": data, "rooms": rooms}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-BloodBridge-Signature": _sign(raw, secret),
        },
    )
    with urllib.request.urlopen(req, timeout=4):
        pass


def lambda_handler(event, _context):
    for record in event.get("Records", []):
        arn = record.get("eventSourceARN", "")
        new_img = record.get("dynamodb", {}).get("NewImage", {})
        if not new_img:
            continue

        if "inventory" in arn:
            _forward(
                "inventory_updated",
                {
                    "unit_id": new_img.get("unit_id", {}).get("S"),
                    "blood_group": new_img.get("blood_group", {}).get("S"),
                    "status": new_img.get("status", {}).get("S"),
                },
                rooms=["inventory"],
            )
        elif "requests" in arn:
            req_id = new_img.get("request_id", {}).get("S", "")
            ev = "request_created" if record.get("eventName") == "INSERT" else "request_updated"
            _forward(
                ev,
                {
                    "request_id": req_id,
                    "status": new_img.get("status", {}).get("S"),
                    "blood_group": new_img.get("blood_group", {}).get("S"),
                },
                rooms=["admin", "hospital", f"request:{req_id}"],
            )
    return {"ok": True}

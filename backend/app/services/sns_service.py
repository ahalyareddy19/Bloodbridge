"""Amazon SNS SMS service with zero-cost Demo Outbox and deduplication."""

from __future__ import annotations

import threading
import uuid
from datetime import datetime, timezone


class SMSService:
    """Sends SMS via Amazon SNS (IAM role) or logs to an in-app Demo Outbox when in demo mode."""

    def __init__(self, provider: str = "demo", region: str = "ap-south-1", sender_id: str = "BLDBRG", topic_arn: str = "", is_production: bool = False):
        self.provider = (provider or "demo").lower()
        self.region = region
        self.sender_id = sender_id
        self.topic_arn = topic_arn
        self.is_production = is_production
        self._lock = threading.RLock()
        self._outbox: list[dict] = []
        self._dedup_keys: set[str] = set()
        self._sns_client = None

    def _get_sns(self):
        if self._sns_client is None:
            import boto3

            # Uses EC2 IAM instance role automatically — no hardcoded AWS keys
            self._sns_client = boto3.client("sns", region_name=self.region)
        return self._sns_client

    def send_sms(self, phone_e164: str, message: str, purpose: str = "alert", dedup_key: str | None = None, metadata: dict | None = None) -> dict:
        with self._lock:
            if dedup_key and dedup_key in self._dedup_keys:
                return {"sent": False, "deduplicated": True, "provider": self.provider, "message_id": None}

        now = datetime.now(timezone.utc).isoformat()
        if self.provider == "sns":
            try:
                client = self._get_sns()
                resp = client.publish(
                    PhoneNumber=phone_e164,
                    Message=message,
                    MessageAttributes={
                        "AWS.SNS.SMS.SenderID": {
                            "DataType": "String",
                            "StringValue": self.sender_id[:11],
                        },
                        "AWS.SNS.SMS.SMSType": {
                            "DataType": "String",
                            "StringValue": "Transactional",
                        },
                    },
                )
                msg_id = resp.get("MessageId")
                if dedup_key:
                    with self._lock:
                        self._dedup_keys.add(dedup_key)
                return {"sent": True, "provider": "sns", "message_id": msg_id, "demo": False}
            except Exception as exc:
                return {"sent": False, "provider": "sns", "error": str(exc), "demo": False}

        # Demo mode: never claim a real SMS was delivered to a carrier
        msg_id = f"demo-sms-{uuid.uuid4().hex[:10]}"
        record = {
            "message_id": msg_id,
            "to": phone_e164,
            "message": message,
            "purpose": purpose,
            "metadata": metadata or {},
            "provider": "demo",
            "created_at": now,
        }
        with self._lock:
            if dedup_key:
                self._dedup_keys.add(dedup_key)
            self._outbox.insert(0, record)
            del self._outbox[100:]
        return {"sent": True, "provider": "demo", "message_id": msg_id, "demo": True}

    def get_demo_outbox(self, limit: int = 30) -> list[dict]:
        if self.is_production:
            return []
        with self._lock:
            return list(self._outbox[:limit])

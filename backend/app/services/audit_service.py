"""Immutable append-only audit logging service."""

from __future__ import annotations

import time
import uuid
from datetime import datetime, timezone


class AuditService:
    def __init__(self, repo, cw_logger=None):
        self.repo = repo
        self.cw_logger = cw_logger

    def log(
        self,
        action: str,
        actor_id: str | None = None,
        actor_role: str | None = None,
        target_type: str | None = None,
        target_id: str | None = None,
        ip: str | None = None,
        details: dict | None = None,
    ) -> dict:
        now = datetime.now(timezone.utc)
        entry = {
            "log_date": now.strftime("%Y-%m-%d"),
            "ts_event_id": f"{now.isoformat()}#{uuid.uuid4().hex[:8]}",
            "timestamp": now.isoformat(),
            "action": action,
            "actor_id": actor_id or "anonymous",
            "actor_role": actor_role or "guest",
            "target_type": target_type or "",
            "target_id": target_id or "",
            "ip": ip or "",
            "details": details or {},
            "expires_at": int(time.time()) + (365 * 86400),
        }
        self.repo.put_item("audit_logs", entry)
        if self.cw_logger:
            self.cw_logger.emit(
                "info",
                "audit",
                action=action,
                actor_id=entry["actor_id"],
                actor_role=entry["actor_role"],
                target_type=entry["target_type"],
                target_id=entry["target_id"],
            )
        return entry

    def recent(self, limit: int = 100) -> list[dict]:
        items = self.repo.list_items("audit_logs")
        items.sort(key=lambda x: x.get("ts_event_id", ""), reverse=True)
        return items[:limit]

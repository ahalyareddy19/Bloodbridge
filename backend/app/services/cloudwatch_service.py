"""Structured JSON logging with optional Amazon CloudWatch Logs export (via IAM role)."""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import datetime, timezone

_logger = logging.getLogger("bloodbridge")
if not _logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)


class CloudWatchLogger:
    def __init__(self, enabled: bool = False, region: str = "ap-south-1", log_group: str = "/bloodbridge/app"):
        self.enabled = enabled
        self.region = region
        self.log_group = log_group
        self._client = None
        self._stream_name = f"app-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}-{uuid.uuid4().hex[:6]}"
        self._sequence_token = None
        self._initialized = False

    def _ensure_stream(self) -> bool:
        if not self.enabled:
            return False
        if self._initialized:
            return self._client is not None
        self._initialized = True
        try:
            import boto3

            # Uses EC2 IAM instance role automatically — no hardcoded AWS keys
            self._client = boto3.client("logs", region_name=self.region)
            try:
                self._client.create_log_group(logGroupName=self.log_group)
            except self._client.exceptions.ResourceAlreadyExistsException:
                pass
            try:
                self._client.create_log_stream(
                    logGroupName=self.log_group, logStreamName=self._stream_name
                )
            except self._client.exceptions.ResourceAlreadyExistsException:
                pass
            return True
        except Exception as exc:
            _logger.warning(json.dumps({"event": "cloudwatch_init_skipped", "reason": str(exc)}))
            self._client = None
            return False

    def emit(self, level: str, event: str, **fields) -> None:
        record = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "level": level.upper(),
            "event": event,
            **fields,
        }
        line = json.dumps(record, default=str, ensure_ascii=False)
        getattr(_logger, level.lower(), _logger.info)(line)

        if self._ensure_stream() and self._client is not None:
            try:
                kwargs = {
                    "logGroupName": self.log_group,
                    "logStreamName": self._stream_name,
                    "logEvents": [{"timestamp": int(time.time() * 1000), "message": line}],
                }
                if self._sequence_token:
                    kwargs["sequenceToken"] = self._sequence_token
                resp = self._client.put_log_events(**kwargs)
                self._sequence_token = resp.get("nextSequenceToken")
            except Exception as exc:
                _logger.warning(json.dumps({"event": "cloudwatch_put_failed", "reason": str(exc)}))

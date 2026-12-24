"""Realtime Socket.IO publisher designed for direct emit and DynamoDB Streams ingestion."""

from __future__ import annotations

from datetime import datetime, timezone

from flask_socketio import join_room

from app.extensions import socketio

_registered_servers: set[int] = set()


def register_socket_handlers() -> None:
    server_id = id(socketio.server)
    if server_id in _registered_servers:
        return
    _registered_servers.add(server_id)

    @socketio.on("connect")
    def handle_connect():
        from flask import session

        join_room("inventory")
        uid = session.get("user_id")
        role = session.get("role")
        if uid:
            join_room(f"user:{uid}")
        if role == "admin":
            join_room("admin")
        if role == "donor" and uid:
            join_room(f"donor:{uid}")
        if role == "hospital":
            join_room("hospital")

    @socketio.on("subscribe_request")
    def handle_subscribe_request(data):
        req_id = (data or {}).get("request_id")
        if req_id and isinstance(req_id, str) and len(req_id) < 48:
            join_room(f"request:{req_id}")


def publish_event(event_name: str, payload: dict, rooms: list[str] | None = None, source: str = "direct") -> dict:
    """Emit a standardized event envelope (compatible with DynamoDB Streams webhook)."""
    envelope = {
        "event": event_name,
        "source": source,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "data": payload,
    }
    try:
        if rooms:
            for room in rooms:
                socketio.emit(event_name, envelope, to=room, namespace="/")
        else:
            socketio.emit(event_name, envelope, namespace="/")
    except Exception:
        pass
    return envelope

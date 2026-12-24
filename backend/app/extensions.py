"""Flask extension singletons."""

from flask_socketio import SocketIO
from flask_wtf.csrf import CSRFProtect

csrf = CSRFProtect()
# Threading mode works cleanly on Windows + Python 3.15 and with simple-websocket/Gunicorn gthread
socketio = SocketIO(async_mode="threading", manage_session=True, cors_allowed_origins=None)

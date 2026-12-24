"""BloodBridge Flask application factory."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from flask import Flask, jsonify, send_from_directory
from flask_wtf.csrf import CSRFError

from app.extensions import csrf, socketio
from app.services.audit_service import AuditService
from app.services.cloudwatch_service import CloudWatchLogger
from app.services.dynamodb_service import build_repository
from app.services.sns_service import SMSService
from config import Config


def create_app(config_class=Config, repo=None) -> Flask:
    config_class.validate_for_production()

    app = Flask(__name__, static_folder=None)
    app.config.from_object(config_class)
    app.permanent_session_lifetime = timedelta(hours=12)

    csrf.init_app(app)
    socketio.init_app(app)
    from app.services.realtime_service import register_socket_handlers

    register_socket_handlers()

    cw_logger = CloudWatchLogger(
        enabled=app.config.get("CLOUDWATCH_ENABLED", False),
        region=app.config.get("AWS_REGION", "ap-south-1"),
        log_group=app.config.get("CLOUDWATCH_LOG_GROUP", "/bloodbridge/app"),
    )
    active_repo = repo if repo is not None else build_repository(app.config)
    sms_service = SMSService(
        provider="demo" if app.config.get("DEMO_MODE") else app.config.get("SMS_PROVIDER", "sns"),
        region=app.config.get("AWS_REGION", "ap-south-1"),
        sender_id=app.config.get("SNS_SENDER_ID", "BLDBRG"),
        topic_arn=app.config.get("SNS_EMERGENCY_TOPIC_ARN", ""),
        is_production=app.config.get("IS_PRODUCTION", False),
    )
    audit_service = AuditService(active_repo, cw_logger=cw_logger)

    app.extensions["repo"] = active_repo
    app.extensions["cw"] = cw_logger
    app.extensions["sms"] = sms_service
    app.extensions["audit"] = audit_service

    # Register blueprints (Phases 2 & 4 blueprints attached dynamically when present)
    from app.routes.auth import auth_bp

    app.register_blueprint(auth_bp)

    for module_name, bp_name in (
        ("app.routes.donors", "donors_bp"),
        ("app.routes.requests", "requests_bp"),
        ("app.routes.inventory", "inventory_bp"),
        ("app.routes.chatbot", "chatbot_bp"),
    ):
        try:
            mod = __import__(module_name, fromlist=[bp_name])
            bp = getattr(mod, bp_name, None)
            if bp is not None:
                app.register_blueprint(bp)
        except ModuleNotFoundError:
            pass

    @app.route("/api/health", methods=["GET"])
    def health_check():
        return jsonify(
            {
                "status": "ok",
                "service": "bloodbridge",
                "storage": app.config.get("STORAGE_BACKEND"),
                "demo_mode": bool(app.config.get("DEMO_MODE") and not app.config.get("IS_PRODUCTION")),
            }
        )

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "geolocation=(self), microphone=(self)"
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; "
            "script-src 'self' 'unsafe-inline' https://accounts.google.com https://cdn.jsdelivr.net https://cdn.socket.io; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob:; "
            "connect-src 'self' ws: wss: https://oauth2.googleapis.com https://accounts.google.com; "
            "frame-src https://accounts.google.com;",
        )
        return response

    @app.errorhandler(CSRFError)
    def handle_csrf_error(exc):
        return jsonify({"error": f"Security token invalid or missing ({exc.description}).", "code": "csrf_error"}), 400

    @app.errorhandler(404)
    def handle_404(exc):
        return jsonify({"error": "Resource not found", "code": "not_found"}), 404

    @app.errorhandler(500)
    def handle_500(exc):
        cw_logger.emit("error", "unhandled_exception", detail=str(exc))
        return jsonify({"error": "An internal server error occurred.", "code": "server_error"}), 500

    # Local dev convenience: serve frontend/ from same origin so CORS is never needed.
    # In production, Nginx serves frontend/ directly and proxies /api and /socket.io.
    if app.config.get("SERVE_FRONTEND_LOCALLY"):
        frontend_root = Path(app.config["FRONTEND_DIR"])

        @app.route("/", defaults={"asset_path": ""})
        @app.route("/<path:asset_path>")
        def serve_frontend(asset_path: str):
            if asset_path.startswith("api/") or asset_path.startswith("socket.io"):
                return jsonify({"error": "Not found"}), 404
            target = (frontend_root / asset_path).resolve()
            if not str(target).startswith(str(frontend_root.resolve())):
                return jsonify({"error": "Forbidden"}), 403
            if not asset_path or target.is_dir():
                return send_from_directory(frontend_root, "index.html")
            if target.exists():
                return send_from_directory(frontend_root, asset_path)
            return send_from_directory(frontend_root, "index.html")

    return app

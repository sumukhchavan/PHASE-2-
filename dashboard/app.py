"""
dashboard/app.py
─────────────────
Flask + Flask-SocketIO application factory.

Run with:
    cd s:/hybrid-svm-rf-ddos/hybrid-svm-rf-ddos
    python dashboard/app.py

Then open http://localhost:5000
"""
from __future__ import annotations

import logging
import os
import sys

# Ensure project root is on path so 'simulation' package resolves
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from flask import Flask
from flask_socketio import SocketIO

from dashboard.config import (
    FLASK_HOST, FLASK_PORT, DEBUG,
    SECRET_KEY, ASYNC_MODE, CORS_ORIGINS, LOG_LEVEL,
)
import dashboard.dashboard_manager as _dm_module
from dashboard.dashboard_manager import dm, init_socketio
from dashboard.routes import bp as dashboard_bp, init_routes
import dashboard.websocket_handler as ws_handler

# ── Logging ───────────────────────────────────────────────────────────────────
logging.basicConfig(
    level    = getattr(logging, LOG_LEVEL, logging.INFO),
    format   = "[%(asctime)s] %(levelname)-8s %(name)s — %(message)s",
    datefmt  = "%H:%M:%S",
)
logger = logging.getLogger("DashboardApp")


def create_app() -> tuple:
    """
    Application factory.

    Returns
    -------
    (Flask app, SocketIO instance)
    """
    app = Flask(
        __name__,
        template_folder = os.path.join(os.path.dirname(__file__), "templates"),
        static_folder   = os.path.join(os.path.dirname(__file__), "static"),
    )
    app.config["SECRET_KEY"] = SECRET_KEY

    # ── CORS — allow mobile controller (port 5001) and phone browsers ─────────
    @app.after_request
    def add_cors_headers(response):
        response.headers["Access-Control-Allow-Origin"]  = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Accept"
        return response

    @app.route("/api/simulation/start",   methods=["OPTIONS"])
    @app.route("/api/simulation/stop",    methods=["OPTIONS"])
    @app.route("/api/simulation/pause",   methods=["OPTIONS"])
    @app.route("/api/simulation/resume",  methods=["OPTIONS"])
    @app.route("/api/simulation/reset",   methods=["OPTIONS"])
    @app.route("/api/simulation/trigger", methods=["OPTIONS"])
    def cors_preflight():
        from flask import Response
        return Response(status=200)

    # ── SocketIO ──────────────────────────────────────────────────────────────
    socketio = SocketIO(
        app,
        async_mode   = ASYNC_MODE,
        cors_allowed_origins = CORS_ORIGINS,
        logger       = False,
        engineio_logger = False,
    )

    # ── Inject SocketIO into DashboardManager ─────────────────────────────────
    init_socketio(socketio)

    # ── Register Blueprint ────────────────────────────────────────────────────
    init_routes(dm)
    app.register_blueprint(dashboard_bp)

    # ── Register WebSocket handlers ───────────────────────────────────────────
    ws_handler.register(socketio, dm)

    # ── Start background broadcaster threads ──────────────────────────────────
    dm.start_broadcasters()

    logger.info("Dashboard application created.")
    logger.info("Open http://localhost:%d in your browser.", FLASK_PORT)
    return app, socketio


# ── Entry Point ───────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app, socketio = create_app()
    logger.info("Starting Flask-SocketIO server on %s:%d ...", FLASK_HOST, FLASK_PORT)
    socketio.run(
        app,
        host  = FLASK_HOST,
        port  = FLASK_PORT,
        debug = DEBUG,
        use_reloader = False,   # reloader breaks daemon threads
        allow_unsafe_werkzeug = True,
    )

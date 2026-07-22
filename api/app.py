"""
api/app.py
──────────
Flask + Flask-SocketIO application factory for the API Integration Layer.

This is the entry point for the API server. It creates and wires
everything in the correct dependency order:

  1. Configure logging
  2. Create Flask app + SocketIO
  3. Register middleware (CORS, request logger, error handlers)
  4. Create SimulationManager (the shared engine)
  5. Register all Blueprints (inject SimulationManager into each)
  6. Create and start the APISocketBroadcaster
     (subscribes to EventBus, starts background threads)
  7. Register SocketIO connect/disconnect handlers

Run the API server
------------------
    cd s:/hybrid-svm-rf-ddos/hybrid-svm-rf-ddos
    python api/app.py

The API will be available at:
    HTTP REST : http://localhost:5001/api/*
    WebSocket : ws://localhost:5001

The existing dashboard continues to run on port 5000. Both can run
simultaneously — they share the same SimulationManager instance.

Wait — don't they conflict?
---------------------------
No. The dashboard (port 5000) and the API (port 5001) are separate
Flask processes. Each creates its own SimulationManager instance.

If you want them to share one SimulationManager (so actions on the API
are immediately reflected on the dashboard), you would need to run only
the API and point the dashboard frontend to the API endpoints.

For the current project architecture (both run independently), they each
manage their own simulation state. This is the correct separation.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import sys

# ── Ensure project root is importable ─────────────────────────────────────────
_PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from flask import Flask
from flask_socketio import SocketIO

import api.config as cfg
from api.middleware import register_middleware
from api.routes import create_simulation_manager, register_blueprints
from api.websocket import APISocketBroadcaster


# ──────────────────────────────────────────────────────────────────────────────
# Logging Setup
# ──────────────────────────────────────────────────────────────────────────────

def _configure_logging() -> None:
    """
    Set up root logger with console and rotating file handlers.

    Creates the log directory if it does not exist.
    """
    log_dir = cfg.LOG_DIR
    try:
        os.makedirs(log_dir, exist_ok=True)
    except OSError as exc:
        print(f"[WARNING] Could not create log directory {log_dir}: {exc}")

    log_level = getattr(logging, cfg.LOG_LEVEL.upper(), logging.INFO)

    handlers = [
        logging.StreamHandler(sys.stdout),
    ]

    log_file = os.path.join(log_dir, "api.log")
    try:
        rotating = logging.handlers.RotatingFileHandler(
            log_file,
            maxBytes    = 10 * 1024 * 1024,   # 10 MB per file
            backupCount = 5,
        )
        handlers.append(rotating)
    except OSError as exc:
        print(f"[WARNING] Could not create log file {log_file}: {exc}")

    logging.basicConfig(
        level    = log_level,
        format   = cfg.LOG_FORMAT,
        datefmt  = cfg.LOG_DATE_FMT,
        handlers = handlers,
    )

    # Suppress noisy third-party loggers
    logging.getLogger("engineio").setLevel(logging.WARNING)
    logging.getLogger("socketio").setLevel(logging.WARNING)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)


# ──────────────────────────────────────────────────────────────────────────────
# Application Factory
# ──────────────────────────────────────────────────────────────────────────────

def create_api_app() -> tuple:
    """
    Create and configure the API Flask application.

    Returns
    -------
    (Flask, SocketIO)
        The configured Flask app and its SocketIO instance.
        Pass both to socketio.run(app, ...) in the entry point.

    Example
    -------
    >>> app, socketio = create_api_app()
    >>> socketio.run(app, host="0.0.0.0", port=5001)
    """
    _configure_logging()
    logger = logging.getLogger("api.app")
    logger.info("=" * 60)
    logger.info("  %s  v%s", cfg.PROJECT_NAME, cfg.API_VERSION)
    logger.info("  %s", cfg.DESCRIPTION)
    logger.info("=" * 60)

    # ── Flask App ─────────────────────────────────────────────────────────────
    # Register the mobile/ templates folder alongside the default api/ templates.
    _mobile_templates = os.path.join(
        os.path.dirname(__file__), "..", "mobile", "templates"
    )
    _mobile_static = os.path.join(
        os.path.dirname(__file__), "..", "mobile", "static"
    )
    app = Flask(
        __name__,
        template_folder   = os.path.abspath(_mobile_templates),
        static_folder     = os.path.abspath(_mobile_static),
        static_url_path   = "/mobile/static",
    )
    app.config["SECRET_KEY"] = cfg.SECRET_KEY
    app.config["JSON_SORT_KEYS"] = False

    # ── SocketIO ──────────────────────────────────────────────────────────────
    socketio = SocketIO(
        app,
        async_mode          = cfg.ASYNC_MODE,
        cors_allowed_origins= cfg.CORS_ORIGINS,
        ping_timeout        = cfg.SOCKET_TIMEOUT,
        logger              = False,
        engineio_logger     = False,
    )
    logger.info("SocketIO created (async_mode=%s).", cfg.ASYNC_MODE)

    # ── Middleware ────────────────────────────────────────────────────────────
    register_middleware(app)
    logger.info("Middleware registered.")

    # ── SimulationManager ─────────────────────────────────────────────────────
    sim = create_simulation_manager()
    logger.info("SimulationManager ready.")

    # ── Blueprints ────────────────────────────────────────────────────────────
    register_blueprints(app, sim, cfg)
    logger.info("All blueprints registered.")

    # ── WebSocket Broadcaster ─────────────────────────────────────────────────
    broadcaster = APISocketBroadcaster(socketio, sim, cfg)
    broadcaster.start()
    broadcaster.register_socket_handlers()
    logger.info("APISocketBroadcaster started.")

    # ── Mobile Controller Route ───────────────────────────────────────────────
    # Serves the Remote Mobile Controller UI at /mobile.
    # The phone opens http://<LaptopIP>:5001/mobile in its browser.
    # All API calls from the mobile page go to the existing /api/* endpoints.
    from flask import render_template as _render

    @app.route("/mobile")
    def mobile_controller():
        """Serve the Remote Mobile Controller HTML page."""
        return _render("mobile.html")

    logger.info("Mobile controller registered at /mobile")

    logger.info("API application ready.")
    logger.info("  REST   : http://%s:%d/api/*", cfg.API_HOST, cfg.API_PORT)
    logger.info("  WS     : ws://%s:%d",        cfg.API_HOST, cfg.API_PORT)
    logger.info("  Mobile : http://%s:%d/mobile", cfg.API_HOST, cfg.API_PORT)

    return app, socketio


# ──────────────────────────────────────────────────────────────────────────────
# Entry Point
# ──────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    app, socketio = create_api_app()

    logger = logging.getLogger("api.app")
    logger.info(
        "Starting API server on %s:%d (debug=%s) ...",
        cfg.API_HOST, cfg.API_PORT, cfg.DEBUG,
    )

    socketio.run(
        app,
        host              = cfg.API_HOST,
        port              = cfg.API_PORT,
        debug             = cfg.DEBUG,
        use_reloader      = False,   # reloader breaks daemon threads
        allow_unsafe_werkzeug = True,
    )

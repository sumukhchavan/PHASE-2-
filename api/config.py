"""
api/config.py
─────────────
Single source of truth for all API configuration constants.

This file imports NOTHING from the project. It is the root of the
API dependency graph. All configurable values live here so that
deployments only need to change one file (or set environment variables).

Design rules:
  - No mutable globals.
  - All values are explicitly typed.
  - Environment variable overrides available for production deployment.
  - Defaults allow zero-configuration local development.
"""

from __future__ import annotations

import os

# ── Server ────────────────────────────────────────────────────────────────────
API_HOST: str = os.environ.get("API_HOST", "0.0.0.0")
API_PORT: int = int(os.environ.get("API_PORT", "5001"))
DEBUG: bool   = os.environ.get("API_DEBUG", "false").lower() == "true"

# Secret key for Flask session signing (not used for auth, but required by Flask)
SECRET_KEY: str = os.environ.get(
    "API_SECRET_KEY", "sdn-ddos-api-integration-layer-2026"
)

# ── CORS ──────────────────────────────────────────────────────────────────────
# Allow all origins in development; restrict in production via env var.
CORS_ORIGINS: str = os.environ.get("API_CORS_ORIGINS", "*")

# ── SocketIO ──────────────────────────────────────────────────────────────────
ASYNC_MODE: str           = "threading"   # no eventlet/gevent required
SOCKET_TIMEOUT: int       = 60            # WebSocket ping-timeout (seconds)
STATS_BROADCAST_SEC: float = 1.0          # broadcast stats every 1 second
FRAME_BROADCAST_SEC: float = 0.1          # animation frame push every 100ms

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL: str = os.environ.get("API_LOG_LEVEL", "INFO")
LOG_DIR: str   = os.environ.get(
    "API_LOG_DIR",
    os.path.join(os.path.dirname(__file__), "..", "logs", "api")
)
LOG_FORMAT: str = "[%(asctime)s] %(levelname)-8s %(name)s — %(message)s"
LOG_DATE_FMT: str = "%H:%M:%S"

# ── History Buffers ───────────────────────────────────────────────────────────
MAX_LOG_HISTORY: int        = 500    # API request + simulation log entries
MAX_PREDICTION_HISTORY: int = 200    # prediction records to keep in memory
MAX_ALERT_HISTORY: int      = 100    # alert records to keep in memory

# ── Ryu Controller Probe ──────────────────────────────────────────────────────
# The controller_api probes this address to determine if Ryu is reachable.
CONTROLLER_HOST: str = os.environ.get("CONTROLLER_HOST", "127.0.0.1")
CONTROLLER_PORT: int = int(os.environ.get("CONTROLLER_PORT", "6633"))
CONTROLLER_PROBE_TIMEOUT: float = 1.0   # seconds to wait for TCP connect

# ── Dashboard Reachability ────────────────────────────────────────────────────
# The health endpoint probes the dashboard to check its status.
DASHBOARD_HOST: str = os.environ.get("DASHBOARD_HOST", "127.0.0.1")
DASHBOARD_PORT: int = int(os.environ.get("DASHBOARD_PORT", "5000"))

# ── Metadata ──────────────────────────────────────────────────────────────────
API_VERSION: str   = "1.0.0"
PROJECT_NAME: str  = "Hybrid SVM-RF DDoS Detection API"
DESCRIPTION: str   = "Central communication hub for the SDN DDoS detection framework"

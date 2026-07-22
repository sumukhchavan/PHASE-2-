"""
dashboard/config.py
────────────────────
Single source of truth for the dashboard backend.
Imports nothing from the project — completely standalone.
"""
from __future__ import annotations
import os

# ── Flask ─────────────────────────────────────────────────────────────────────
FLASK_HOST: str  = "0.0.0.0"
FLASK_PORT: int  = 5000
DEBUG: bool      = False
SECRET_KEY: str  = os.environ.get("DASHBOARD_SECRET", "sdn-ddos-dashboard-2024-secret")

# ── SocketIO ──────────────────────────────────────────────────────────────────
ASYNC_MODE: str  = "threading"   # use threading (no eventlet/gevent required)
CORS_ORIGINS: str = "*"

# ── Broadcast intervals ────────────────────────────────────────────────────────
FRAME_INTERVAL_SEC:  float = 0.1    # animation frame push every 100ms
STATS_INTERVAL_SEC:  float = 0.5    # statistics push every 500ms

# ── Log panel ─────────────────────────────────────────────────────────────────
MAX_LOG_ENTRIES: int  = 200         # maximum log lines kept in server memory
MAX_ALERT_ENTRIES: int = 50         # maximum alert entries

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL: str = "INFO"

# ── UI Labels ─────────────────────────────────────────────────────────────────
PROJECT_NAME: str    = "SDN DDoS Shield"
PROJECT_SUBTITLE: str = "Hybrid SVM-RF Framework"
VERSION: str         = "1.0.0"

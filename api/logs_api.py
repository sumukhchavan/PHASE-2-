"""
api/logs_api.py
───────────────
Blueprint: /api/logs/*

Provides read access to three categories of log entries maintained
by the API's WebSocket broadcaster (api/websocket.py):

  1. All logs   — combined API request + simulation event log
  2. Error logs — entries with level ERROR or WARNING
  3. Alert logs — entries with type ALERT (attack detection events)

This module does NOT write to the filesystem. It reads from the in-memory
deques maintained by api/websocket.py. The filesystem logs (written by
Python's logging module) are a separate concern.

Endpoints
---------
GET /api/logs           — all recent log entries
GET /api/logs/errors    — ERROR and WARNING entries only
GET /api/logs/alerts    — ALERT type entries (attack detections)
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Deque, Dict, List

from flask import Blueprint, request

from api.utils import iso_timestamp, success_response

logger = logging.getLogger("api.logs")

# ── Blueprint ─────────────────────────────────────────────────────────────────
logs_bp = Blueprint("logs", __name__)

# Shared in-memory buffers. Written by api/websocket.py, read here.
_all_logs:   Deque[Dict[str, Any]] = deque(maxlen=500)
_all_alerts: Deque[Dict[str, Any]] = deque(maxlen=100)


def init_logs(max_logs: int = 500, max_alerts: int = 100) -> None:
    """Configure the log and alert history stores."""
    global _all_logs, _all_alerts
    _all_logs   = deque(maxlen=max_logs)
    _all_alerts = deque(maxlen=max_alerts)
    logger.info("Logs blueprint initialised (logs=%d, alerts=%d).", max_logs, max_alerts)


def append_log(level: str, message: str, node_id: str = None, packet_id: str = None) -> None:
    """
    Append a log entry to the in-memory log buffer.

    Called by api/websocket.py when simulation events fire.

    Parameters
    ----------
    level      : "INFO", "WARNING", "ERROR", "SUCCESS", "ALERT"
    message    : human-readable description
    node_id    : topology node (optional)
    packet_id  : affected packet ID (optional)
    """
    entry: Dict[str, Any] = {
        "ts":        iso_timestamp(),
        "level":     level.upper(),
        "message":   message,
        "node_id":   node_id,
        "packet_id": packet_id,
    }
    _all_logs.append(entry)


def append_alert(
    alert_type: str,
    message: str,
    src_ip: str = None,
    confidence: float = None,
    packet_type: str = None,
) -> None:
    """
    Append an alert entry to the in-memory alert buffer.

    Called by api/websocket.py when a PACKET_BLOCKED event fires.
    """
    entry: Dict[str, Any] = {
        "ts":          iso_timestamp(),
        "type":        alert_type.upper(),
        "message":     message,
        "src_ip":      src_ip,
        "confidence":  round(float(confidence), 4) if confidence is not None else None,
        "packet_type": packet_type,
    }
    _all_alerts.append(entry)
    _all_logs.append({
        "ts":        entry["ts"],
        "level":     "ALERT",
        "message":   message,
        "node_id":   None,
        "packet_id": None,
    })


def get_logs(limit: int = 100) -> List[Dict[str, Any]]:
    """Return the most recent log entries, most recent first."""
    history = list(_all_logs)
    return history[-limit:][::-1]


def get_alerts(limit: int = 50) -> List[Dict[str, Any]]:
    """Return the most recent alert entries, most recent first."""
    history = list(_all_alerts)
    return history[-limit:][::-1]


# ── Routes ────────────────────────────────────────────────────────────────────

@logs_bp.route("/api/logs", methods=["GET"])
def all_logs():
    """
    GET /api/logs

    Returns all recent log entries (INFO, WARNING, ERROR, SUCCESS, ALERT).

    Query Parameters
    ----------------
    limit : int, optional — max entries (default 100, max 500)

    Response Body (data)
    --------------------
    {
        "count": 45,
        "logs": [
            { "ts": "...", "level": "INFO", "message": "...", "node_id": null, "packet_id": "..." },
            ...
        ]
    }
    """
    limit_str = request.args.get("limit", "100")
    try:
        limit = int(limit_str)
        if not (1 <= limit <= 500):
            raise ValueError()
    except ValueError:
        from api.exceptions import ValidationError
        raise ValidationError("'limit' must be an integer between 1 and 500.")

    entries = get_logs(limit=limit)
    return success_response(
        data={"count": len(entries), "logs": entries},
        message=f"{len(entries)} log entries retrieved.",
    )


@logs_bp.route("/api/logs/errors", methods=["GET"])
def error_logs():
    """
    GET /api/logs/errors

    Returns only ERROR and WARNING level log entries.

    Query Parameters
    ----------------
    limit : int, optional — max entries (default 50, max 200)

    Response Body (data)
    --------------------
    { "count": 3, "logs": [ ... ] }
    """
    limit_str = request.args.get("limit", "50")
    try:
        limit = int(limit_str)
        if not (1 <= limit <= 200):
            raise ValueError()
    except ValueError:
        from api.exceptions import ValidationError
        raise ValidationError("'limit' must be an integer between 1 and 200.")

    all_entries = list(_all_logs)
    error_entries = [
        e for e in all_entries
        if e.get("level", "").upper() in ("ERROR", "WARNING")
    ]
    # Most recent first, limited
    error_entries = error_entries[-limit:][::-1]

    return success_response(
        data={"count": len(error_entries), "logs": error_entries},
        message=f"{len(error_entries)} error/warning entries retrieved.",
    )


@logs_bp.route("/api/logs/alerts", methods=["GET"])
def alert_logs():
    """
    GET /api/logs/alerts

    Returns DDoS alert entries (from PACKET_BLOCKED events).

    Query Parameters
    ----------------
    limit : int, optional — max entries (default 50, max 100)

    Response Body (data)
    --------------------
    {
        "count": 7,
        "alerts": [
            {
                "ts":          "2026-07-10T18:20:00Z",
                "type":        "DDOS_BLOCKED",
                "message":     "DDoS Attack Blocked — SYN_FLOOD from 10.0.0.99",
                "src_ip":      "10.0.0.99",
                "confidence":  0.9847,
                "packet_type": "SYN_FLOOD"
            },
            ...
        ]
    }
    """
    limit_str = request.args.get("limit", "50")
    try:
        limit = int(limit_str)
        if not (1 <= limit <= 100):
            raise ValueError()
    except ValueError:
        from api.exceptions import ValidationError
        raise ValidationError("'limit' must be an integer between 1 and 100.")

    entries = get_alerts(limit=limit)
    return success_response(
        data={"count": len(entries), "alerts": entries},
        message=f"{len(entries)} alert(s) retrieved.",
    )

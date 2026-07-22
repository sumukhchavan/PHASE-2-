"""
api/prediction_api.py
─────────────────────
Blueprint: /api/prediction/*

Provides access to prediction records collected by the API's WebSocket
broadcaster (api/websocket.py).

IMPORTANT: This module does NOT call HybridDetector.predict() and does
NOT contain any ML logic. It only reads from the in-memory prediction
history store that is populated when PACKET_BLOCKED and
PACKET_AT_CONTROLLER events arrive from the simulation's EventBus.

A prediction record is created every time:
  - A packet is blocked at the controller (PACKET_BLOCKED event fires)
    → this event carries a confidence score from the simulation layer
  - The confidence score, packet type, packet ID, and timestamp are
    recorded as a prediction entry.

Endpoints
---------
GET /api/prediction/latest   — most recent prediction record
GET /api/prediction/history  — ring buffer of last N predictions
"""

from __future__ import annotations

import logging
from collections import deque
from typing import Any, Deque, Dict, List, Optional

from flask import Blueprint, request

from api.utils import iso_timestamp, success_response

logger = logging.getLogger("api.prediction")

# ── Blueprint ─────────────────────────────────────────────────────────────────
prediction_bp = Blueprint("prediction", __name__)

# Thread-safe prediction history deque (populated by APISocketBroadcaster)
# This store is shared — websocket.py writes, prediction_api.py reads.
_prediction_history: Deque[Dict[str, Any]] = deque(maxlen=200)
_max_history: int = 200


def init_prediction(max_history: int = 200) -> None:
    """
    Configure the prediction history store.

    Parameters
    ----------
    max_history : int
        Maximum number of prediction records to keep in memory.
    """
    global _prediction_history, _max_history
    _max_history = max_history
    _prediction_history = deque(maxlen=max_history)
    logger.info("Prediction blueprint initialised (max_history=%d).", max_history)


def record_prediction(
    label: str,
    confidence: float,
    packet_id: Optional[str],
    packet_type: str,
    node_id: Optional[str] = None,
    flow_id: Optional[str] = None,
) -> None:
    """
    Record a new prediction event into the history store.

    Called by api/websocket.py when a PACKET_BLOCKED or
    PACKET_AT_CONTROLLER simulation event fires.

    Parameters
    ----------
    label       : "DDoS" or "Normal"
    confidence  : float (0.0 – 1.0)
    packet_id   : str | None
    packet_type : str (e.g. "SYN_FLOOD", "NORMAL")
    node_id     : str | None — node where the prediction was made
    flow_id     : str | None — optional flow identifier
    """
    record: Dict[str, Any] = {
        "label":       label,
        "confidence":  round(float(confidence), 4),
        "is_attack":   label.upper() == "DDOS",
        "uncertain":   float(confidence) < 0.70,
        "packet_id":   packet_id,
        "packet_type": packet_type,
        "node_id":     node_id,
        "flow_id":     flow_id,
        "timestamp":   iso_timestamp(),
    }
    _prediction_history.append(record)
    logger.debug(
        "Prediction recorded: %s (conf=%.4f, packet=%s)",
        label, confidence, packet_id or "N/A"
    )


def get_prediction_history(limit: int = 50) -> List[Dict[str, Any]]:
    """
    Return recent prediction records, most recent first.

    Parameters
    ----------
    limit : int
        Maximum records to return.

    Returns
    -------
    list of dict
    """
    history = list(_prediction_history)
    return history[-limit:][::-1]


# ── Routes ────────────────────────────────────────────────────────────────────

@prediction_bp.route("/api/prediction/latest", methods=["GET"])
def prediction_latest():
    """
    GET /api/prediction/latest

    Returns the most recent prediction record.

    Response Body (data)
    --------------------
    {
        "label":       "DDoS",
        "confidence":  0.9847,
        "is_attack":   true,
        "uncertain":   false,
        "packet_id":   "pkt-abc123",
        "packet_type": "SYN_FLOOD",
        "node_id":     "controller",
        "flow_id":     null,
        "timestamp":   "2026-07-10T18:20:00Z"
    }

    Returns null in data.prediction if no predictions have been recorded.
    """
    history = list(_prediction_history)
    latest  = history[-1] if history else None

    return success_response(
        data={"prediction": latest},
        message="Latest prediction retrieved." if latest else "No predictions recorded yet.",
    )


@prediction_bp.route("/api/prediction/history", methods=["GET"])
def prediction_history():
    """
    GET /api/prediction/history

    Returns a list of recent prediction records, most recent first.

    Query Parameters
    ----------------
    limit : int, optional — max records to return (default 50, max 200)

    Response Body (data)
    --------------------
    {
        "count":       23,
        "predictions": [ { ... }, { ... }, ... ]
    }
    """
    limit_str = request.args.get("limit", "50")
    try:
        limit = int(limit_str)
        if not (1 <= limit <= 200):
            raise ValueError()
    except ValueError:
        from api.exceptions import ValidationError
        raise ValidationError("'limit' must be an integer between 1 and 200.")

    records = get_prediction_history(limit=limit)

    attack_count  = sum(1 for r in records if r.get("is_attack"))
    normal_count  = len(records) - attack_count

    return success_response(
        data={
            "count":        len(records),
            "attack_count": attack_count,
            "normal_count": normal_count,
            "predictions":  records,
        },
        message=f"{len(records)} prediction record(s) retrieved.",
    )

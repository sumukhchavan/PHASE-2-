"""
api/xai_api.py
──────────────
Blueprint: /api/prediction/explain

Provides on-demand SHAP explanations for the Hybrid SVM-RF model.
Does NOT modify the existing /api/prediction/* endpoints.
Does NOT retrain or alter any model.

Endpoints
---------
GET  /api/prediction/explain
    Explain using a representative feature vector for the latest
    recorded prediction type (or NORMAL if no history).

POST /api/prediction/explain
    Explain a custom feature vector supplied in the request body.

    Request body (optional fields):
    {
        "features":    [0.0, 1.0, ...],   // raw 41-float vector (optional)
        "packet_type": "SYN_FLOOD",        // if no features supplied
        "top_n":       10                  // how many top features to return
    }

Response (data field):
    {
        "feature_names":  ["Src Bytes", ...],
        "shap_values":    [0.42, -0.18, ...],
        "feature_values": [1500.0, ...],
        "base_value":     0.5,
        "prediction":     "DDoS",
        "confidence":     0.91,
        "top_features":   [{"name": "Src Bytes", "impact": 0.42, ...}, ...],
        "summary":        "DDoS attack detected — Src Bytes, SYN Error Rate..."
    }
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from flask import Blueprint, request

from api.utils import success_response, error_response

logger = logging.getLogger("api.xai")

# ── Blueprint ─────────────────────────────────────────────────────────────────
xai_bp = Blueprint("xai", __name__)

# Module-level explainer — lazy-loaded on first request
_explainer = None
_explainer_error: Optional[str] = None   # set if init fails


def _get_explainer():
    """Return the singleton XAIExplainer, initialising on first call."""
    global _explainer, _explainer_error
    if _explainer is not None:
        return _explainer
    if _explainer_error is not None:
        return None
    try:
        from detection.xai_explainer import XAIExplainer
        _explainer = XAIExplainer()
        logger.info("XAIExplainer initialised via xai_api.")
        return _explainer
    except Exception as exc:
        _explainer_error = str(exc)
        logger.error("XAIExplainer failed to initialise: %s", exc)
        return None


# ── Routes ────────────────────────────────────────────────────────────────────

@xai_bp.route("/api/prediction/explain", methods=["GET"])
def explain_get():
    """
    GET /api/prediction/explain

    Explain the latest prediction using its packet type.
    Reads the most recent entry from prediction history to determine
    the packet type, then generates a SHAP explanation using the
    representative feature vector for that type.
    """
    exp = _get_explainer()
    if exp is None:
        return error_response(
            f"XAI module unavailable: {_explainer_error}",
            status=503,
        )

    # Determine packet type from latest prediction record
    packet_type = _latest_packet_type()
    top_n = int(request.args.get("top_n", 10))
    top_n = max(1, min(top_n, 15))

    try:
        result = exp.explain(raw_features=None, packet_type=packet_type, top_n=top_n)
        return success_response(
            data=result,
            message=f"SHAP explanation generated for {packet_type}.",
        )
    except Exception as exc:
        logger.exception("explain_get failed: %s", exc)
        return error_response(f"Explanation failed: {exc}", status=500)


@xai_bp.route("/api/prediction/explain", methods=["POST"])
def explain_post():
    """
    POST /api/prediction/explain

    Explain a custom feature vector or a named packet type.
    """
    exp = _get_explainer()
    if exp is None:
        return error_response(
            f"XAI module unavailable: {_explainer_error}",
            status=503,
        )

    body: Dict[str, Any] = request.get_json(silent=True) or {}

    raw_features: Optional[List[float]] = body.get("features")
    packet_type:  str  = str(body.get("packet_type", "NORMAL")).upper()
    top_n:        int  = int(body.get("top_n", 10))
    top_n = max(1, min(top_n, 15))

    # Validate custom features if supplied
    if raw_features is not None:
        try:
            raw_features = [float(v) for v in raw_features]
        except (TypeError, ValueError) as exc:
            return error_response(f"Invalid features: {exc}", status=400)

    try:
        result = exp.explain(
            raw_features=raw_features,
            packet_type=packet_type,
            top_n=top_n,
        )
        return success_response(
            data=result,
            message=f"SHAP explanation generated for {packet_type}.",
        )
    except Exception as exc:
        logger.exception("explain_post failed: %s", exc)
        return error_response(f"Explanation failed: {exc}", status=500)


@xai_bp.route("/api/prediction/explain/status", methods=["GET"])
def explain_status():
    """
    GET /api/prediction/explain/status
    Check whether the XAI explainer is ready.
    """
    exp = _get_explainer()
    ready = exp is not None
    return success_response(
        data={
            "ready":   ready,
            "error":   _explainer_error,
            "backend": "SHAP TreeExplainer (RandomForest)",
        },
        message="XAI ready." if ready else "XAI unavailable.",
    )


# ── Internal helper ───────────────────────────────────────────────────────────

def _latest_packet_type() -> str:
    """
    Read the most recent entry from prediction_api's history store.
    Falls back to 'SYN_FLOOD' (to show an interesting explanation by default).
    """
    try:
        from api.prediction_api import get_prediction_history
        history = get_prediction_history(limit=1)
        if history:
            ptype = history[0].get("packet_type", "NORMAL")
            return ptype.upper() if ptype else "SYN_FLOOD"
    except Exception:
        pass
    return "SYN_FLOOD"

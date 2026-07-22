"""
dashboard/routes.py
────────────────────
HTTP REST API blueprint.

All routes return JSON except GET / which renders index.html.
Used by the mobile remote page and external integrations.
"""
from __future__ import annotations

import logging
import json
import os
from flask import Blueprint, jsonify, render_template, request, current_app

logger = logging.getLogger("Routes")
bp = Blueprint("dashboard", __name__)

# dm injected by app.py after blueprint registration
_dm = None


def init_routes(dm) -> None:
    """Inject the DashboardManager instance."""
    global _dm
    _dm = dm


# ── Pages ─────────────────────────────────────────────────────────────────────

@bp.route("/")
def index():
    topology = _dm.get_topology()
    state    = _dm.get_state()
    return render_template(
        "index.html",
        topology   = topology,
        state      = state,
    )

@bp.route("/mobile")
def mobile():
    return render_template("mobile.html")

# ── Health ────────────────────────────────────────────────────────────────────

@bp.route("/api/health")
def health():
    return jsonify({
        "status": "ok",
        "state":  _dm.get_state(),
    })

# ── Statistics ────────────────────────────────────────────────────────────────

@bp.route("/api/stats")
def stats():
    return jsonify(_dm.get_stats())

# ── Topology ──────────────────────────────────────────────────────────────────

@bp.route("/api/topology")
def topology():
    return jsonify(_dm.get_topology())

# ── Packets ───────────────────────────────────────────────────────────────────

@bp.route("/api/packets")
def packets():
    status_filter = request.args.get("status")
    type_filter   = request.args.get("type")
    limit         = int(request.args.get("limit", 200))
    try:
        return jsonify(_dm.get_packets(status_filter, type_filter, limit))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

# ── State ─────────────────────────────────────────────────────────────────────

@bp.route("/api/state")
def state():
    return jsonify({"state": _dm.get_state()})

# ── Logs & Alerts ─────────────────────────────────────────────────────────────

@bp.route("/api/logs")
def logs():
    limit = int(request.args.get("limit", 100))
    return jsonify(_dm.get_logs(limit))

@bp.route("/api/alerts")
def alerts():
    limit = int(request.args.get("limit", 50))
    return jsonify(_dm.get_alerts(limit))

@bp.route("/api/events")
def events():
    limit = int(request.args.get("limit", 50))
    et    = request.args.get("type")
    return jsonify(_dm.get_event_history(limit, et))

# ── Simulation Control ────────────────────────────────────────────────────────

@bp.route("/api/simulation/start", methods=["POST"])
def sim_start():
    data = request.get_json(silent=True) or {}
    mode = data.get("mode", "SEND_50")
    return jsonify(_dm.start(mode))

@bp.route("/api/simulation/stop", methods=["POST"])
def sim_stop():
    return jsonify(_dm.stop())

@bp.route("/api/simulation/pause", methods=["POST"])
def sim_pause():
    return jsonify(_dm.pause())

@bp.route("/api/simulation/resume", methods=["POST"])
def sim_resume():
    return jsonify(_dm.resume())

@bp.route("/api/simulation/reset", methods=["POST"])
def sim_reset():
    return jsonify(_dm.reset())

@bp.route("/api/simulation/trigger", methods=["POST"])
def sim_trigger():
    data = request.get_json(silent=True) or {}
    return jsonify(_dm.trigger_packets(
        count       = int(data.get("count", 10)),
        packet_type = str(data.get("packet_type", "NORMAL")),
        source      = str(data.get("source", "host_a")),
        destination = str(data.get("destination", "server")),
        confidence  = float(data.get("confidence", 0.97)),
    ))

# ── Performance Comparison ────────────────────────────────────────────────────

_METRICS_PATH = os.path.join(os.path.dirname(__file__), "static", "data", "performance_metrics.json")

@bp.route("/api/performance")
def performance():
    """GET /api/performance — static model comparison metrics (no retraining)."""
    try:
        # utf-8-sig strips the BOM that PowerShell adds when writing UTF-8 files
        with open(_METRICS_PATH, encoding="utf-8-sig") as f:
            data = json.load(f)
        return jsonify(data)
    except FileNotFoundError:
        logger.error("performance_metrics.json not found at %s", _METRICS_PATH)
        return jsonify({"error": "performance_metrics.json not found"}), 404
    except json.JSONDecodeError as exc:
        logger.error("performance_metrics.json is invalid JSON: %s", exc)
        return jsonify({"error": f"Invalid JSON: {exc}"}), 500

"""
dashboard/websocket_handler.py
───────────────────────────────
All Flask-SocketIO server-side event handlers.

Called by app.py via register(socketio, dm).
Every handler is a thin wrapper that validates input,
delegates to DashboardManager, and returns a result.
"""
from __future__ import annotations

import logging
from flask_socketio import emit, disconnect

logger = logging.getLogger("WebSocketHandler")


def register(socketio, dm) -> None:
    """
    Attach all SocketIO event handlers.

    Parameters
    ----------
    socketio : flask_socketio.SocketIO
    dm       : DashboardManager  singleton instance
    """

    @socketio.on("connect")
    def on_connect():
        logger.info("Client connected.")
        initial = dm.get_initial_state()
        emit("topology_init",    initial["topology"])
        emit("stats_update",     initial["stats"])
        emit("initial_logs",     initial["logs"])
        emit("initial_alerts",   initial["alerts"])
        emit("state_update",     {"state": initial["state"]})

    @socketio.on("disconnect")
    def on_disconnect():
        logger.info("Client disconnected.")

    # ── Simulation Control ────────────────────────────────────────────────────

    @socketio.on("start_sim")
    def on_start_sim(data):
        mode = data.get("mode", "SEND_50") if isinstance(data, dict) else "SEND_50"
        result = dm.start(mode)
        emit("state_update", {"state": result["state"]})
        emit("control_result", result)
        logger.info("start_sim: mode=%s success=%s", mode, result["success"])

    @socketio.on("stop_sim")
    def on_stop_sim(data=None):
        result = dm.stop()
        emit("state_update", {"state": result["state"]})
        emit("control_result", result)

    @socketio.on("pause_sim")
    def on_pause_sim(data=None):
        result = dm.pause()
        emit("state_update", {"state": result["state"]})
        emit("control_result", result)

    @socketio.on("resume_sim")
    def on_resume_sim(data=None):
        result = dm.resume()
        emit("state_update", {"state": result["state"]})
        emit("control_result", result)

    @socketio.on("reset_sim")
    def on_reset_sim(data=None):
        result = dm.reset()
        emit("state_update", {"state": result["state"]})
        emit("control_result", result)

    # ── Packet Triggering ─────────────────────────────────────────────────────

    @socketio.on("trigger_packets")
    def on_trigger_packets(data):
        if not isinstance(data, dict):
            emit("trigger_result", {"success": False, "error": "Invalid payload"})
            return
        result = dm.trigger_packets(
            count       = int(data.get("count", 10)),
            packet_type = str(data.get("packet_type", "NORMAL")),
            source      = str(data.get("source", "host_a")),
            destination = str(data.get("destination", "server")),
            confidence  = float(data.get("confidence", 0.97)),
        )
        emit("trigger_result", result)

    # ── Data Requests ─────────────────────────────────────────────────────────

    @socketio.on("request_stats")
    def on_request_stats(data=None):
        emit("stats_update", dm.get_stats())

    @socketio.on("request_frame")
    def on_request_frame(data=None):
        emit("animation_frame", dm._sim.get_current_frame())

    @socketio.on("request_topology")
    def on_request_topology(data=None):
        emit("topology_init", dm.get_topology())

    @socketio.on("request_logs")
    def on_request_logs(data):
        limit = int(data.get("limit", 100)) if isinstance(data, dict) else 100
        emit("initial_logs", dm.get_logs(limit))

    @socketio.on("request_alerts")
    def on_request_alerts(data):
        limit = int(data.get("limit", 50)) if isinstance(data, dict) else 50
        emit("initial_alerts", dm.get_alerts(limit))

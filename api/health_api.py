"""
api/health_api.py
─────────────────
Blueprint: GET /api/health

Returns a comprehensive health snapshot of every component in the system:
  - API server itself
  - Simulation engine (state via SimulationManager)
  - Dashboard (TCP probe to port 5000)
  - Ryu controller (TCP probe to port 6633)
  - API version and uptime

This endpoint is the first thing called by monitoring dashboards,
mobile apps, and CI/CD pipelines to verify that the API is alive.

The probe for dashboard and controller uses a lightweight TCP socket
connect — no HTTP request, no module import. This means the health
check never crashes even if those services are down.
"""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING

from flask import Blueprint

from api.utils import iso_timestamp, success_response, tcp_reachable

if TYPE_CHECKING:
    from simulation.simulation_manager import SimulationManager

logger = logging.getLogger("api.health")

# ── Blueprint ─────────────────────────────────────────────────────────────────
health_bp = Blueprint("health", __name__)

# Injected by routes.py via init_health(sim, cfg)
_sim: "SimulationManager | None" = None
_cfg = None
_start_time: float = time.time()


def init_health(sim: "SimulationManager", cfg) -> None:
    """
    Inject dependencies into the health blueprint.

    Parameters
    ----------
    sim : SimulationManager
        The shared simulation manager instance.
    cfg : module
        The api.config module (passed as object to avoid circular imports).
    """
    global _sim, _cfg
    _sim = sim
    _cfg = cfg
    logger.info("Health blueprint initialised.")


# ── Routes ────────────────────────────────────────────────────────────────────

@health_bp.route("/api/health", methods=["GET"])
def health_check():
    """
    GET /api/health

    Returns the operational status of all system components.

    Response Body
    -------------
    {
        "success": true,
        "message": "All systems operational",
        "timestamp": "2026-07-10T18:20:00Z",
        "data": {
            "api": {
                "status": "online",
                "version": "1.0.0",
                "uptime_sec": 123.4
            },
            "simulation": {
                "status": "online",
                "state": "RUNNING"
            },
            "dashboard": {
                "status": "online" | "offline"
            },
            "controller": {
                "status": "online" | "offline"
            }
        }
    }
    """
    uptime = round(time.time() - _start_time, 1)

    # Simulation engine
    sim_state   = "UNKNOWN"
    sim_status  = "offline"
    if _sim is not None:
        try:
            sim_state  = _sim.get_state()
            sim_status = "online"
        except Exception as exc:
            logger.warning("Health: sim probe failed: %s", exc)

    # Dashboard probe (TCP only)
    dash_host = getattr(_cfg, "DASHBOARD_HOST", "127.0.0.1")
    dash_port = getattr(_cfg, "DASHBOARD_PORT", 5000)
    dash_ok   = tcp_reachable(dash_host, dash_port)

    # Controller probe (TCP only)
    ctrl_host = getattr(_cfg, "CONTROLLER_HOST", "127.0.0.1")
    ctrl_port = getattr(_cfg, "CONTROLLER_PORT", 6633)
    ctrl_ok   = tcp_reachable(ctrl_host, ctrl_port)

    # Overall status
    all_critical_ok = sim_status == "online"
    overall = "operational" if all_critical_ok else "degraded"

    data = {
        "api": {
            "status":     "online",
            "version":    getattr(_cfg, "API_VERSION", "1.0.0"),
            "uptime_sec": uptime,
            "timestamp":  iso_timestamp(),
        },
        "simulation": {
            "status": sim_status,
            "state":  sim_state,
        },
        "dashboard": {
            "status": "online" if dash_ok else "offline",
            "host":   f"{dash_host}:{dash_port}",
        },
        "controller": {
            "status": "online" if ctrl_ok else "offline",
            "host":   f"{ctrl_host}:{ctrl_port}",
        },
        "overall": overall,
    }

    message = "All systems operational." if overall == "operational" else \
              "System degraded — some services unavailable."

    return success_response(data=data, message=message)

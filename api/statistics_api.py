"""
api/statistics_api.py
─────────────────────
Blueprint: GET /api/statistics

Returns a comprehensive, real-time statistics snapshot aggregated from:
  - SimulationManager.get_statistics()  (packet counters, rates, queue state)
  - SimulationManager.get_generator_stats()  (generator-level counters)
  - System resource usage (CPU, RAM via psutil if available)

This endpoint is designed to be polled by mobile apps and desktop clients
that do not use WebSocket connections.

The dashboard's own /api/stats endpoint continues to work independently
on port 5000. This endpoint mirrors that data through the API layer
on port 5001 and adds generator-level detail.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from flask import Blueprint, request

from api.utils import success_response

if TYPE_CHECKING:
    from simulation.simulation_manager import SimulationManager

logger = logging.getLogger("api.statistics")

# ── Blueprint ─────────────────────────────────────────────────────────────────
statistics_bp = Blueprint("statistics", __name__)

_sim: "SimulationManager | None" = None


def init_statistics(sim: "SimulationManager") -> None:
    """Inject the shared SimulationManager instance."""
    global _sim
    _sim = sim
    logger.info("Statistics blueprint initialised.")


def _require_sim() -> "SimulationManager":
    if _sim is None:
        from api.exceptions import ServiceUnavailableError
        raise ServiceUnavailableError("Simulation engine is not initialised.")
    return _sim


def _get_system_info() -> dict:
    """Return CPU and RAM usage if psutil is available."""
    try:
        import psutil
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        return {
            "cpu_percent":  round(cpu, 1),
            "ram_percent":  round(mem.percent, 1),
            "ram_used_gb":  round(mem.used / 1024 ** 3, 2),
            "ram_total_gb": round(mem.total / 1024 ** 3, 2),
            "psutil_available": True,
        }
    except ImportError:
        return {
            "cpu_percent":  0,
            "ram_percent":  0,
            "ram_used_gb":  0,
            "ram_total_gb": 0,
            "psutil_available": False,
        }


# ── Routes ────────────────────────────────────────────────────────────────────

@statistics_bp.route("/api/statistics", methods=["GET"])
def get_statistics():
    """
    GET /api/statistics

    Returns a full real-time statistics snapshot.

    Response Body (data)
    --------------------
    {
        "simulation": {
            "packets_created":    123,
            "packets_delivered":  100,
            "packets_blocked":    20,
            "packets_dropped":    3,
            "packets_in_flight":  5,
            "packets_waiting":    0,
            "packets_per_second": 12.5,
            "bytes_per_second":   8192.0,
            "bytes_per_second_fmt": "8.0 KB/s",
            "avg_delay_ms":       45.2,
            "total_bytes":        1048576,
            "total_bytes_fmt":    "1.0 MB",
            "by_status":          { "MOVING": 5, "DELIVERED": 100, ... },
            "by_type":            { "NORMAL": 100, "SYN_FLOOD": 23, ... },
            "simulation_state":   "RUNNING",
            "uptime_sec":         123.4,
            "uptime_fmt":         "2m 3s",
            "tick_count":         1234,
            "queue_size":         45,
            "queue_capacity":     500,
            "timestamp":          1720637200.123
        },
        "generator": { ... },
        "system": {
            "cpu_percent":  32.1,
            "ram_percent":  67.4,
            "ram_used_gb":  5.4,
            "ram_total_gb": 8.0
        }
    }
    """
    sim = _require_sim()

    sim_stats = sim.get_statistics()
    gen_stats = sim.get_generator_stats()
    sys_info  = _get_system_info()

    return success_response(
        data={
            "simulation": sim_stats,
            "generator":  gen_stats,
            "system":     sys_info,
        },
        message="Statistics snapshot retrieved.",
    )


@statistics_bp.route("/api/statistics/summary", methods=["GET"])
def get_statistics_summary():
    """
    GET /api/statistics/summary

    Returns a lightweight summary (fewer fields) for constrained clients
    such as embedded displays or low-bandwidth mobile connections.

    Response Body (data)
    --------------------
    {
        "state":             "RUNNING",
        "packets_sent":      123,
        "packets_delivered": 100,
        "packets_blocked":   20,
        "packets_per_second": 12.5,
        "uptime_fmt":        "2m 3s"
    }
    """
    sim   = _require_sim()
    stats = sim.get_statistics()

    return success_response(
        data={
            "state":             stats.get("simulation_state", "UNKNOWN"),
            "packets_sent":      stats.get("packets_created", 0),
            "packets_delivered": stats.get("packets_delivered", 0),
            "packets_blocked":   stats.get("packets_blocked", 0),
            "packets_per_second": stats.get("packets_per_second", 0.0),
            "uptime_fmt":        stats.get("uptime_fmt", "0s"),
        },
        message="Summary statistics retrieved.",
    )

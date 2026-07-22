"""
api/controller_api.py
─────────────────────
Blueprint: GET /api/controller/status

Returns the operational status of the Ryu SDN controller.

Detection Method
----------------
A lightweight TCP socket probe is used to check whether the Ryu
controller is accepting OpenFlow connections on port 6633 (default).
No Ryu imports are needed — the probe works from any host.

Why TCP probe, not import?
  The Ryu controller is a separate process launched with:
      ryu-manager ryu_controller/ddos_controller.py

  It cannot be imported into the API process. A TCP connect is the
  standard way to probe an external service without coupling to its
  implementation.

Returned Information
--------------------
- controller_online  : bool — whether the Ryu process is reachable
- switch_connected   : bool — whether at least one switch is connected
                              (always False in simulation-only mode)
- hosts_connected    : int  — number of known hosts (always 0 without Ryu)
- openflow_version   : str  — "OpenFlow 1.3" (static, architecture-level)
- probe_host         : str  — host that was probed
- probe_port         : int  — port that was probed
- response_time_ms   : float — TCP connect duration in milliseconds
"""

from __future__ import annotations

import logging
import time

from flask import Blueprint

from api.utils import iso_timestamp, success_response, tcp_reachable

logger = logging.getLogger("api.controller")

# ── Blueprint ─────────────────────────────────────────────────────────────────
controller_bp = Blueprint("controller", __name__)

_cfg = None


def init_controller(cfg) -> None:
    """
    Inject the config module into the controller blueprint.

    Parameters
    ----------
    cfg : module
        api.config module reference.
    """
    global _cfg
    _cfg = cfg
    logger.info("Controller blueprint initialised.")


# ── Routes ────────────────────────────────────────────────────────────────────

@controller_bp.route("/api/controller/status", methods=["GET"])
def controller_status():
    """
    GET /api/controller/status

    Probes the Ryu controller's TCP port and returns its status.

    Response Body (data)
    --------------------
    {
        "controller_online":  false,
        "switch_connected":   false,
        "hosts_connected":    0,
        "openflow_version":   "OpenFlow 1.3",
        "probe_host":         "127.0.0.1",
        "probe_port":         6633,
        "response_time_ms":   null,
        "note": "Start with: ryu-manager ryu_controller/ddos_controller.py",
        "timestamp": "2026-07-10T18:20:00Z"
    }

    Notes
    -----
    In the simulation-only environment (no real Mininet), the controller
    will show as offline unless ryu-manager is explicitly started.
    This is correct and expected behaviour.
    """
    host    = getattr(_cfg, "CONTROLLER_HOST", "127.0.0.1")
    port    = getattr(_cfg, "CONTROLLER_PORT", 6633)
    timeout = getattr(_cfg, "CONTROLLER_PROBE_TIMEOUT", 1.0)

    t_start   = time.perf_counter()
    is_online = tcp_reachable(host, port, timeout=timeout)
    elapsed   = (time.perf_counter() - t_start) * 1000   # ms

    data = {
        "controller_online": is_online,
        "switch_connected":  is_online,    # if Ryu is up, assume switch is connected
        "hosts_connected":   0,            # cannot determine without Ryu API
        "openflow_version":  "OpenFlow 1.3",
        "probe_host":        host,
        "probe_port":        port,
        "response_time_ms":  round(elapsed, 2) if is_online else None,
        "timestamp":         iso_timestamp(),
    }

    if not is_online:
        data["note"] = (
            "Controller is offline. "
            "Start with: ryu-manager ryu_controller/ddos_controller.py"
        )

    message = (
        "Ryu controller is online and reachable."
        if is_online else
        "Ryu controller is offline (not reachable on port 6633)."
    )

    return success_response(data=data, message=message)

"""
api/simulation_api.py
─────────────────────
Blueprint: /api/simulation/*

All simulation control and observation endpoints.

Endpoints
---------
POST  /api/simulation/start    — start simulation in a given mode
POST  /api/simulation/stop     — stop simulation
POST  /api/simulation/pause    — pause simulation
POST  /api/simulation/resume   — resume simulation
POST  /api/simulation/reset    — reset simulation to IDLE
GET   /api/simulation/status   — current simulation state + stats
POST  /api/simulation/send     — manually trigger normal packets
POST  /api/simulation/attack   — manually trigger attack packets
GET   /api/simulation/topology — network topology graph
GET   /api/simulation/packets  — list of packets (filterable)

Design
------
Every route is a thin wrapper:
  1. Parse + validate request body using utils validators
  2. Delegate to SimulationManager (the existing module, never modified)
  3. Format the result with success_response() / error_response()
  4. Let middleware handle all exceptions

The blueprint NEVER imports ML logic, never calls HybridDetector,
and never modifies the simulation internals.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from flask import Blueprint, request

from api.exceptions import ConflictError, ValidationError
from api.utils import (
    error_response,
    success_response,
    validate_float_field,
    validate_int_field,
    validate_str_field,
)

if TYPE_CHECKING:
    from simulation.simulation_manager import SimulationManager

logger = logging.getLogger("api.simulation")

# ── Blueprint ─────────────────────────────────────────────────────────────────
simulation_bp = Blueprint("simulation", __name__)

# Injected by routes.py via init_simulation(sim)
_sim: "SimulationManager | None" = None

# Valid simulation modes (sourced from simulation/packet_generator.py)
VALID_MODES = [
    "SEND_10", "SEND_50", "SEND_100", "SEND_1000",
    "CONTINUOUS", "ATTACK", "DEMO",
]

# Valid packet types (sourced from simulation/packet.py → PacketType)
VALID_PACKET_TYPES = [
    "NORMAL", "SYN_FLOOD", "UDP_FLOOD", "ICMP_FLOOD", "ARP",
]


def init_simulation(sim: "SimulationManager") -> None:
    """
    Inject the shared SimulationManager instance.

    Called once by api/routes.py during blueprint registration.
    """
    global _sim
    _sim = sim
    logger.info("Simulation blueprint initialised.")


def _require_sim() -> "SimulationManager":
    """Return the SimulationManager or raise if not initialised."""
    if _sim is None:
        from api.exceptions import ServiceUnavailableError
        raise ServiceUnavailableError(
            "Simulation engine is not initialised. "
            "Ensure the API was started correctly."
        )
    return _sim


# ── Routes ────────────────────────────────────────────────────────────────────

@simulation_bp.route("/api/simulation/start", methods=["POST"])
def sim_start():
    """
    POST /api/simulation/start

    Start the simulation in the specified mode.

    Request Body (JSON, optional)
    ------------------------------
    {
        "mode": "SEND_50"   // default: SEND_50
    }

    Valid modes: SEND_10, SEND_50, SEND_100, SEND_1000,
                 CONTINUOUS, ATTACK, DEMO

    Response
    --------
    { "success": true, "message": "Simulation started in SEND_50 mode.",
      "data": { "mode": "SEND_50", "state": "RUNNING" } }
    """
    sim  = _require_sim()
    data = request.get_json(silent=True) or {}
    mode = validate_str_field(data, "mode", allowed=VALID_MODES, default="SEND_50")
    mode = mode.upper()

    started = sim.start_simulation(mode)

    if not started:
        raise ConflictError(
            f"Cannot start: simulation is already in state '{sim.get_state()}'."
        )

    return success_response(
        data={"mode": mode, "state": sim.get_state()},
        message=f"Simulation started in {mode} mode.",
    )


@simulation_bp.route("/api/simulation/stop", methods=["POST"])
def sim_stop():
    """
    POST /api/simulation/stop

    Stop the simulation. The packet queue is preserved for inspection.

    Response
    --------
    { "success": true, "message": "Simulation stopped.",
      "data": { "state": "STOPPED" } }
    """
    sim     = _require_sim()
    stopped = sim.stop_simulation()

    if not stopped:
        raise ConflictError(
            f"Cannot stop: simulation is already in state '{sim.get_state()}'."
        )

    return success_response(
        data={"state": sim.get_state()},
        message="Simulation stopped.",
    )


@simulation_bp.route("/api/simulation/pause", methods=["POST"])
def sim_pause():
    """
    POST /api/simulation/pause

    Pause the simulation (freeze all packet movement and generation).
    Call /resume to continue.

    Response
    --------
    { "success": true, "message": "Simulation paused.",
      "data": { "state": "PAUSED" } }
    """
    sim    = _require_sim()
    paused = sim.pause_simulation()

    if not paused:
        raise ConflictError(
            f"Cannot pause: simulation is in state '{sim.get_state()}'."
        )

    return success_response(
        data={"state": sim.get_state()},
        message="Simulation paused.",
    )


@simulation_bp.route("/api/simulation/resume", methods=["POST"])
def sim_resume():
    """
    POST /api/simulation/resume

    Resume a paused simulation.

    Response
    --------
    { "success": true, "message": "Simulation resumed.",
      "data": { "state": "RUNNING" } }
    """
    sim     = _require_sim()
    resumed = sim.resume_simulation()

    if not resumed:
        raise ConflictError(
            f"Cannot resume: simulation is in state '{sim.get_state()}'."
        )

    return success_response(
        data={"state": sim.get_state()},
        message="Simulation resumed.",
    )


@simulation_bp.route("/api/simulation/reset", methods=["POST"])
def sim_reset():
    """
    POST /api/simulation/reset

    Stop all threads, clear the packet queue, reset all counters,
    and return to IDLE state. The topology is preserved.

    Response
    --------
    { "success": true, "message": "Simulation reset to IDLE.",
      "data": { "state": "IDLE" } }
    """
    sim = _require_sim()
    sim.reset()

    return success_response(
        data={"state": sim.get_state()},
        message="Simulation reset to IDLE.",
    )


@simulation_bp.route("/api/simulation/status", methods=["GET"])
def sim_status():
    """
    GET /api/simulation/status

    Returns the current simulation state and a full statistics snapshot.

    Response
    --------
    { "success": true, "data": { "state": "RUNNING", "statistics": { ... } } }
    """
    sim = _require_sim()

    return success_response(
        data={
            "state":      sim.get_state(),
            "statistics": sim.get_statistics(),
        },
        message="Simulation status retrieved.",
    )


@simulation_bp.route("/api/simulation/send", methods=["POST"])
def sim_send():
    """
    POST /api/simulation/send

    Manually spawn normal or custom-type packets into the queue.

    Request Body (JSON)
    -------------------
    {
        "count":       10,          // 1–100, default 10
        "source":      "host_a",    // topology node ID, default "host_a"
        "destination": "server",    // topology node ID, default "server"
        "packet_type": "NORMAL",    // default "NORMAL"
        "confidence":  0.0          // 0.0–1.0, default 0.0
    }

    Response
    --------
    { "success": true, "message": "10 packets created.",
      "data": { "created": 10, "packet_type": "NORMAL", ... } }
    """
    sim  = _require_sim()
    data = request.get_json(silent=True) or {}

    count       = validate_int_field(data, "count", 1, 100, default=10)
    source      = validate_str_field(data, "source", default="host_a")
    destination = validate_str_field(data, "destination", default="server")
    packet_type = validate_str_field(
        data, "packet_type", allowed=VALID_PACKET_TYPES, default="NORMAL"
    ).upper()
    confidence  = validate_float_field(data, "confidence", 0.0, 1.0, default=0.0)

    try:
        ids = sim.create_packets(
            count         = count,
            packet_type   = packet_type,
            source        = source,
            destination   = destination,
            confidence    = confidence,
        )
    except ValueError as exc:
        raise ValidationError(str(exc))

    return success_response(
        data={
            "created":     len(ids),
            "packet_type": packet_type,
            "source":      source,
            "destination": destination,
            "confidence":  confidence,
            "packet_ids":  ids[:10],   # first 10 IDs for reference
        },
        message=f"{len(ids)} packet(s) created.",
        status=201,
    )


@simulation_bp.route("/api/simulation/attack", methods=["POST"])
def sim_attack():
    """
    POST /api/simulation/attack

    Trigger a DDoS attack packet burst.

    Request Body (JSON)
    -------------------
    {
        "count":       50,           // 1–100, default 50
        "attack_type": "SYN_FLOOD",  // default "SYN_FLOOD"
        "source":      "attacker",   // default "attacker"
        "destination": "server",     // default "server"
        "confidence":  0.97          // ML confidence to tag, default 0.97
    }

    Valid attack_type values: SYN_FLOOD, UDP_FLOOD, ICMP_FLOOD, ARP

    Response
    --------
    { "success": true, "message": "50 SYN_FLOOD attack packets triggered.",
      "data": { "created": 50, "attack_type": "SYN_FLOOD" } }
    """
    sim  = _require_sim()
    data = request.get_json(silent=True) or {}

    ATTACK_TYPES = ["SYN_FLOOD", "UDP_FLOOD", "ICMP_FLOOD", "ARP"]

    count       = validate_int_field(data, "count", 1, 100, default=50)
    attack_type = validate_str_field(
        data, "attack_type", allowed=ATTACK_TYPES, default="SYN_FLOOD"
    ).upper()
    source      = validate_str_field(data, "source", default="attacker")
    destination = validate_str_field(data, "destination", default="server")
    confidence  = validate_float_field(data, "confidence", 0.0, 1.0, default=0.97)

    try:
        ids = sim.create_packets(
            count         = count,
            packet_type   = attack_type,
            source        = source,
            destination   = destination,
            confidence    = confidence,
        )
    except ValueError as exc:
        raise ValidationError(str(exc))

    return success_response(
        data={
            "created":     len(ids),
            "attack_type": attack_type,
            "source":      source,
            "destination": destination,
            "confidence":  confidence,
        },
        message=f"{len(ids)} {attack_type} attack packet(s) triggered.",
        status=201,
    )


@simulation_bp.route("/api/simulation/topology", methods=["GET"])
def sim_topology():
    """
    GET /api/simulation/topology

    Returns the serialised network topology graph (nodes + links).
    Used by mobile apps and desktop clients to render the network.

    Response
    --------
    { "success": true, "data": { "nodes": [...], "links": [...] } }
    """
    sim = _require_sim()
    return success_response(
        data=sim.get_topology(),
        message="Topology retrieved.",
    )


@simulation_bp.route("/api/simulation/packets", methods=["GET"])
def sim_packets():
    """
    GET /api/simulation/packets

    Returns a list of packets from the simulation queue.

    Query Parameters
    ----------------
    status : str, optional — filter by status (MOVING, DELIVERED, BLOCKED, ...)
    type   : str, optional — filter by packet type (NORMAL, SYN_FLOOD, ...)
    limit  : int, optional — max packets to return (default 200, max 1000)

    Response
    --------
    { "success": true, "data": { "count": 42, "packets": [...] } }
    """
    sim = _require_sim()

    status_filter = request.args.get("status")
    type_filter   = request.args.get("type")
    limit_str     = request.args.get("limit", "200")

    try:
        limit = int(limit_str)
        if not (1 <= limit <= 1000):
            raise ValueError()
    except ValueError:
        raise ValidationError("'limit' must be an integer between 1 and 1000.")

    try:
        packets = sim.get_packet_list(
            status_filter=status_filter,
            type_filter=type_filter,
            limit=limit,
        )
    except ValueError as exc:
        raise ValidationError(str(exc))

    return success_response(
        data={"count": len(packets), "packets": packets},
        message=f"{len(packets)} packet(s) returned.",
    )

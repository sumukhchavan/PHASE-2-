"""
simulation/__init__.py
───────────────────────
Public API surface for the simulation package.

External code imports ONLY from this file:

    from simulation import SimulationManager
    from simulation import SimulationMode, PacketType, EventType
    from simulation import DEFAULT_CONFIG

This file:
  - Defines __version__ and __all__
  - Re-exports the public-facing classes and enums
  - Keeps implementation details hidden (no AnimationEngine, PacketQueue, etc.)

The rule: if it is not listed in __all__, it is private to the package.
"""

from __future__ import annotations

# ── Public classes ────────────────────────────────────────────────────────────
from simulation.simulation_manager import SimulationManager, SimulationState

# ── Domain model ──────────────────────────────────────────────────────────────
from simulation.packet import Packet, PacketStatus, PacketType, PacketProtocol

# ── Topology ──────────────────────────────────────────────────────────────────
from simulation.network_topology import NetworkTopology, Node, Link, NodeType

# ── Events ────────────────────────────────────────────────────────────────────
from simulation.simulation_events import EventBus, EventType, SimulationEvent

# ── Configuration ─────────────────────────────────────────────────────────────
from simulation.config import SimulationConfig, DEFAULT_CONFIG

# ── Mode ──────────────────────────────────────────────────────────────────────
from simulation.packet_generator import SimulationMode

__version__: str = "1.0.0"
__author__:  str = "Hybrid SVM-RF DDoS Detection Project"

__all__ = [
    # Manager (primary entry point)
    "SimulationManager",
    "SimulationState",

    # Packet domain
    "Packet",
    "PacketStatus",
    "PacketType",
    "PacketProtocol",

    # Topology
    "NetworkTopology",
    "Node",
    "Link",
    "NodeType",

    # Events
    "EventBus",
    "EventType",
    "SimulationEvent",

    # Configuration
    "SimulationConfig",
    "DEFAULT_CONFIG",

    # Mode
    "SimulationMode",
]

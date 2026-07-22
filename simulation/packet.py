"""
packet.py
─────────
Core domain model for the simulation module.

Every animated dot rendered on the topology canvas is a single Packet instance
living in memory. This file defines:

  - PacketStatus  — the 10 lifecycle states a packet can be in
  - PacketType    — the category of traffic (normal vs various attack types)
  - PacketProtocol— the network protocol carried
  - Packet        — the dataclass that holds all per-packet state

Design principles:
  - Packet is a VALUE OBJECT — it carries state but minimal behaviour.
  - All fields are typed.
  - to_dict() provides a JSON-serialisable snapshot for the API layer.
  - Transitions are NOT performed here — PacketLifecycle (in animation_engine.py)
    owns the state machine logic.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Dict, List, Optional, Any

from simulation.config import PACKET_COLORS, ATTACK_COLORS, ATTACK_PROTOCOLS, ATTACK_PORTS
from simulation.utils import generate_packet_id, unix_now


# ──────────────────────────────────────────────────────────────────────────────
# PacketStatus — Lifecycle State Machine
#
# Valid transitions (enforced by AnimationEngine._arrive_at_node):
#
#   CREATED ──► QUEUED ──► MOVING ──► AT_SWITCH ──► AT_CONTROLLER
#                                              │
#                                              ├──► FORWARDED ──► MOVING ──► DELIVERED
#                                              ├──► BLOCKED
#                                              └──► DROPPED
#
#   Any terminal state (DELIVERED, BLOCKED, DROPPED) → COMPLETED (after TTL)
# ──────────────────────────────────────────────────────────────────────────────

class PacketStatus(Enum):
    """Lifecycle state of a single Packet."""

    CREATED        = auto()   # Packet object constructed, not yet queued
    QUEUED         = auto()   # Placed in PacketQueue, awaiting animation tick
    MOVING         = auto()   # In transit between two topology nodes
    AT_SWITCH      = auto()   # Momentarily paused at an OpenFlow switch node
    AT_CONTROLLER  = auto()   # Momentarily paused at the Ryu controller node
    FORWARDED      = auto()   # Switch forwarded the packet; resuming transit
    DELIVERED      = auto()   # Reached destination host — success terminal state
    BLOCKED        = auto()   # Stopped at a switch (attack traffic) — failure terminal
    DROPPED        = auto()   # Discarded (congestion / TTL expired) — failure terminal
    COMPLETED      = auto()   # TTL elapsed; packet will be evicted from queue

    # ── Convenience helpers ────────────────────────────────────────────────

    def is_terminal(self) -> bool:
        """Return True if this status represents a final, non-moving state."""
        return self in _TERMINAL_STATUSES

    def is_active(self) -> bool:
        """Return True if the packet is still animating."""
        return not self.is_terminal()

    def display_name(self) -> str:
        """Return a human-readable label suitable for the UI."""
        return self.name.replace("_", " ").title()


_TERMINAL_STATUSES = frozenset({
    PacketStatus.DELIVERED,
    PacketStatus.BLOCKED,
    PacketStatus.DROPPED,
    PacketStatus.COMPLETED,
})


# ──────────────────────────────────────────────────────────────────────────────
# PacketType — Traffic Classification
# ──────────────────────────────────────────────────────────────────────────────

class PacketType(Enum):
    """Category of network traffic this packet represents."""

    NORMAL     = "NORMAL"       # Legitimate user traffic
    SYN_FLOOD  = "SYN_FLOOD"   # TCP SYN flood (most common DDoS)
    UDP_FLOOD  = "UDP_FLOOD"   # UDP amplification flood
    ICMP_FLOOD = "ICMP_FLOOD"  # ICMP/ping flood
    ARP        = "ARP"          # ARP spoofing / broadcast storm

    # ── Convenience helpers ────────────────────────────────────────────────

    def is_attack(self) -> bool:
        """Return True if this packet type represents malicious traffic."""
        return self != PacketType.NORMAL

    def display_name(self) -> str:
        """Return a short label suitable for the UI."""
        return self.value.replace("_", " ").title()

    @classmethod
    def from_string(cls, value: str) -> "PacketType":
        """
        Parse a PacketType from a case-insensitive string.

        Raises
        ------
        ValueError
            If the string does not match any PacketType.
        """
        normalised = value.upper().strip()
        try:
            return cls(normalised)
        except ValueError:
            valid = [t.value for t in cls]
            raise ValueError(
                f"Unknown PacketType '{value}'. Valid values: {valid}"
            )


# ──────────────────────────────────────────────────────────────────────────────
# PacketProtocol — Network Protocol
# ──────────────────────────────────────────────────────────────────────────────

class PacketProtocol(Enum):
    """Network protocol carried by this packet."""

    TCP  = "TCP"
    UDP  = "UDP"
    ICMP = "ICMP"
    ARP  = "ARP"

    @classmethod
    def from_string(cls, value: str) -> "PacketProtocol":
        """Parse a PacketProtocol from a case-insensitive string."""
        try:
            return cls(value.upper().strip())
        except ValueError:
            valid = [p.value for p in cls]
            raise ValueError(
                f"Unknown PacketProtocol '{value}'. Valid values: {valid}"
            )

    @classmethod
    def for_packet_type(cls, packet_type: PacketType) -> "PacketProtocol":
        """Return the default protocol for a given PacketType."""
        mapping: Dict[PacketType, str] = {
            PacketType.NORMAL:     "TCP",
            PacketType.SYN_FLOOD:  "TCP",
            PacketType.UDP_FLOOD:  "UDP",
            PacketType.ICMP_FLOOD: "ICMP",
            PacketType.ARP:        "ARP",
        }
        return cls(mapping[packet_type])


# ──────────────────────────────────────────────────────────────────────────────
# Packet — Core Domain Object
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Packet:
    """
    A single network packet object in the simulation.

    Every animated dot on the topology canvas corresponds to exactly one
    Packet instance in the PacketQueue.

    Fields are grouped by concern:
      1. Identity
      2. Network metadata
      3. Visual properties
      4. Path / position
      5. Lifecycle

    This is a data class — it carries state but minimal logic.
    The AnimationEngine is responsible for advancing position and status.
    """

    # ── 1. Identity ───────────────────────────────────────────────────────────
    packet_id: str = field(default_factory=generate_packet_id)
    """Globally unique identifier (12-char hex)."""

    # ── 2. Network Metadata ───────────────────────────────────────────────────
    source: str = "host_a"
    """Source node ID (matches NetworkTopology node IDs)."""

    destination: str = "server"
    """Destination node ID."""

    packet_type: PacketType = PacketType.NORMAL
    """Traffic classification (NORMAL, SYN_FLOOD, UDP_FLOOD, etc.)."""

    protocol: PacketProtocol = PacketProtocol.TCP
    """Layer-4 protocol."""

    port: int = 80
    """Destination port number."""

    size_bytes: int = 1500
    """Payload size in bytes."""

    confidence: float = 0.0
    """
    ML detection confidence score (0.0–1.0).
    Set to the HybridDetector confidence when the packet is spawned
    from a real detection event. 0.0 for normal packets.
    """

    # ── 3. Visual Properties ─────────────────────────────────────────────────
    color: str = "#1976D2"
    """
    Hex color string for rendering this packet on the canvas.
    Set by PacketFactory based on packet_type and confidence.
    Updated by AnimationEngine when status changes.
    """

    speed: float = 1.0
    """
    Animation speed multiplier.
    1.0 = normal speed (crosses one edge in edge_transit_ms).
    9.0 = attack speed (used for SYN_FLOOD packets).
    """

    # ── 4. Path / Position ────────────────────────────────────────────────────
    path: List[str] = field(default_factory=list)
    """
    Ordered list of node IDs this packet will traverse.
    Example: ["host_a", "switch_1", "controller", "switch_2", "switch_3", "server"]
    Set by PacketFactory via NetworkTopology.resolve_path().
    """

    current_edge_index: int = 0
    """
    Index into path[] indicating which edge is currently being traversed.
    Edge i connects path[i] to path[i+1].
    When current_edge_index == len(path) - 1, the packet has arrived.
    """

    progress: float = 0.0
    """
    Interpolation progress along the current edge.
    0.0 = at path[current_edge_index] (source of this edge).
    1.0 = arrived at path[current_edge_index + 1] (destination of this edge).
    Incremented by AnimationEngine on each tick.
    """

    x: float = 0.0
    """
    Current canvas X position (normalised 0.0–1.0).
    Computed by AnimationEngine via linear interpolation.
    """

    y: float = 0.0
    """
    Current canvas Y position (normalised 0.0–1.0).
    Computed by AnimationEngine via linear interpolation.
    """

    # ── 5. Lifecycle ──────────────────────────────────────────────────────────
    status: PacketStatus = PacketStatus.CREATED
    """Current lifecycle state. Managed exclusively by AnimationEngine."""

    created_at: float = field(default_factory=unix_now)
    """Unix timestamp of when this Packet object was constructed."""

    completed_at: Optional[float] = None
    """
    Unix timestamp of when this packet reached a terminal state.
    None until the packet is DELIVERED, BLOCKED, DROPPED, or COMPLETED.
    """

    # ── Derived Helpers ───────────────────────────────────────────────────────

    def is_active(self) -> bool:
        """Return True if the packet is still animating (not yet in a terminal state)."""
        return self.status.is_active()

    def is_terminal(self) -> bool:
        """Return True if the packet has reached a final state."""
        return self.status.is_terminal()

    def get_current_node(self) -> Optional[str]:
        """
        Return the node ID at the start of the current edge.

        Returns None if the path is empty or the index is out of range.
        """
        if not self.path or self.current_edge_index >= len(self.path):
            return None
        return self.path[self.current_edge_index]

    def get_next_node(self) -> Optional[str]:
        """
        Return the node ID at the end of the current edge (the node being approached).

        Returns None if no next node exists (packet has arrived).
        """
        next_index = self.current_edge_index + 1
        if not self.path or next_index >= len(self.path):
            return None
        return self.path[next_index]

    def get_lifetime_ms(self) -> float:
        """
        Return how long this packet has existed, in milliseconds.

        If the packet has completed, returns the time from creation to completion.
        Otherwise returns the time from creation to now.
        """
        end_ts = self.completed_at if self.completed_at else unix_now()
        return (end_ts - self.created_at) * 1000.0

    def get_color_for_status(self) -> str:
        """
        Compute the canonical hex color for this packet's current state.

        Attack packets use their type color (red/orange) regardless of status.
        Normal packets use their status color (blue → cyan → purple → green).
        """
        from simulation.config import PACKET_COLORS, ATTACK_COLORS
        if self.packet_type.is_attack():
            return ATTACK_COLORS.get(self.packet_type.value, "#FF1744")
        return PACKET_COLORS.get(self.status.name, "#1976D2")

    def mark_completed(self) -> None:
        """
        Transition this packet to COMPLETED and record the completion timestamp.

        Called by AnimationEngine when the TTL for a terminal packet expires.
        """
        self.status = PacketStatus.COMPLETED
        if self.completed_at is None:
            self.completed_at = unix_now()

    def to_dict(self) -> Dict[str, Any]:
        """
        Serialise this Packet to a JSON-safe dictionary.

        Used by:
          - SimulationManager.get_packet_list() for the REST API response
          - AnimationEngine frame builder for WebSocket frame payload
          - Logging and debugging

        Returns
        -------
        dict
            Flat dictionary with all packet fields, safe to pass to json.dumps().
        """
        return {
            "packet_id":          self.packet_id,
            "source":             self.source,
            "destination":        self.destination,
            "packet_type":        self.packet_type.value,
            "protocol":           self.protocol.value,
            "port":               self.port,
            "size_bytes":         self.size_bytes,
            "confidence":         round(self.confidence, 4),
            "color":              self.color,
            "speed":              round(self.speed, 2),
            "path":               list(self.path),
            "current_edge_index": self.current_edge_index,
            "progress":           round(self.progress, 4),
            "x":                  round(self.x, 4),
            "y":                  round(self.y, 4),
            "status":             self.status.name,
            "is_active":          self.is_active(),
            "is_terminal":        self.is_terminal(),
            "is_attack":          self.packet_type.is_attack(),
            "created_at":         self.created_at,
            "completed_at":       self.completed_at,
            "lifetime_ms":        round(self.get_lifetime_ms(), 1),
            "current_node":       self.get_current_node(),
            "next_node":          self.get_next_node(),
        }

    def __repr__(self) -> str:
        return (
            f"Packet(id={self.packet_id}, "
            f"type={self.packet_type.value}, "
            f"status={self.status.name}, "
            f"{self.source}→{self.destination}, "
            f"progress={self.progress:.2f})"
        )

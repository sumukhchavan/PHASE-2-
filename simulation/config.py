"""
config.py
─────────
Single source of truth for every tunable constant in the simulation module.

This file imports NOTHING — it is the root of the dependency graph.
All other files import from here; nothing imports this file's callers.

Design rules:
  - No mutable globals.
  - All values are typed.
  - Defaults reflect the Mininet topology in mininet_topology/topology.py.
  - Color constants match the dashboard architecture specification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Tuple


# ──────────────────────────────────────────────────────────────────────────────
# Packet Color Map
# Maps packet status strings to hex colors for visualization.
#   Blue   = Normal / Moving
#   Green  = Delivered
#   Red    = Attack
#   Orange = Blocked
#   Gray   = Dropped
#   Cyan   = At Switch
#   Purple = At Controller
# ──────────────────────────────────────────────────────────────────────────────

PACKET_COLORS: Dict[str, str] = {
    "CREATED":       "#1976D2",   # blue
    "QUEUED":        "#1565C0",   # darker blue
    "MOVING":        "#1976D2",   # blue
    "AT_SWITCH":     "#00BCD4",   # cyan
    "AT_CONTROLLER": "#7C4DFF",   # purple
    "FORWARDED":     "#43A047",   # mid-green
    "DELIVERED":     "#00E676",   # bright green
    "BLOCKED":       "#FF9100",   # orange
    "DROPPED":       "#78909C",   # grey
    "COMPLETED":     "#00E676",   # bright green (same as delivered)
}

# Attack-type color overrides (applied when packet_type is an attack)
ATTACK_COLORS: Dict[str, str] = {
    "SYN_FLOOD":  "#FF1744",   # alert red
    "UDP_FLOOD":  "#FF6D00",   # orange-red
    "ICMP_FLOOD": "#FF9100",   # amber
    "ARP":        "#FFEA00",   # yellow
}

# ──────────────────────────────────────────────────────────────────────────────
# Speed Map — base speed multiplier per simulation mode
# ──────────────────────────────────────────────────────────────────────────────

MODE_SPEEDS: Dict[str, float] = {
    "SEND_10":    1.0,
    "SEND_50":    1.0,
    "SEND_100":   1.5,
    "SEND_1000":  2.0,
    "CONTINUOUS": 1.0,
    "ATTACK":     8.0,
    "DEMO":       1.0,
}

# Additional multiplier applied on top of mode speed for attack packets
ATTACK_SPEED_MULTIPLIER: float = 9.0

# ──────────────────────────────────────────────────────────────────────────────
# Default Topology Coordinates
# Normalized canvas positions (0.0–1.0) matching mininet_topology/topology.py.
#   x=0.0 is left edge, x=1.0 is right edge.
#   y=0.0 is top,       y=1.0 is bottom.
# ──────────────────────────────────────────────────────────────────────────────

DEFAULT_NODE_COORDS: Dict[str, Dict[str, float]] = {
    "host_a":     {"x": 0.05, "y": 0.25},   # h1 — legitimate user
    "host_b":     {"x": 0.05, "y": 0.55},   # h2 — legitimate user
    "attacker":   {"x": 0.05, "y": 0.80},   # attacker host (10.0.0.99)
    "switch_1":   {"x": 0.30, "y": 0.50},   # s1
    "switch_2":   {"x": 0.55, "y": 0.50},   # s2
    "switch_3":   {"x": 0.75, "y": 0.50},   # s3
    "controller": {"x": 0.55, "y": 0.15},   # Ryu controller (logical node)
    "server":     {"x": 0.95, "y": 0.50},   # target server (10.0.0.10)
}

DEFAULT_NODE_IPS: Dict[str, str] = {
    "host_a":     "10.0.0.1",
    "host_b":     "10.0.0.2",
    "attacker":   "10.0.0.99",
    "server":     "10.0.0.10",
    "switch_1":   "",
    "switch_2":   "",
    "switch_3":   "",
    "controller": "127.0.0.1",
}

DEFAULT_NODE_COLORS: Dict[str, str] = {
    "host_a":     "#00E676",   # green
    "host_b":     "#00E676",   # green
    "attacker":   "#FF1744",   # red
    "switch_1":   "#1976D2",   # blue
    "switch_2":   "#1976D2",   # blue
    "switch_3":   "#1976D2",   # blue
    "controller": "#7C4DFF",   # purple
    "server":     "#00BCD4",   # cyan
}

DEFAULT_NODE_LABELS: Dict[str, str] = {
    "host_a":     "Host A",
    "host_b":     "Host B",
    "attacker":   "Attacker",
    "switch_1":   "Switch 1",
    "switch_2":   "Switch 2",
    "switch_3":   "Switch 3",
    "controller": "Controller",
    "server":     "Server",
}

DEFAULT_NODE_TYPES: Dict[str, str] = {
    "host_a":     "HOST",
    "host_b":     "HOST",
    "attacker":   "ATTACKER",
    "switch_1":   "SWITCH",
    "switch_2":   "SWITCH",
    "switch_3":   "SWITCH",
    "controller": "CONTROLLER",
    "server":     "SERVER",
}

DEFAULT_NODE_ICONS: Dict[str, str] = {
    "host_a":     "laptop",
    "host_b":     "laptop",
    "attacker":   "skull",
    "switch_1":   "router",
    "switch_2":   "router",
    "switch_3":   "router",
    "controller": "hub",
    "server":     "dns",
}

# Each tuple: (node_a, node_b, bandwidth_mbps, delay_ms)
DEFAULT_LINKS: List[Tuple[str, str, int, int]] = [
    ("host_a",    "switch_1",   100,  1),
    ("host_b",    "switch_1",   100,  1),
    ("attacker",  "switch_1",   100,  1),
    ("switch_1",  "switch_2",  1000,  1),
    ("switch_1",  "controller", 100,  1),   # logical control-plane link
    ("switch_2",  "switch_3",  1000,  1),
    ("switch_3",  "server",     100,  1),
]

# Pre-computed paths per (source, destination) — avoids BFS on every packet
DEFAULT_PATHS: Dict[str, Dict[str, List[str]]] = {
    "host_a": {
        "server": ["host_a", "switch_1", "controller", "switch_2", "switch_3", "server"],
    },
    "host_b": {
        "server": ["host_b", "switch_1", "controller", "switch_2", "switch_3", "server"],
    },
    "attacker": {
        "server": ["attacker", "switch_1", "controller", "switch_2", "switch_3", "server"],
    },
}

# ──────────────────────────────────────────────────────────────────────────────
# Protocol / Port Defaults
# ──────────────────────────────────────────────────────────────────────────────

DEFAULT_PORTS: Dict[str, int] = {
    "TCP":  80,
    "UDP":  53,
    "ICMP": 0,
    "ARP":  0,
}

ATTACK_PROTOCOLS: Dict[str, str] = {
    "SYN_FLOOD":  "TCP",
    "UDP_FLOOD":  "UDP",
    "ICMP_FLOOD": "ICMP",
    "ARP":        "ARP",
    "NORMAL":     "TCP",
}

ATTACK_PORTS: Dict[str, int] = {
    "SYN_FLOOD":  80,
    "UDP_FLOOD":  53,
    "ICMP_FLOOD": 0,
    "ARP":        0,
    "NORMAL":     80,
}


# ──────────────────────────────────────────────────────────────────────────────
# SimulationConfig Dataclass
# All fields have defaults — instantiation requires zero arguments.
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class SimulationConfig:
    """
    Master configuration object for the simulation module.

    Pass a customised instance to SimulationManager() to override defaults.
    All fields are typed and have sensible production-ready defaults.

    Example
    -------
    >>> cfg = SimulationConfig(tick_interval_ms=100, attack_spawn_count=20)
    >>> manager = SimulationManager(config=cfg)
    """

    # ── Animation ─────────────────────────────────────────────────────────────
    tick_interval_ms: int = 50
    """Milliseconds between animation ticks. 50ms = 20 FPS."""

    edge_transit_ms: int = 1000
    """Time (ms) for a normal-speed packet to fully cross one graph edge."""

    # ── Queue ─────────────────────────────────────────────────────────────────
    max_queue_size: int = 1000
    """Maximum Packet objects in the PacketQueue at any time."""

    completed_ttl_seconds: float = 3.0
    """Seconds to retain DELIVERED / BLOCKED / DROPPED packets before eviction."""

    # ── Packet Defaults ───────────────────────────────────────────────────────
    default_packet_size_bytes: int = 1500
    """Default Ethernet MTU packet size in bytes."""

    attack_packet_size_bytes: int = 64
    """Typical SYN/UDP flood packet size (small, very high rate)."""

    confidence_threshold: float = 0.70
    """Confidence below this is flagged as uncertain (matches HybridDetector)."""

    # ── Generation ────────────────────────────────────────────────────────────
    continuous_spawn_count: int = 5
    """Packets spawned per cycle in CONTINUOUS mode."""

    continuous_spawn_interval_sec: float = 1.0
    """Sleep duration between spawn cycles in CONTINUOUS mode."""

    attack_spawn_count: int = 50
    """Packets spawned per cycle in ATTACK mode."""

    attack_spawn_interval_sec: float = 0.2
    """Sleep duration between spawn cycles in ATTACK mode."""

    # ── Statistics ────────────────────────────────────────────────────────────
    stats_window_sec: float = 10.0
    """Rolling window (seconds) for packets-per-second rate calculation."""

    # ── Logging ───────────────────────────────────────────────────────────────
    log_level: str = "INFO"
    """Python logging level: DEBUG, INFO, WARNING, ERROR."""

    log_packet_events: bool = False
    """Log every packet lifecycle transition at DEBUG level."""

    # ── Topology ──────────────────────────────────────────────────────────────
    default_source_nodes: List[str] = field(
        default_factory=lambda: ["host_a", "host_b"]
    )
    """Node IDs used as source for normal-traffic packets."""

    attack_source_node: str = "attacker"
    """Node ID used as source for all attack-mode packets."""

    default_destination_node: str = "server"
    """Default destination node ID for all packet types."""

    # ── Color / Visual ────────────────────────────────────────────────────────
    packet_colors: Dict[str, str] = field(
        default_factory=lambda: dict(PACKET_COLORS)
    )
    """Status-name → hex color mapping. Override to customise packet colours."""

    attack_colors: Dict[str, str] = field(
        default_factory=lambda: dict(ATTACK_COLORS)
    )
    """Attack-type → hex color override (takes priority over packet_colors)."""


# ──────────────────────────────────────────────────────────────────────────────
# Pre-built singleton default instance
# Import directly when no customisation is needed.
# ──────────────────────────────────────────────────────────────────────────────

DEFAULT_CONFIG: SimulationConfig = SimulationConfig()

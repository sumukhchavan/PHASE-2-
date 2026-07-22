"""
network_topology.py
───────────────────
In-memory graph representation of the SDN network topology.

This module mirrors the physical network defined in
mininet_topology/topology.py, but expressed as a pure Python data model
with canvas coordinates for visualisation.

It does NOT:
  - Import Mininet
  - Import Ryu
  - Send or receive any network traffic

It DOES:
  - Hold a graph of Node and Link objects
  - Resolve shortest paths between nodes via BFS
  - Provide (x, y) canvas coordinates for every node
  - Track per-link congestion state

Classes:
  NodeType        — Enum of node categories
  Node            — A single network element (host, switch, controller, server)
  Link            — A bidirectional connection between two nodes
  NetworkTopology — The graph that owns all nodes and links
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Set, Tuple

from simulation.config import (
    DEFAULT_NODE_COORDS,
    DEFAULT_NODE_IPS,
    DEFAULT_NODE_COLORS,
    DEFAULT_NODE_LABELS,
    DEFAULT_NODE_TYPES,
    DEFAULT_NODE_ICONS,
    DEFAULT_LINKS,
    DEFAULT_PATHS,
    PACKET_COLORS,
)
from simulation.utils import generate_link_id

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# NodeType Enum
# ──────────────────────────────────────────────────────────────────────────────

class NodeType(Enum):
    """Category of a topology node."""
    HOST       = "HOST"
    SWITCH     = "SWITCH"
    CONTROLLER = "CONTROLLER"
    SERVER     = "SERVER"
    ATTACKER   = "ATTACKER"

    def is_infrastructure(self) -> bool:
        """Return True if this node is network infrastructure (not an end host)."""
        return self in {NodeType.SWITCH, NodeType.CONTROLLER}

    def is_endpoint(self) -> bool:
        """Return True if this node is a traffic endpoint (source or destination)."""
        return self in {NodeType.HOST, NodeType.SERVER, NodeType.ATTACKER}

    @classmethod
    def from_string(cls, value: str) -> "NodeType":
        """Parse a NodeType from a case-insensitive string."""
        try:
            return cls(value.upper().strip())
        except ValueError:
            valid = [t.value for t in cls]
            raise ValueError(
                f"Unknown NodeType '{value}'. Valid values: {valid}"
            )


# ──────────────────────────────────────────────────────────────────────────────
# Node Dataclass
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Node:
    """
    A single element in the network topology graph.

    Represents a host, switch, controller, or server.
    Canvas coordinates (x, y) are normalised to 0.0–1.0.
    """

    node_id:    str       # Unique identifier (e.g. "switch_1", "host_a")
    node_type:  NodeType  # HOST | SWITCH | CONTROLLER | SERVER | ATTACKER
    label:      str       # Human-readable display name
    ip_address: str       # IP address for tooltip (empty string for switches)
    x:          float     # Normalised canvas X position (0.0 = left, 1.0 = right)
    y:          float     # Normalised canvas Y position (0.0 = top,  1.0 = bottom)
    color:      str       # Hex fill color
    icon:       str       # Icon identifier string for the renderer

    # Runtime-computed — updated by AnimationEngine on each tick
    packet_rate:  int  = field(default=0, compare=False)
    is_congested: bool = field(default=False, compare=False)
    is_blocked:   bool = field(default=False, compare=False)

    def to_dict(self) -> dict:
        """Serialise this Node to a JSON-safe dictionary."""
        return {
            "node_id":     self.node_id,
            "node_type":   self.node_type.value,
            "label":       self.label,
            "ip_address":  self.ip_address,
            "x":           self.x,
            "y":           self.y,
            "color":       self.color,
            "icon":        self.icon,
            "packet_rate": self.packet_rate,
            "is_congested": self.is_congested,
            "is_blocked":  self.is_blocked,
        }

    def __repr__(self) -> str:
        return (
            f"Node({self.node_id}, {self.node_type.value}, "
            f"ip={self.ip_address or 'N/A'}, pos=({self.x:.2f},{self.y:.2f}))"
        )


# ──────────────────────────────────────────────────────────────────────────────
# Link Dataclass
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class Link:
    """
    A bidirectional connection between two topology nodes.

    Represents an Ethernet link in the Mininet topology with
    its bandwidth and delay configuration.
    """

    link_id:        str   # Auto-generated: "node_a--node_b" (alphabetically sorted)
    node_a:         str   # First node ID
    node_b:         str   # Second node ID
    bandwidth_mbps: int   # Configured bandwidth (from mininet_topology/topology.py)
    delay_ms:       int   # Configured propagation delay

    # Runtime-computed — updated by AnimationEngine on each tick
    is_congested: bool = field(default=False, compare=False)
    packet_rate:  int  = field(default=0, compare=False)

    def connects(self, node_id_a: str, node_id_b: str) -> bool:
        """
        Return True if this link connects the two given nodes (order-independent).
        """
        return (
            (self.node_a == node_id_a and self.node_b == node_id_b)
            or
            (self.node_a == node_id_b and self.node_b == node_id_a)
        )

    def other_end(self, node_id: str) -> Optional[str]:
        """
        Given one endpoint's node ID, return the other endpoint's node ID.

        Returns None if node_id is not an endpoint of this link.
        """
        if self.node_a == node_id:
            return self.node_b
        if self.node_b == node_id:
            return self.node_a
        return None

    def to_dict(self) -> dict:
        """Serialise this Link to a JSON-safe dictionary."""
        return {
            "link_id":        self.link_id,
            "node_a":         self.node_a,
            "node_b":         self.node_b,
            "bandwidth_mbps": self.bandwidth_mbps,
            "delay_ms":       self.delay_ms,
            "is_congested":   self.is_congested,
            "packet_rate":    self.packet_rate,
        }

    def __repr__(self) -> str:
        return (
            f"Link({self.node_a} ↔ {self.node_b}, "
            f"{self.bandwidth_mbps}Mbps, {self.delay_ms}ms"
            f"{', CONGESTED' if self.is_congested else ''})"
        )


# ──────────────────────────────────────────────────────────────────────────────
# NetworkTopology
# ──────────────────────────────────────────────────────────────────────────────

class NetworkTopology:
    """
    In-memory graph of nodes and links representing the SDN network.

    Responsibilities:
      - Store Node and Link objects
      - Build the default topology mirroring mininet_topology/topology.py
      - Resolve shortest paths via BFS
      - Provide canvas coordinates for position interpolation
      - Track per-link congestion state (updated by AnimationEngine)

    Thread safety:
      - NetworkTopology is READ by multiple threads (AnimationEngine, PacketGenerator).
      - It is WRITTEN only during initialisation and by update_congestion() calls
        from the AnimationEngine tick thread.
      - No explicit locking is needed because dict access in CPython is GIL-protected
        and the only mutation after init is the is_congested / packet_rate fields.

    Usage
    -----
    >>> topology = NetworkTopology()        # default Mininet-mirrored topology
    >>> path = topology.resolve_path("host_a", "server")
    >>> coords = topology.get_node_position("switch_1")
    """

    def __init__(self) -> None:
        self._nodes: Dict[str, Node]       = {}
        self._links: Dict[str, Link]       = {}
        self._adjacency: Dict[str, List[str]] = {}   # node_id → [neighbour_id, ...]

        self._build_default_topology()
        logger.info(
            "NetworkTopology initialised: %d nodes, %d links",
            len(self._nodes), len(self._links),
        )

    # ── Build ──────────────────────────────────────────────────────────────

    def _build_default_topology(self) -> None:
        """
        Construct the default SDN topology that mirrors mininet_topology/topology.py.

        Nodes:   host_a (h1), host_b (h2), attacker, switch_1 (s1),
                 switch_2 (s2), switch_3 (s3), controller (Ryu), server
        Links:   as defined in DEFAULT_LINKS in config.py
        """
        # Add all default nodes
        for node_id, coords in DEFAULT_NODE_COORDS.items():
            node = Node(
                node_id    = node_id,
                node_type  = NodeType.from_string(DEFAULT_NODE_TYPES[node_id]),
                label      = DEFAULT_NODE_LABELS[node_id],
                ip_address = DEFAULT_NODE_IPS[node_id],
                x          = coords["x"],
                y          = coords["y"],
                color      = DEFAULT_NODE_COLORS[node_id],
                icon       = DEFAULT_NODE_ICONS[node_id],
            )
            self._add_node(node)

        # Add all default links
        for (node_a, node_b, bw, delay) in DEFAULT_LINKS:
            link = Link(
                link_id        = generate_link_id(node_a, node_b),
                node_a         = node_a,
                node_b         = node_b,
                bandwidth_mbps = bw,
                delay_ms       = delay,
            )
            self._add_link(link)

    def _add_node(self, node: Node) -> None:
        """Internal: register a node and initialise its adjacency list."""
        self._nodes[node.node_id] = node
        if node.node_id not in self._adjacency:
            self._adjacency[node.node_id] = []

    def _add_link(self, link: Link) -> None:
        """Internal: register a link and update the adjacency list for both endpoints."""
        self._links[link.link_id] = link
        # Adjacency is bidirectional
        self._adjacency.setdefault(link.node_a, [])
        self._adjacency.setdefault(link.node_b, [])
        if link.node_b not in self._adjacency[link.node_a]:
            self._adjacency[link.node_a].append(link.node_b)
        if link.node_a not in self._adjacency[link.node_b]:
            self._adjacency[link.node_b].append(link.node_a)

    # ── Public Node API ───────────────────────────────────────────────────

    def add_node(self, node: Node) -> None:
        """
        Add a custom node to the topology.

        Parameters
        ----------
        node : Node
            The node to add.

        Raises
        ------
        ValueError
            If a node with the same node_id already exists.
        """
        if node.node_id in self._nodes:
            raise ValueError(
                f"Node '{node.node_id}' already exists in the topology."
            )
        self._add_node(node)
        logger.debug("Added node: %s", node)

    def add_link(self, link: Link) -> None:
        """
        Add a custom link to the topology.

        Parameters
        ----------
        link : Link
            The link to add.

        Raises
        ------
        ValueError
            If either endpoint node does not exist, or the link already exists.
        """
        for node_id in (link.node_a, link.node_b):
            if node_id not in self._nodes:
                raise ValueError(
                    f"Cannot add link: node '{node_id}' does not exist in topology."
                )
        if link.link_id in self._links:
            raise ValueError(
                f"Link '{link.link_id}' already exists in the topology."
            )
        self._add_link(link)
        logger.debug("Added link: %s", link)

    def get_node(self, node_id: str) -> Node:
        """
        Retrieve a node by its ID.

        Raises
        ------
        KeyError
            If node_id does not exist in the topology.
        """
        try:
            return self._nodes[node_id]
        except KeyError:
            raise KeyError(
                f"Node '{node_id}' not found. "
                f"Available nodes: {list(self._nodes.keys())}"
            )

    def get_node_safe(self, node_id: str) -> Optional[Node]:
        """Return a node by ID, or None if not found (no exception)."""
        return self._nodes.get(node_id)

    def get_all_nodes(self) -> List[Node]:
        """Return all nodes as a list (order matches insertion order)."""
        return list(self._nodes.values())

    def node_exists(self, node_id: str) -> bool:
        """Return True if a node with the given ID exists."""
        return node_id in self._nodes

    # ── Public Link API ───────────────────────────────────────────────────

    def get_link(self, node_a: str, node_b: str) -> Optional[Link]:
        """
        Retrieve the link between two nodes (order-independent).

        Returns None if no direct link exists between these nodes.
        """
        link_id = generate_link_id(node_a, node_b)
        return self._links.get(link_id)

    def get_all_links(self) -> List[Link]:
        """Return all links as a list."""
        return list(self._links.values())

    # ── Path Resolution ───────────────────────────────────────────────────

    def resolve_path(self, src: str, dst: str) -> List[str]:
        """
        Find the shortest path between two nodes using Breadth-First Search.

        First checks the DEFAULT_PATHS lookup table for O(1) retrieval.
        Falls back to BFS if the pair is not in the table.

        Parameters
        ----------
        src : str
            Source node ID.
        dst : str
            Destination node ID.

        Returns
        -------
        List[str]
            Ordered list of node IDs from src to dst (inclusive).
            Example: ["host_a", "switch_1", "controller", "switch_2", "switch_3", "server"]

        Raises
        ------
        KeyError
            If src or dst does not exist in the topology.
        ValueError
            If no path exists between src and dst.
        """
        # Validate both endpoints exist
        for node_id in (src, dst):
            if node_id not in self._nodes:
                raise KeyError(
                    f"Node '{node_id}' not found. "
                    f"Available: {list(self._nodes.keys())}"
                )

        if src == dst:
            return [src]

        # Check pre-computed path table first
        if src in DEFAULT_PATHS and dst in DEFAULT_PATHS[src]:
            return list(DEFAULT_PATHS[src][dst])

        # BFS
        return self._bfs(src, dst)

    def _bfs(self, src: str, dst: str) -> List[str]:
        """
        Breadth-First Search for shortest path from src to dst.

        Returns
        -------
        List[str]
            Ordered path from src to dst.

        Raises
        ------
        ValueError
            If no path exists.
        """
        queue: deque = deque([[src]])
        visited: Set[str] = {src}

        while queue:
            path = queue.popleft()
            current = path[-1]

            for neighbour in self._adjacency.get(current, []):
                if neighbour == dst:
                    return path + [neighbour]
                if neighbour not in visited:
                    visited.add(neighbour)
                    queue.append(path + [neighbour])

        raise ValueError(
            f"No path found between '{src}' and '{dst}' in the topology."
        )

    # ── Position ──────────────────────────────────────────────────────────

    def get_node_position(self, node_id: str) -> Tuple[float, float]:
        """
        Return the (x, y) canvas coordinates of a node.

        Parameters
        ----------
        node_id : str
            The node ID to look up.

        Returns
        -------
        Tuple[float, float]
            (x, y) where both are normalised to 0.0–1.0.

        Raises
        ------
        KeyError
            If node_id does not exist.
        """
        node = self.get_node(node_id)
        return (node.x, node.y)

    # ── Congestion Tracking ───────────────────────────────────────────────

    def update_congestion(
        self,
        link_id: str,
        packet_rate: int,
        threshold_pps: int = 50,
    ) -> None:
        """
        Update congestion state on a link based on current packet rate.

        Called by AnimationEngine on each tick to reflect live traffic load.

        Parameters
        ----------
        link_id : str
            The link to update (generated by generate_link_id()).
        packet_rate : int
            Current packets per second transiting this link.
        threshold_pps : int
            Packets per second above which the link is considered congested.
        """
        link = self._links.get(link_id)
        if link is None:
            return
        link.packet_rate = packet_rate
        link.is_congested = packet_rate > threshold_pps

    def update_node_state(
        self,
        node_id: str,
        packet_rate: int = 0,
        is_blocked: bool = False,
    ) -> None:
        """
        Update visual state on a node (congestion / blocked indicators).

        Parameters
        ----------
        node_id : str
        packet_rate : int
        is_blocked : bool
            True when this node's IP is in the mitigation engine's blocked list.
        """
        node = self._nodes.get(node_id)
        if node is None:
            return
        node.packet_rate = packet_rate
        node.is_congested = packet_rate > 50
        node.is_blocked = is_blocked

    # ── Serialisation ─────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        """
        Serialise the full topology to a JSON-safe dictionary.

        Used by:
          - SimulationManager.get_topology() REST endpoint
          - WebSocket 'topology_init' message on client connect
        """
        return {
            "nodes": [n.to_dict() for n in self._nodes.values()],
            "links": [l.to_dict() for l in self._links.values()],
        }

    # ── Diagnostics ───────────────────────────────────────────────────────

    def summary(self) -> str:
        """Return a one-line human-readable summary of the topology."""
        return (
            f"NetworkTopology: {len(self._nodes)} nodes, "
            f"{len(self._links)} links"
        )

    def __repr__(self) -> str:
        return self.summary()

"""
animation_engine.py
────────────────────
The heartbeat of the simulation — a 20 FPS tick loop that animates packets.

On every tick (every 50ms by default) the engine:
  1. Evicts stale completed packets from the queue (memory management)
  2. Iterates all active packets and advances each one along its path
  3. Detects node arrivals and fires the appropriate lifecycle event
  4. Updates (x, y) coordinates via linear interpolation
  5. Updates live statistics (pps, bytes/s, avg delay, in-flight count)

State machine enforced here:
  CREATED / QUEUED → MOVING → AT_SWITCH → AT_CONTROLLER → FORWARDED
                                         → BLOCKED  (if attack packet)
                                         → DROPPED  (if explicitly signalled)
                            → DELIVERED  (when destination node reached)

All of this runs on a single daemon thread (no parallelism within the engine).
PacketQueue's lock ensures safe cross-thread packet updates.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Deque, Optional, Tuple

from simulation.config import SimulationConfig, DEFAULT_CONFIG
from simulation.network_topology import NetworkTopology, NodeType
from simulation.packet import Packet, PacketStatus, PacketType
from simulation.packet_queue import PacketQueue
from simulation.simulation_events import EventBus, EventType, SimulationEvent
from simulation.utils import lerp, unix_now, safe_divide, rolling_average

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# LiveStats — mutable statistics updated on every tick
# ──────────────────────────────────────────────────────────────────────────────

@dataclass
class LiveStats:
    """
    Live statistics snapshot maintained by the AnimationEngine.

    All fields are updated atomically at the end of each tick.
    SimulationManager reads these via get_stats() to serve the REST API.
    """
    packets_created:    int   = 0
    packets_delivered:  int   = 0
    packets_blocked:    int   = 0
    packets_dropped:    int   = 0
    packets_in_flight:  int   = 0
    packets_waiting:    int   = 0
    packets_per_second: float = 0.0
    bytes_per_second:   float = 0.0
    avg_delay_ms:       float = 0.0
    simulation_time_sec: float = 0.0
    tick_count:         int   = 0
    total_bytes:        int   = 0

    def to_dict(self) -> dict:
        """Return a JSON-safe dict for the API response."""
        return {
            "packets_created":    self.packets_created,
            "packets_delivered":  self.packets_delivered,
            "packets_blocked":    self.packets_blocked,
            "packets_dropped":    self.packets_dropped,
            "packets_in_flight":  self.packets_in_flight,
            "packets_waiting":    self.packets_waiting,
            "packets_per_second": round(self.packets_per_second, 2),
            "bytes_per_second":   round(self.bytes_per_second, 2),
            "avg_delay_ms":       round(self.avg_delay_ms, 1),
            "simulation_time_sec": round(self.simulation_time_sec, 1),
            "tick_count":         self.tick_count,
            "total_bytes":        self.total_bytes,
        }


# ──────────────────────────────────────────────────────────────────────────────
# AnimationEngine
# ──────────────────────────────────────────────────────────────────────────────

class AnimationEngine:
    """
    20 FPS animation tick loop for the simulation.

    Responsibilities:
      - Run a daemon thread that fires every tick_interval_ms milliseconds
      - Advance every active packet's progress along its current edge
      - Interpolate (x, y) canvas coordinates between adjacent nodes
      - Detect node arrivals and transition packet state
      - Fire lifecycle events through the EventBus
      - Evict stale completed packets to bound queue memory
      - Maintain live statistics

    Usage
    -----
    >>> engine = AnimationEngine(queue, topology, event_bus, config)
    >>> engine.start()
    # Daemon thread runs; packets start moving
    >>> engine.get_stats()
    {'packets_in_flight': 34, 'packets_per_second': 1420, ...}
    >>> engine.stop()
    """

    def __init__(
        self,
        queue:     PacketQueue,
        topology:  NetworkTopology,
        event_bus: EventBus,
        config:    SimulationConfig = DEFAULT_CONFIG,
    ) -> None:
        self._queue     = queue
        self._topology  = topology
        self._event_bus = event_bus
        self._config    = config

        self._running: bool = False
        self._paused:  bool = False

        self._stop_event  = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()   # Initially unblocked

        self._thread: Optional[threading.Thread] = None
        self._start_time: float = 0.0

        # Live statistics
        self._stats = LiveStats()
        self._stats_lock = threading.Lock()

        # Rate calculation: track events in a rolling time window
        # (packet_id, completed_at) for recently completed packets
        self._recent_completions: Deque[Tuple[str, float, int]] = deque(maxlen=2000)
        # (packet_id, completed_at, size_bytes)

        # Cumulative counters (monotonically increasing)
        self._total_delivered: int = 0
        self._total_blocked:   int = 0
        self._total_dropped:   int = 0
        self._total_bytes:     int = 0

        # Rolling average for delay computation
        self._delay_sample_count: int = 0

        logger.debug("AnimationEngine initialised (tick=%dms).", config.tick_interval_ms)

    # ── Public Control API ────────────────────────────────────────────────────

    def start(self) -> bool:
        """
        Start the animation tick loop on a daemon thread.

        Returns
        -------
        bool
            True if started successfully, False if already running.
        """
        if self._running:
            logger.warning("AnimationEngine.start() called while already running.")
            return False

        self._running = True
        self._paused  = False
        self._start_time = unix_now()
        self._stop_event.clear()
        self._pause_event.set()

        self._thread = threading.Thread(
            target=self._tick_loop,
            name="AnimationEngine",
            daemon=True,
        )
        self._thread.start()
        logger.info("AnimationEngine started (tick interval: %dms).", self._config.tick_interval_ms)
        return True

    def stop(self) -> bool:
        """
        Signal the tick loop to stop and wait for it to exit.

        Returns
        -------
        bool
            True if stopped, False if not running.
        """
        if not self._running:
            return False

        self._stop_event.set()
        self._pause_event.set()   # Unblock if paused
        self._running = False

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

        logger.info("AnimationEngine stopped after %d ticks.", self._stats.tick_count)
        return True

    def pause(self) -> bool:
        """Pause the tick loop between ticks."""
        if not self._running:
            return False
        self._paused = True
        self._pause_event.clear()
        logger.info("AnimationEngine paused.")
        return True

    def resume(self) -> bool:
        """Resume the tick loop from a paused state."""
        if not self._running:
            return False
        self._paused = False
        self._pause_event.set()
        logger.info("AnimationEngine resumed.")
        return True

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    def get_stats(self) -> LiveStats:
        """
        Return a snapshot of the current live statistics.

        Thread-safe: acquires stats_lock briefly to copy the struct.
        """
        with self._stats_lock:
            # Return a copy so callers can't mutate it
            return LiveStats(
                packets_created    = self._stats.packets_created,
                packets_delivered  = self._total_delivered,
                packets_blocked    = self._total_blocked,
                packets_dropped    = self._total_dropped,
                packets_in_flight  = self._stats.packets_in_flight,
                packets_waiting    = self._stats.packets_waiting,
                packets_per_second = self._stats.packets_per_second,
                bytes_per_second   = self._stats.bytes_per_second,
                avg_delay_ms       = self._stats.avg_delay_ms,
                simulation_time_sec= self._stats.simulation_time_sec,
                tick_count         = self._stats.tick_count,
                total_bytes        = self._total_bytes,
            )

    def get_current_frame(self) -> dict:
        """
        Build the current animation frame payload for WebSocket push.

        Called by the broadcaster every 100ms.
        Contains: frame_id, timestamp, packet list, link congestion states.
        """
        all_packets = self._queue.get_active()
        links = self._topology.get_all_links()

        return {
            "frame_id": str(self._stats.tick_count),
            "ts":       unix_now(),
            "packets":  [p.to_dict() for p in all_packets],
            "link_states": [
                {
                    "id":        lnk.link_id,
                    "congested": lnk.is_congested,
                    "pps":       lnk.packet_rate,
                }
                for lnk in links
            ],
        }

    # ── Tick Loop ─────────────────────────────────────────────────────────────

    def _tick_loop(self) -> None:
        """
        Main tick loop running on the AnimationEngine daemon thread.

        Fires every tick_interval_ms milliseconds.
        Uses time.sleep() for the interval — no busy-waiting.
        """
        tick_seconds = self._config.tick_interval_ms / 1000.0
        logger.debug("AnimationEngine tick loop started.")

        while not self._stop_event.is_set():
            # Block here if paused
            self._pause_event.wait()
            if self._stop_event.is_set():
                break

            tick_start = time.perf_counter()

            try:
                self._tick()
            except Exception as exc:
                logger.error(
                    "AnimationEngine tick error: %s", exc, exc_info=True
                )

            # Sleep for the remainder of the tick interval
            elapsed = time.perf_counter() - tick_start
            sleep_time = max(0.0, tick_seconds - elapsed)
            if sleep_time > 0:
                self._stop_event.wait(timeout=sleep_time)

        logger.debug("AnimationEngine tick loop exited.")

    def _tick(self) -> None:
        """
        Single animation tick — the core update step.

        Steps:
          1. Evict completed packets older than TTL
          2. For each active packet, advance position + check for node arrival
          3. Update live statistics
        """
        # Step 1: Evict stale completed packets
        self._queue.evict_completed(self._config.completed_ttl_seconds)

        # Step 2: Advance all active packets
        active_packets = self._queue.get_active()
        for packet in active_packets:
            self._advance_packet(packet)

        # Step 3: Update statistics
        self._update_stats(active_packets)

    # ── Packet Advancement ────────────────────────────────────────────────────

    def _advance_packet(self, packet: Packet) -> None:
        """
        Advance a single packet one step along its current edge.

        Progress increment = (speed × tick_interval_ms) / edge_transit_ms
        At 1.0× speed with 50ms tick and 1000ms edge: increment = 0.05 (5% per tick → 20 ticks per edge)
        At 9.0× speed (attack): increment = 0.45 (2-3 ticks per edge — very fast)

        If progress reaches or exceeds 1.0, the packet has arrived at the
        next node and _arrive_at_node() is called.

        Parameters
        ----------
        packet : Packet  The packet to advance (modified in-place, then updated in queue)
        """
        if packet.status == PacketStatus.CREATED or packet.status == PacketStatus.QUEUED:
            packet.status = PacketStatus.MOVING
            self._event_bus.emit(SimulationEvent(
                event_type = EventType.PACKET_STARTED,
                packet_id  = packet.packet_id,
                node_id    = packet.get_current_node(),
            ))

        # Compute progress increment for this tick
        increment = (packet.speed * self._config.tick_interval_ms) / self._config.edge_transit_ms
        packet.progress = min(packet.progress + increment, 1.0)

        # Update interpolated canvas position
        packet.x, packet.y = self._interpolate_position(packet)

        # Check for edge completion
        if packet.progress >= 1.0:
            self._arrive_at_node(packet)
        else:
            # Still in transit — update queue with new position
            self._queue.update_packet(packet)

    def _interpolate_position(self, packet: Packet) -> Tuple[float, float]:
        """
        Compute the current (x, y) canvas position via linear interpolation.

        Interpolates between the coordinates of the current edge's source node
        and destination node, using packet.progress as the interpolation factor.

        Parameters
        ----------
        packet : Packet

        Returns
        -------
        Tuple[float, float]  (x, y) normalised canvas coordinates
        """
        current_node_id = packet.get_current_node()
        next_node_id    = packet.get_next_node()

        if current_node_id is None:
            return (packet.x, packet.y)

        try:
            src_x, src_y = self._topology.get_node_position(current_node_id)
        except KeyError:
            return (packet.x, packet.y)

        if next_node_id is None:
            return (src_x, src_y)

        try:
            dst_x, dst_y = self._topology.get_node_position(next_node_id)
        except KeyError:
            return (src_x, src_y)

        x = lerp(src_x, dst_x, packet.progress)
        y = lerp(src_y, dst_y, packet.progress)
        return (x, y)

    def _arrive_at_node(self, packet: Packet) -> None:
        """
        Handle a packet's arrival at the destination of its current edge.

        Steps:
          1. Determine which node was just reached
          2. Apply the state transition for that node type
          3. Emit the appropriate lifecycle event
          4. Advance current_edge_index and reset progress
          5. Check if the final destination has been reached

        Parameters
        ----------
        packet : Packet  Modified in-place; updated in queue before returning.
        """
        next_node_id = packet.get_next_node()
        if next_node_id is None:
            # Edge case: no next node — mark as dropped
            self._transition_to_dropped(packet, reason="no_next_node")
            return

        # Snap position to the arrived node
        try:
            node_x, node_y = self._topology.get_node_position(next_node_id)
            packet.x = node_x
            packet.y = node_y
        except KeyError:
            pass

        # Move to the next edge
        packet.current_edge_index += 1
        packet.progress = 0.0

        # Determine what to do at this node
        try:
            node = self._topology.get_node(next_node_id)
        except KeyError:
            self._transition_to_dropped(packet, reason="node_not_found")
            return

        node_type = node.node_type

        # ── State machine transitions ────────────────────────────────────
        if next_node_id == packet.destination:
            # Destination reached
            self._transition_to_delivered(packet)

        elif node_type == NodeType.SWITCH:
            if packet.packet_type.is_attack():
                # Attack packet detected at switch → block it
                self._transition_to_blocked(packet, switch_id=next_node_id)
            else:
                # Normal packet passing through switch
                self._transition_to_at_switch(packet, switch_id=next_node_id)

        elif node_type == NodeType.CONTROLLER:
            # Packet arrives at controller for flow table lookup
            self._transition_to_at_controller(packet)

        else:
            # Intermediate host or unknown node type — keep moving
            packet.status = PacketStatus.MOVING
            self._queue.update_packet(packet)

    # ── State Transition Helpers ──────────────────────────────────────────────

    def _transition_to_at_switch(self, packet: Packet, switch_id: str) -> None:
        """Transition packet to AT_SWITCH and immediately continue toward controller."""
        packet.status = PacketStatus.AT_SWITCH
        packet.color  = self._config.packet_colors.get("AT_SWITCH", "#00BCD4")
        self._queue.update_packet(packet)

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_AT_SWITCH,
            packet_id  = packet.packet_id,
            node_id    = switch_id,
            data       = {"packet_type": packet.packet_type.value},
        ))

        # Brief AT_SWITCH pause is visual only — next tick resumes MOVING
        packet.status = PacketStatus.FORWARDED
        packet.color  = self._config.packet_colors.get("FORWARDED", "#43A047")
        self._queue.update_packet(packet)

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_FORWARDED,
            packet_id  = packet.packet_id,
            node_id    = switch_id,
        ))

    def _transition_to_at_controller(self, packet: Packet) -> None:
        """Transition packet to AT_CONTROLLER."""
        packet.status = PacketStatus.AT_CONTROLLER
        packet.color  = self._config.packet_colors.get("AT_CONTROLLER", "#7C4DFF")
        self._queue.update_packet(packet)

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_AT_CONTROLLER,
            packet_id  = packet.packet_id,
            node_id    = "controller",
            data       = {"confidence": packet.confidence},
        ))

        # Resume moving immediately — controller lookup is instantaneous in simulation
        packet.status = PacketStatus.MOVING
        self._queue.update_packet(packet)

    def _transition_to_delivered(self, packet: Packet) -> None:
        """Transition packet to DELIVERED (success terminal state)."""
        packet.status       = PacketStatus.DELIVERED
        packet.color        = self._config.packet_colors.get("DELIVERED", "#00E676")
        packet.completed_at = unix_now()
        self._queue.update_packet(packet)

        self._total_delivered += 1
        self._total_bytes     += packet.size_bytes

        lifetime_ms = packet.get_lifetime_ms()
        self._delay_sample_count += 1
        with self._stats_lock:
            self._stats.avg_delay_ms = rolling_average(
                lifetime_ms,
                self._stats.avg_delay_ms,
                self._delay_sample_count,
            )

        self._recent_completions.append(
            (packet.packet_id, packet.completed_at, packet.size_bytes)
        )

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_DELIVERED,
            packet_id  = packet.packet_id,
            node_id    = packet.destination,
            data       = {
                "packet_type": packet.packet_type.value,
                "lifetime_ms": round(lifetime_ms, 1),
                "size_bytes":  packet.size_bytes,
            },
        ))

        if self._config.log_packet_events:
            logger.debug(
                "DELIVERED: %s → %s in %.1fms",
                packet.source, packet.destination, lifetime_ms
            )

    def _transition_to_blocked(self, packet: Packet, switch_id: str) -> None:
        """Transition attack packet to BLOCKED at a switch (simulates mitigation)."""
        packet.status       = PacketStatus.BLOCKED
        packet.color        = self._config.packet_colors.get("BLOCKED", "#FF9100")
        packet.completed_at = unix_now()
        self._queue.update_packet(packet)

        self._total_blocked += 1
        self._recent_completions.append(
            (packet.packet_id, packet.completed_at, 0)
        )

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_BLOCKED,
            packet_id  = packet.packet_id,
            node_id    = switch_id,
            data       = {
                "packet_type": packet.packet_type.value,
                "src_ip":      self._topology.get_node(packet.source).ip_address
                               if self._topology.node_exists(packet.source) else "unknown",
                "confidence":  packet.confidence,
            },
        ))

        if self._config.log_packet_events:
            logger.debug(
                "BLOCKED: %s attack packet %s at switch %s (confidence=%.2f)",
                packet.packet_type.value, packet.packet_id, switch_id, packet.confidence
            )

    def _transition_to_dropped(self, packet: Packet, reason: str = "unknown") -> None:
        """Transition a packet to DROPPED (error/congestion terminal state)."""
        packet.status       = PacketStatus.DROPPED
        packet.color        = self._config.packet_colors.get("DROPPED", "#78909C")
        packet.completed_at = unix_now()
        self._queue.update_packet(packet)

        self._total_dropped += 1

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.PACKET_DROPPED,
            packet_id  = packet.packet_id,
            node_id    = packet.get_current_node(),
            data       = {"reason": reason},
        ))

        logger.warning(
            "DROPPED: packet %s — reason: %s", packet.packet_id, reason
        )

    # ── Statistics ────────────────────────────────────────────────────────────

    def _update_stats(self, active_packets: list) -> None:
        """
        Recompute live statistics from the current queue state and recent history.

        Called at the end of every tick.
        """
        now = unix_now()
        window_start = now - self._config.stats_window_sec

        # Count recent completions within the rolling window for PPS calculation
        recent = [
            (pid, ts, sz)
            for (pid, ts, sz) in self._recent_completions
            if ts >= window_start
        ]
        window_pps   = safe_divide(len(recent), self._config.stats_window_sec)
        window_bps   = safe_divide(
            sum(sz for _, _, sz in recent), self._config.stats_window_sec
        )

        # Count queue states
        status_counts = self._queue.count_by_status()
        in_flight = sum(
            status_counts.get(s, 0)
            for s in ("MOVING", "AT_SWITCH", "AT_CONTROLLER", "FORWARDED")
        )
        waiting = status_counts.get("QUEUED", 0) + status_counts.get("CREATED", 0)

        with self._stats_lock:
            self._stats.tick_count          += 1
            self._stats.simulation_time_sec  = now - self._start_time
            self._stats.packets_in_flight    = in_flight
            self._stats.packets_waiting      = waiting
            self._stats.packets_per_second   = window_pps
            self._stats.bytes_per_second     = window_bps
            self._stats.packets_created      = sum(status_counts.values())
            self._stats.total_bytes          = self._total_bytes

    # ── Diagnostics ───────────────────────────────────────────────────────────

    def __repr__(self) -> str:
        stats = self.get_stats()
        return (
            f"AnimationEngine("
            f"running={self._running}, "
            f"tick={stats.tick_count}, "
            f"in_flight={stats.packets_in_flight}, "
            f"pps={stats.packets_per_second:.1f})"
        )

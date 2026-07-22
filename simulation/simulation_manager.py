"""
simulation_manager.py
─────────────────────
The Facade — the single entry point for all simulation operations.

External code (Flask API, tests, Jupyter notebooks, future mobile interface)
ONLY interacts with SimulationManager. They never import AnimationEngine,
PacketGenerator, PacketQueue, or EventBus directly.

Responsibilities:
  - Instantiate and own all subsystems (topology, queue, event_bus, generator, engine)
  - Expose a clean, string-based public API that validates inputs before delegating
  - Subscribe to internal events to maintain aggregate counters
  - Provide the statistics and packet-list outputs consumed by the REST API
  - Manage simulation state: IDLE → RUNNING → PAUSED → STOPPED

The manager does NOT:
  - Animate packets (that is AnimationEngine's job)
  - Spawn packets (that is PacketGenerator's job)
  - Modify any existing project module
"""

from __future__ import annotations

import logging
import threading
from enum import Enum, auto
from typing import Any, Callable, Dict, List, Optional

from simulation.animation_engine import AnimationEngine, LiveStats
from simulation.config import SimulationConfig, DEFAULT_CONFIG
from simulation.network_topology import NetworkTopology
from simulation.packet import Packet, PacketStatus, PacketType
from simulation.packet_generator import PacketFactory, PacketGenerator, SimulationMode
from simulation.packet_queue import PacketQueue
from simulation.simulation_events import EventBus, EventType, SimulationEvent
from simulation.utils import unix_now, format_duration, format_bytes

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# SimulationState
# ──────────────────────────────────────────────────────────────────────────────

class SimulationState(Enum):
    """High-level lifecycle state of the SimulationManager."""
    IDLE    = auto()   # Not started yet (fresh instance)
    RUNNING = auto()   # Generation and animation are active
    PAUSED  = auto()   # Both generator and engine are paused
    STOPPED = auto()   # Explicitly stopped; queue may still hold packets


# ──────────────────────────────────────────────────────────────────────────────
# SimulationManager
# ──────────────────────────────────────────────────────────────────────────────

class SimulationManager:
    """
    Facade for the entire simulation module.

    Usage
    -----
    >>> from simulation import SimulationManager
    >>> manager = SimulationManager()

    >>> manager.start_simulation(mode="SEND_50")
    True

    >>> import time; time.sleep(3)  # let animation run

    >>> stats = manager.get_statistics()
    >>> packets = manager.get_packet_list()

    >>> manager.stop_simulation()
    True

    The manager is safe to use from multiple threads (e.g., Flask request
    threads reading statistics while the animation thread updates the queue).

    Parameters
    ----------
    config : SimulationConfig | None
        Optional configuration override. Uses DEFAULT_CONFIG if None.
    """

    def __init__(self, config: Optional[SimulationConfig] = None) -> None:
        self._config: SimulationConfig = config or DEFAULT_CONFIG
        self._state:  SimulationState  = SimulationState.IDLE
        self._state_lock = threading.Lock()

        # ── Subsystem instantiation (dependency order) ─────────────────────
        self._topology:  NetworkTopology = NetworkTopology()
        self._queue:     PacketQueue     = PacketQueue(
            max_size=self._config.max_queue_size
        )
        self._event_bus: EventBus        = EventBus()
        self._generator: PacketGenerator = PacketGenerator(
            topology  = self._topology,
            queue     = self._queue,
            event_bus = self._event_bus,
            config    = self._config,
        )
        self._engine: AnimationEngine = AnimationEngine(
            queue     = self._queue,
            topology  = self._topology,
            event_bus = self._event_bus,
            config    = self._config,
        )

        # ── Aggregate counters maintained via event subscriptions ──────────
        self._counter_lock = threading.Lock()
        self._counter_created:   int = 0
        self._counter_delivered: int = 0
        self._counter_blocked:   int = 0
        self._counter_dropped:   int = 0

        # Track when simulation started for uptime calculation
        self._started_at: Optional[float] = None

        # Internal subscription IDs for cleanup on reset()
        self._subscription_ids: List[str] = []

        self._setup_internal_subscriptions()
        logger.info("SimulationManager initialised.")

    # ── Internal Event Subscriptions ──────────────────────────────────────────

    def _setup_internal_subscriptions(self) -> None:
        """
        Subscribe to internal events to maintain aggregate counters.

        These handlers are lightweight — they only increment integers.
        They run on the AnimationEngine thread, so they must be fast.
        """
        subs = [
            (EventType.PACKET_CREATED,   self._on_packet_created),
            (EventType.PACKET_DELIVERED, self._on_packet_delivered),
            (EventType.PACKET_BLOCKED,   self._on_packet_blocked),
            (EventType.PACKET_DROPPED,   self._on_packet_dropped),
        ]
        for event_type, handler in subs:
            sub_id = self._event_bus.subscribe(event_type, handler)
            self._subscription_ids.append(sub_id)

    def _on_packet_created(self, event: SimulationEvent) -> None:
        with self._counter_lock:
            self._counter_created += 1

    def _on_packet_delivered(self, event: SimulationEvent) -> None:
        with self._counter_lock:
            self._counter_delivered += 1

    def _on_packet_blocked(self, event: SimulationEvent) -> None:
        with self._counter_lock:
            self._counter_blocked += 1

    def _on_packet_dropped(self, event: SimulationEvent) -> None:
        with self._counter_lock:
            self._counter_dropped += 1

    # ── Public API ────────────────────────────────────────────────────────────

    def start_simulation(self, mode: str = "SEND_50") -> bool:
        """
        Start the simulation in the given mode.

        Starts both the AnimationEngine tick thread and the PacketGenerator
        thread. Returns True on success, False if already running.

        Parameters
        ----------
        mode : str
            Case-insensitive mode name. Valid values:
            "SEND_10", "SEND_50", "SEND_100", "SEND_1000",
            "CONTINUOUS", "ATTACK", "DEMO"

        Returns
        -------
        bool
            True if simulation started, False if already running.

        Raises
        ------
        ValueError
            If the mode string is not a valid SimulationMode.
        """
        with self._state_lock:
            if self._state == SimulationState.RUNNING:
                logger.warning("start_simulation() called while already RUNNING.")
                return False

        simulation_mode = self._validate_mode(mode)

        with self._state_lock:
            self._state = SimulationState.RUNNING
            self._started_at = unix_now()

        engine_started    = self._engine.start()
        generator_started = self._generator.start(simulation_mode)

        if engine_started and generator_started:
            self._event_bus.emit(SimulationEvent(
                event_type = EventType.SIMULATION_STARTED,
                data       = {"mode": mode},
            ))
            logger.info("Simulation STARTED in mode: %s", mode.upper())
            return True

        # Rollback on partial failure
        logger.error("Failed to start simulation (engine=%s, generator=%s).",
                     engine_started, generator_started)
        self._engine.stop()
        self._generator.stop()
        with self._state_lock:
            self._state = SimulationState.IDLE
        return False

    def stop_simulation(self) -> bool:
        """
        Stop the simulation completely.

        Stops both the generator and engine threads. The queue is NOT cleared
        so that packets that have already been delivered/blocked remain
        visible in get_packet_list() for the dashboard.

        Returns
        -------
        bool
            True if stopped, False if already stopped/idle.
        """
        with self._state_lock:
            if self._state in (SimulationState.IDLE, SimulationState.STOPPED):
                logger.warning("stop_simulation() called while already stopped.")
                return False
            self._state = SimulationState.STOPPED

        self._generator.stop()
        self._engine.stop()

        self._event_bus.emit(SimulationEvent(
            event_type = EventType.SIMULATION_STOPPED,
            data       = self.get_statistics(),
        ))

        logger.info("Simulation STOPPED.")
        return True

    def pause_simulation(self) -> bool:
        """
        Pause the simulation — freeze all packet movement and generation.

        Both the AnimationEngine tick and PacketGenerator spawn loop are
        suspended without losing any state. Call resume_simulation() to continue.

        Returns
        -------
        bool
            True if paused, False if not running or already paused.
        """
        with self._state_lock:
            if self._state != SimulationState.RUNNING:
                logger.warning(
                    "pause_simulation() called while state is %s.", self._state.name
                )
                return False
            self._state = SimulationState.PAUSED

        self._generator.pause()
        self._engine.pause()

        self._event_bus.emit(SimulationEvent(event_type=EventType.SIMULATION_PAUSED))
        logger.info("Simulation PAUSED.")
        return True

    def resume_simulation(self) -> bool:
        """
        Resume the simulation from a paused state.

        Returns
        -------
        bool
            True if resumed, False if not paused.
        """
        with self._state_lock:
            if self._state != SimulationState.PAUSED:
                logger.warning(
                    "resume_simulation() called while state is %s.", self._state.name
                )
                return False
            self._state = SimulationState.RUNNING

        self._generator.resume()
        self._engine.resume()

        self._event_bus.emit(SimulationEvent(event_type=EventType.SIMULATION_RESUMED))
        logger.info("Simulation RESUMED.")
        return True

    def create_packets(
        self,
        count: int,
        packet_type: str = "NORMAL",
        source: str = "host_a",
        destination: str = "server",
        confidence: float = 0.0,
        speed_override: Optional[float] = None,
    ) -> List[str]:
        """
        Manually spawn a specific number of packets into the queue.

        This is the endpoint called by the Flask API when the mobile remote
        sends 'POST /api/simulation/trigger'. It does NOT require the simulation
        to be running — packets will animate once the engine is started.

        Parameters
        ----------
        count : int
            Number of packets to create (1–100).
        packet_type : str
            "NORMAL", "SYN_FLOOD", "UDP_FLOOD", "ICMP_FLOOD", or "ARP"
        source : str
            Source node ID.
        destination : str
            Destination node ID.
        confidence : float
            ML confidence (0.0–1.0). Only meaningful for attack packets.
        speed_override : float | None
            Override the default packet speed multiplier.

        Returns
        -------
        List[str]
            List of packet_id strings for each packet created.

        Raises
        ------
        ValueError
            If packet_type is invalid, count is out of range,
            or source/destination nodes do not exist.
        """
        # Validate count
        if not (1 <= count <= 100):
            raise ValueError(f"count must be between 1 and 100, got {count}.")

        # Validate packet type
        ptype = PacketType.from_string(packet_type)

        # Validate topology nodes
        for node_id in (source, destination):
            if not self._topology.node_exists(node_id):
                raise ValueError(
                    f"Node '{node_id}' does not exist. "
                    f"Available: {[n.node_id for n in self._topology.get_all_nodes()]}"
                )

        created_ids: List[str] = []
        for _ in range(count):
            try:
                packet = PacketFactory.create(
                    source         = source,
                    destination    = destination,
                    packet_type    = ptype,
                    topology       = self._topology,
                    config         = self._config,
                    confidence     = confidence,
                    speed_override = speed_override,
                )
                if self._queue.enqueue(packet):
                    created_ids.append(packet.packet_id)
                    self._event_bus.emit(SimulationEvent(
                        event_type = EventType.PACKET_CREATED,
                        packet_id  = packet.packet_id,
                        node_id    = source,
                        data       = {
                            "packet_type": ptype.value,
                            "source":      source,
                            "destination": destination,
                            "confidence":  confidence,
                            "manual":      True,
                        },
                    ))
            except Exception as exc:
                logger.error("create_packets: failed to create packet: %s", exc)

        logger.info(
            "create_packets: spawned %d/%d %s packets (%s → %s).",
            len(created_ids), count, packet_type, source, destination
        )
        return created_ids

    def get_statistics(self) -> Dict[str, Any]:
        """
        Return a complete statistics snapshot for the REST API.

        Combines:
          - AnimationEngine live stats (pps, delay, in_flight)
          - Manager-level aggregate counters (created, delivered, blocked, dropped)
          - Queue size information
          - Simulation state and uptime

        Returns
        -------
        dict
            JSON-safe dictionary with all statistics fields.
        """
        engine_stats: LiveStats = self._engine.get_stats()
        queue_counts = self._queue.count_by_status()
        type_counts  = self._queue.count_by_type()

        with self._counter_lock:
            created   = self._counter_created
            delivered = self._counter_delivered
            blocked   = self._counter_blocked
            dropped   = self._counter_dropped

        uptime_sec = (unix_now() - self._started_at) if self._started_at else 0.0

        return {
            # Aggregate counters
            "packets_created":     created,
            "packets_delivered":   delivered,
            "packets_blocked":     blocked,
            "packets_dropped":     dropped,
            "packets_in_flight":   engine_stats.packets_in_flight,
            "packets_waiting":     engine_stats.packets_waiting,

            # Rate metrics
            "packets_per_second":  round(engine_stats.packets_per_second, 2),
            "bytes_per_second":    round(engine_stats.bytes_per_second, 2),
            "bytes_per_second_fmt": format_bytes(int(engine_stats.bytes_per_second)),
            "avg_delay_ms":        round(engine_stats.avg_delay_ms, 1),
            "total_bytes":         engine_stats.total_bytes,
            "total_bytes_fmt":     format_bytes(engine_stats.total_bytes),

            # Queue breakdown by status
            "by_status": queue_counts,

            # Queue breakdown by packet type
            "by_type": type_counts,

            # Simulation metadata
            "simulation_state":    self._state.name,
            "uptime_sec":          round(uptime_sec, 1),
            "uptime_fmt":          format_duration(uptime_sec),
            "tick_count":          engine_stats.tick_count,
            "queue_size":          self._queue.size(),
            "queue_capacity":      self._queue.capacity(),
            "timestamp":           unix_now(),
        }

    def get_packet_list(
        self,
        status_filter: Optional[str] = None,
        type_filter: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """
        Return a list of serialised Packet dicts for the REST API.

        Parameters
        ----------
        status_filter : str | None
            If provided, only return packets with this status name
            (e.g. "MOVING", "DELIVERED", "BLOCKED").
        type_filter : str | None
            If provided, only return packets with this type
            (e.g. "NORMAL", "SYN_FLOOD").
        limit : int
            Maximum number of packets to return.

        Returns
        -------
        List[dict]
            List of packet.to_dict() outputs.

        Raises
        ------
        ValueError
            If status_filter or type_filter values are invalid.
        """
        # Validate filters
        status_enum: Optional[PacketStatus] = None
        type_enum:   Optional[PacketType]   = None

        if status_filter is not None:
            try:
                status_enum = PacketStatus[status_filter.upper()]
            except KeyError:
                valid = [s.name for s in PacketStatus]
                raise ValueError(
                    f"Invalid status_filter '{status_filter}'. Valid: {valid}"
                )

        if type_filter is not None:
            type_enum = PacketType.from_string(type_filter)

        # Retrieve packets
        packets: List[Packet] = self._queue.get_all()

        # Apply filters
        if status_enum is not None:
            packets = [p for p in packets if p.status == status_enum]
        if type_enum is not None:
            packets = [p for p in packets if p.packet_type == type_enum]

        # Apply limit (most recently created first)
        packets = packets[-limit:]

        return [p.to_dict() for p in packets]

    def get_topology(self) -> Dict[str, Any]:
        """
        Return the serialised topology graph (nodes + links).

        Used by:
          - GET /api/simulation/topology
          - WebSocket 'topology_init' message

        Returns
        -------
        dict
            {"nodes": [...], "links": [...]}
        """
        return self._topology.to_dict()

    def get_state(self) -> str:
        """
        Return the current simulation state name as a string.

        Returns
        -------
        str
            One of "IDLE", "RUNNING", "PAUSED", "STOPPED".
        """
        return self._state.name

    def subscribe_to_events(
        self,
        event_type: str,
        handler: Callable[[SimulationEvent], None],
    ) -> str:
        """
        Register an external event handler.

        Called by Flask WebSocket broadcaster to receive live events.

        Parameters
        ----------
        event_type : str
            Case-insensitive EventType name (e.g. "PACKET_DELIVERED").
        handler : Callable[[SimulationEvent], None]

        Returns
        -------
        str
            Subscription ID for use with unsubscribe().

        Raises
        ------
        ValueError
            If event_type is not a valid EventType name.
        """
        try:
            et = EventType[event_type.upper()]
        except KeyError:
            valid = [e.name for e in EventType]
            raise ValueError(
                f"Invalid event_type '{event_type}'. Valid: {valid}"
            )
        return self._event_bus.subscribe(et, handler)

    def unsubscribe(self, subscription_id: str) -> bool:
        """
        Remove a subscription registered via subscribe_to_events().

        Parameters
        ----------
        subscription_id : str

        Returns
        -------
        bool
            True if removed, False if not found.
        """
        return self._event_bus.unsubscribe(subscription_id)

    def get_event_history(
        self,
        limit: int = 50,
        event_type: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """
        Return recent events from the EventBus history buffer.

        Parameters
        ----------
        limit : int
        event_type : str | None

        Returns
        -------
        List[dict]
        """
        et = None
        if event_type is not None:
            try:
                et = EventType[event_type.upper()]
            except KeyError:
                pass

        events = self._event_bus.get_event_history(limit=limit, event_type=et)
        return [e.to_dict() for e in events]

    def reset(self) -> None:
        """
        Completely reset the simulation.

        Stops all threads, clears the queue, resets all counters,
        and returns to IDLE state. The topology is preserved.

        After reset(), the instance can be reused with a fresh start_simulation().
        """
        logger.info("SimulationManager.reset() called.")

        # Stop threads if running
        if self._generator.is_running:
            self._generator.stop()
        if self._engine.is_running:
            self._engine.stop()

        # Clear queue
        cleared = self._queue.clear()
        logger.debug("Cleared %d packets from queue.", cleared)

        # Reset counters
        with self._counter_lock:
            self._counter_created   = 0
            self._counter_delivered = 0
            self._counter_blocked   = 0
            self._counter_dropped   = 0

        self._started_at = None

        # Clear event history
        self._event_bus.clear_history()

        with self._state_lock:
            self._state = SimulationState.IDLE

        logger.info("SimulationManager reset complete.")

    def get_current_frame(self) -> Dict[str, Any]:
        """
        Get the current animation frame for WebSocket push or HTTP polling.

        Delegates to AnimationEngine.get_current_frame().

        Returns
        -------
        dict
            {"frame_id": ..., "ts": ..., "packets": [...], "link_states": [...]}
        """
        return self._engine.get_current_frame()

    def get_generator_stats(self) -> Dict[str, Any]:
        """Return PacketGenerator statistics."""
        return self._generator.get_stats()

    # ── Private Helpers ───────────────────────────────────────────────────────

    @staticmethod
    def _validate_mode(mode: str) -> SimulationMode:
        """
        Convert a mode string to a SimulationMode enum value.

        Parameters
        ----------
        mode : str

        Returns
        -------
        SimulationMode

        Raises
        ------
        ValueError
            If mode is not a valid SimulationMode name.
        """
        return SimulationMode.from_string(mode)

    def __repr__(self) -> str:
        return (
            f"SimulationManager("
            f"state={self._state.name}, "
            f"queue={self._queue.size()}, "
            f"delivered={self._counter_delivered}, "
            f"blocked={self._counter_blocked})"
        )

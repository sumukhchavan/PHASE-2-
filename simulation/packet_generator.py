"""
packet_generator.py
────────────────────
Packet creation engine for the simulation module.

Responsibilities:
  - Define SimulationMode (10 packets, 50 packets, attack, continuous, etc.)
  - PacketFactory: static factory that builds fully-initialised Packet objects
  - PacketGenerator: manages a background thread that spawns packets
    according to the current mode and drops them into PacketQueue

The generator runs on its own daemon thread so it never blocks the caller.
Modes that have a fixed count (SEND_10, SEND_50, SEND_100, SEND_1000) spawn
their full count in one or more batches and then stop automatically.
Continuous and Attack modes run indefinitely until stop() is called.

Thread model:
  - Public methods (start, stop, pause, resume, set_mode) are called from
    the main/Flask thread.
  - _generation_loop() runs on _thread (daemon=True).
  - PacketQueue handles the cross-thread handoff safely.
"""

from __future__ import annotations

import logging
import random
import threading
import time
from enum import Enum
from typing import List, Optional

from simulation.config import (
    SimulationConfig,
    DEFAULT_CONFIG,
    ATTACK_PROTOCOLS,
    ATTACK_PORTS,
    ATTACK_SPEED_MULTIPLIER,
    MODE_SPEEDS,
)
from simulation.network_topology import NetworkTopology
from simulation.packet import Packet, PacketType, PacketProtocol, PacketStatus
from simulation.packet_queue import PacketQueue
from simulation.simulation_events import EventBus, EventType, SimulationEvent
from simulation.utils import unix_now

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# SimulationMode
# ──────────────────────────────────────────────────────────────────────────────

class SimulationMode(Enum):
    """
    Operating modes for the packet generator.

    Fixed-count modes (SEND_10, SEND_50, SEND_100, SEND_1000) spawn their
    total packet count and then stop automatically.

    Open-ended modes (CONTINUOUS, ATTACK) run until stop() is called.
    """

    SEND_10    = "SEND_10"
    SEND_50    = "SEND_50"
    SEND_100   = "SEND_100"
    SEND_1000  = "SEND_1000"
    CONTINUOUS = "CONTINUOUS"
    ATTACK     = "ATTACK"
    DEMO       = "DEMO"

    @classmethod
    def from_string(cls, value: str) -> "SimulationMode":
        """
        Parse a SimulationMode from a case-insensitive string.

        Raises
        ------
        ValueError
        """
        try:
            return cls(value.upper().strip())
        except ValueError:
            valid = [m.value for m in cls]
            raise ValueError(
                f"Unknown SimulationMode '{value}'. Valid values: {valid}"
            )

    def is_finite(self) -> bool:
        """Return True if this mode has a fixed packet count and self-terminates."""
        return self in {
            SimulationMode.SEND_10,
            SimulationMode.SEND_50,
            SimulationMode.SEND_100,
            SimulationMode.SEND_1000,
        }

    def total_packet_count(self) -> Optional[int]:
        """
        Return the total packets to spawn for finite modes.
        Returns None for open-ended modes.
        """
        mapping = {
            SimulationMode.SEND_10:   10,
            SimulationMode.SEND_50:   50,
            SimulationMode.SEND_100:  100,
            SimulationMode.SEND_1000: 1000,
        }
        return mapping.get(self)


# ──────────────────────────────────────────────────────────────────────────────
# PacketFactory
# ──────────────────────────────────────────────────────────────────────────────

class PacketFactory:
    """
    Static factory for creating fully-initialised Packet objects.

    All factory methods return a Packet with:
      - A unique packet_id
      - Correct path resolved from the topology
      - Correct color, speed, protocol, port, size
      - Status set to CREATED
      - Starting (x, y) position at the source node
    """

    @staticmethod
    def create_normal(
        source: str,
        destination: str,
        topology: NetworkTopology,
        config: SimulationConfig = DEFAULT_CONFIG,
    ) -> Packet:
        """
        Create a standard normal-traffic packet (legitimate user traffic).

        Parameters
        ----------
        source      : str  Source node ID (e.g. "host_a")
        destination : str  Destination node ID (e.g. "server")
        topology    : NetworkTopology
        config      : SimulationConfig

        Returns
        -------
        Packet
        """
        path = topology.resolve_path(source, destination)
        src_x, src_y = topology.get_node_position(source)

        return Packet(
            source       = source,
            destination  = destination,
            packet_type  = PacketType.NORMAL,
            protocol     = PacketProtocol.TCP,
            port         = 80,
            size_bytes   = config.default_packet_size_bytes,
            color        = config.packet_colors.get("MOVING", "#1976D2"),
            speed        = MODE_SPEEDS.get("SEND_10", 1.0),
            path         = path,
            current_edge_index = 0,
            progress     = 0.0,
            x            = src_x,
            y            = src_y,
            status       = PacketStatus.CREATED,
            confidence   = 0.0,
            created_at   = unix_now(),
        )

    @staticmethod
    def create_attack(
        source: str,
        destination: str,
        attack_type: PacketType,
        topology: NetworkTopology,
        config: SimulationConfig = DEFAULT_CONFIG,
        confidence: float = 0.97,
        speed_override: Optional[float] = None,
    ) -> Packet:
        """
        Create an attack-traffic packet with appropriate color and speed.

        Parameters
        ----------
        source       : str
        destination  : str
        attack_type  : PacketType  Must be SYN_FLOOD, UDP_FLOOD, ICMP_FLOOD, or ARP
        topology     : NetworkTopology
        config       : SimulationConfig
        confidence   : float  ML detection confidence (0.0–1.0)
        speed_override : float | None  Override the default attack speed

        Returns
        -------
        Packet

        Raises
        ------
        ValueError
            If attack_type is PacketType.NORMAL.
        """
        if not attack_type.is_attack():
            raise ValueError(
                f"create_attack() requires an attack PacketType, got {attack_type.value}. "
                f"Use create_normal() for normal traffic."
            )

        path      = topology.resolve_path(source, destination)
        src_x, src_y = topology.get_node_position(source)
        protocol  = ATTACK_PROTOCOLS.get(attack_type.value, "TCP")
        port      = ATTACK_PORTS.get(attack_type.value, 80)
        color     = config.attack_colors.get(attack_type.value, "#FF1744")
        speed     = speed_override if speed_override is not None else ATTACK_SPEED_MULTIPLIER

        return Packet(
            source       = source,
            destination  = destination,
            packet_type  = attack_type,
            protocol     = PacketProtocol.from_string(protocol),
            port         = port,
            size_bytes   = config.attack_packet_size_bytes,
            color        = color,
            speed        = speed,
            path         = path,
            current_edge_index = 0,
            progress     = 0.0,
            x            = src_x,
            y            = src_y,
            status       = PacketStatus.CREATED,
            confidence   = confidence,
            created_at   = unix_now(),
        )

    @staticmethod
    def create(
        source: str,
        destination: str,
        packet_type: PacketType,
        topology: NetworkTopology,
        config: SimulationConfig = DEFAULT_CONFIG,
        confidence: float = 0.0,
        speed_override: Optional[float] = None,
    ) -> Packet:
        """
        Universal factory method — delegates to create_normal or create_attack.

        Parameters
        ----------
        source, destination : str
        packet_type : PacketType
        topology    : NetworkTopology
        config      : SimulationConfig
        confidence  : float
        speed_override : float | None

        Returns
        -------
        Packet
        """
        if packet_type.is_attack():
            return PacketFactory.create_attack(
                source=source,
                destination=destination,
                attack_type=packet_type,
                topology=topology,
                config=config,
                confidence=confidence,
                speed_override=speed_override,
            )
        return PacketFactory.create_normal(
            source=source,
            destination=destination,
            topology=topology,
            config=config,
        )


# ──────────────────────────────────────────────────────────────────────────────
# PacketGenerator
# ──────────────────────────────────────────────────────────────────────────────

class PacketGenerator:
    """
    Background-thread packet spawner.

    Runs a loop on a daemon thread that:
      1. Determines how many packets to spawn based on mode
      2. Calls PacketFactory to create them
      3. Enqueues them into PacketQueue
      4. Emits PACKET_CREATED events
      5. Sleeps for the mode-specific interval

    The main thread controls the generator via:
      start(mode) / stop() / pause() / resume() / set_mode()

    Usage
    -----
    >>> gen = PacketGenerator(topology, queue, event_bus, config)
    >>> gen.start(SimulationMode.SEND_50)
    # 50 normal packets are created and queued
    # generator stops automatically (finite mode)

    >>> gen.start(SimulationMode.ATTACK)
    # attack packets spawn continuously at high rate
    >>> gen.stop()
    """

    def __init__(
        self,
        topology:  NetworkTopology,
        queue:     PacketQueue,
        event_bus: EventBus,
        config:    SimulationConfig = DEFAULT_CONFIG,
    ) -> None:
        self._topology  = topology
        self._queue     = queue
        self._event_bus = event_bus
        self._config    = config

        self._running: bool = False
        self._paused:  bool = False
        self._mode: SimulationMode = SimulationMode.SEND_10
        self._thread: Optional[threading.Thread] = None

        # Pause/resume synchronisation
        self._pause_event  = threading.Event()
        self._pause_event.set()   # Initially not paused (event is set = unblocked)
        self._stop_event   = threading.Event()

        # Statistics
        self._total_spawned: int = 0

        logger.debug("PacketGenerator initialised.")

    # ── Public Control API ────────────────────────────────────────────────────

    def start(self, mode: SimulationMode) -> bool:
        """
        Begin packet generation in the given mode.

        Starts a daemon background thread that spawns packets until
        the mode's quota is met (finite) or stop() is called (infinite).

        Parameters
        ----------
        mode : SimulationMode

        Returns
        -------
        bool
            True if started successfully, False if already running.
        """
        if self._running:
            logger.warning("PacketGenerator.start() called while already running.")
            return False

        self._mode = mode
        self._running = True
        self._paused  = False
        self._stop_event.clear()
        self._pause_event.set()

        self._thread = threading.Thread(
            target=self._generation_loop,
            name="PacketGenerator",
            daemon=True,
        )
        self._thread.start()
        logger.info("PacketGenerator started in %s mode.", mode.value)
        return True

    def stop(self) -> bool:
        """
        Signal the generation thread to stop and wait for it to exit.

        Returns
        -------
        bool
            True if stopped successfully, False if not running.
        """
        if not self._running:
            return False

        self._stop_event.set()
        self._pause_event.set()   # Unblock if paused
        self._running = False

        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

        logger.info("PacketGenerator stopped. Total spawned: %d", self._total_spawned)
        return True

    def pause(self) -> bool:
        """
        Pause packet generation without stopping the thread.

        Returns
        -------
        bool
            True if paused, False if not running.
        """
        if not self._running:
            return False
        self._paused = True
        self._pause_event.clear()   # Block the generation loop
        logger.info("PacketGenerator paused.")
        return True

    def resume(self) -> bool:
        """
        Resume packet generation after a pause.

        Returns
        -------
        bool
            True if resumed, False if not running.
        """
        if not self._running:
            return False
        self._paused = False
        self._pause_event.set()     # Unblock the generation loop
        logger.info("PacketGenerator resumed.")
        return True

    def set_mode(self, mode: SimulationMode) -> None:
        """
        Change the simulation mode on the fly.

        If the generator is running in an open-ended mode (CONTINUOUS/ATTACK),
        this switches behaviour immediately on the next spawn cycle.
        For finite modes, the new mode takes effect on the next start() call.

        Parameters
        ----------
        mode : SimulationMode
        """
        self._mode = mode
        logger.info("PacketGenerator mode changed to %s.", mode.value)

    # ── Properties ────────────────────────────────────────────────────────────

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def is_paused(self) -> bool:
        return self._paused

    @property
    def current_mode(self) -> SimulationMode:
        return self._mode

    @property
    def total_spawned(self) -> int:
        return self._total_spawned

    # ── Internal Loop ─────────────────────────────────────────────────────────

    def _generation_loop(self) -> None:
        """
        Background thread body.

        For finite modes: spawns the total count in batches of 25 (to avoid
        a single massive enqueue stall), then exits.
        For infinite modes: spawns batches on each cycle until stop() is signalled.
        """
        logger.debug("PacketGenerator thread started (mode=%s).", self._mode.value)

        try:
            if self._mode.is_finite():
                self._run_finite_mode()
            elif self._mode == SimulationMode.CONTINUOUS:
                self._run_continuous_mode()
            elif self._mode == SimulationMode.ATTACK:
                self._run_attack_mode()
            elif self._mode == SimulationMode.DEMO:
                self._run_demo_mode()
        except Exception as exc:
            logger.error(
                "PacketGenerator thread crashed: %s", exc, exc_info=True
            )
        finally:
            self._running = False
            logger.debug("PacketGenerator thread exited.")

    def _run_finite_mode(self) -> None:
        """Spawn a fixed total count of normal packets then stop."""
        total = self._mode.total_packet_count()
        if total is None:
            return

        batch_size = min(25, total)
        remaining  = total

        while remaining > 0 and not self._stop_event.is_set():
            self._pause_event.wait()   # Block if paused
            if self._stop_event.is_set():
                break

            count = min(batch_size, remaining)
            self._spawn_normal_batch(count)
            remaining -= count

            # Brief sleep between batches to avoid queue congestion
            if remaining > 0:
                self._stop_event.wait(timeout=0.05)

        logger.info("Finite mode %s complete. Spawned %d packets.", self._mode.value, total - remaining + (total - remaining))

    def _run_continuous_mode(self) -> None:
        """Spawn small batches of normal packets at a steady rate."""
        while not self._stop_event.is_set():
            self._pause_event.wait()
            if self._stop_event.is_set():
                break

            self._spawn_normal_batch(self._config.continuous_spawn_count)
            self._stop_event.wait(timeout=self._config.continuous_spawn_interval_sec)

    def _run_attack_mode(self) -> None:
        """Spawn large batches of SYN_FLOOD packets at high rate."""
        while not self._stop_event.is_set():
            self._pause_event.wait()
            if self._stop_event.is_set():
                break

            self._spawn_attack_batch(
                count=self._config.attack_spawn_count,
                attack_type=PacketType.SYN_FLOOD,
            )
            self._stop_event.wait(timeout=self._config.attack_spawn_interval_sec)

    def _run_demo_mode(self) -> None:
        """
        Scripted demo sequence for viva presentations:
          Phase 1 (5s):  Normal traffic — 5 packets every 1s
          Phase 2 (3s):  Ramp-up — 20 packets every 0.5s (mixed)
          Phase 3 (10s): Full attack — 50 SYN_FLOOD packets every 0.2s
          Phase 4 (5s):  Normal traffic resumes after mitigation
        """
        phases = [
            # (duration_sec, spawn_count, packet_type, interval_sec)
            (5.0,  5,  PacketType.NORMAL,    1.0),
            (3.0,  20, PacketType.NORMAL,    0.5),
            (10.0, 50, PacketType.SYN_FLOOD, 0.2),
            (5.0,  5,  PacketType.NORMAL,    1.0),
        ]

        for duration, count, ptype, interval in phases:
            if self._stop_event.is_set():
                break

            phase_end = unix_now() + duration
            while unix_now() < phase_end and not self._stop_event.is_set():
                self._pause_event.wait()
                if self._stop_event.is_set():
                    break

                if ptype.is_attack():
                    self._spawn_attack_batch(count, ptype)
                else:
                    self._spawn_normal_batch(count)

                self._stop_event.wait(timeout=interval)

    # ── Spawn Helpers ─────────────────────────────────────────────────────────

    def _spawn_normal_batch(self, count: int) -> None:
        """Create and enqueue `count` normal-traffic packets."""
        sources = self._config.default_source_nodes
        destination = self._config.default_destination_node

        for _ in range(count):
            if self._stop_event.is_set():
                break
            source = random.choice(sources)
            packet = PacketFactory.create_normal(
                source=source,
                destination=destination,
                topology=self._topology,
                config=self._config,
            )
            self._enqueue_and_emit(packet)

    def _spawn_attack_batch(
        self,
        count: int,
        attack_type: PacketType = PacketType.SYN_FLOOD,
    ) -> None:
        """Create and enqueue `count` attack packets."""
        source      = self._config.attack_source_node
        destination = self._config.default_destination_node

        for _ in range(count):
            if self._stop_event.is_set():
                break
            packet = PacketFactory.create_attack(
                source=source,
                destination=destination,
                attack_type=attack_type,
                topology=self._topology,
                config=self._config,
                confidence=round(random.uniform(0.92, 0.99), 4),
            )
            self._enqueue_and_emit(packet)

    def _enqueue_and_emit(self, packet: Packet) -> None:
        """Enqueue a packet and fire the PACKET_CREATED event."""
        if self._queue.enqueue(packet):
            self._total_spawned += 1
            self._event_bus.emit(SimulationEvent(
                event_type = EventType.PACKET_CREATED,
                packet_id  = packet.packet_id,
                node_id    = packet.source,
                data       = {
                    "packet_type": packet.packet_type.value,
                    "source":      packet.source,
                    "destination": packet.destination,
                    "confidence":  packet.confidence,
                },
            ))
            if self._config.log_packet_events:
                logger.debug(
                    "Spawned %s packet %s: %s → %s",
                    packet.packet_type.value,
                    packet.packet_id,
                    packet.source,
                    packet.destination,
                )

    # ── Diagnostics ───────────────────────────────────────────────────────────

    def get_stats(self) -> dict:
        """Return a snapshot of generator statistics."""
        return {
            "running":       self._running,
            "paused":        self._paused,
            "mode":          self._mode.value,
            "total_spawned": self._total_spawned,
        }

    def __repr__(self) -> str:
        return (
            f"PacketGenerator("
            f"mode={self._mode.value}, "
            f"running={self._running}, "
            f"spawned={self._total_spawned})"
        )

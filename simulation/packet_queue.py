"""
packet_queue.py
───────────────
Thread-safe storage container for all Packet objects in the simulation.

This is the central shared data structure. Two threads access it concurrently:
  - PacketGenerator thread  → writes (enqueue)
  - AnimationEngine thread  → reads and updates (get_active, update_packet)

All public methods acquire an RLock before accessing internal state.
RLock (re-entrant lock) allows the same thread to acquire the lock multiple
times without deadlocking — important since some public methods call others.

Internal storage uses a plain Python list (not collections.deque) because:
  - We need O(1) lookup by packet_id (via a parallel dict index)
  - We need filtered iteration (get_by_status, get_active)
  - We need in-place mutation (update_packet)
  - deque's O(n) item access would negate its append benefits

The parallel dict (_index) maintains a packet_id → list position mapping
for O(1) get_by_id and update_packet operations.
"""

from __future__ import annotations

import logging
import threading
from typing import Dict, List, Optional

from simulation.packet import Packet, PacketStatus, PacketType
from simulation.utils import unix_now

logger = logging.getLogger(__name__)


class PacketQueue:
    """
    Thread-safe store for all Packet objects in the simulation.

    Responsibilities:
      - Accept new packets from PacketGenerator (enqueue)
      - Provide active packets to AnimationEngine (get_active)
      - Accept position/status updates from AnimationEngine (update_packet)
      - Evict stale completed packets to bound memory usage (evict_completed)
      - Provide statistical counts for the statistics API (count_by_status)

    Usage
    -----
    >>> queue = PacketQueue(max_size=500)
    >>> queue.enqueue(packet)
    >>> active = queue.get_active()
    >>> queue.update_packet(modified_packet)
    >>> removed = queue.evict_completed(ttl_seconds=3.0)
    """

    def __init__(self, max_size: int = 1000) -> None:
        """
        Initialise an empty PacketQueue.

        Parameters
        ----------
        max_size : int
            Maximum number of Packet objects allowed at any time.
            When full, enqueue() returns False and logs a warning.
        """
        self._max_size: int = max_size
        self._packets: List[Packet] = []
        self._index: Dict[str, int] = {}   # packet_id → index in _packets
        self._lock: threading.RLock = threading.RLock()
        logger.debug("PacketQueue created (max_size=%d)", max_size)

    # ── Write Operations ──────────────────────────────────────────────────────

    def enqueue(self, packet: Packet) -> bool:
        """
        Add a Packet to the queue.

        If the queue is at capacity, the packet is rejected and False is returned.
        The caller (PacketGenerator) is responsible for deciding whether to retry.

        Parameters
        ----------
        packet : Packet
            The packet to enqueue. Must have a unique packet_id.

        Returns
        -------
        bool
            True if enqueued successfully, False if queue is full or
            packet_id already exists.
        """
        with self._lock:
            if len(self._packets) >= self._max_size:
                logger.warning(
                    "PacketQueue full (%d/%d). Dropping packet %s.",
                    len(self._packets), self._max_size, packet.packet_id
                )
                return False

            if packet.packet_id in self._index:
                logger.warning(
                    "Duplicate packet_id '%s'. Skipping enqueue.",
                    packet.packet_id
                )
                return False

            self._index[packet.packet_id] = len(self._packets)
            self._packets.append(packet)
            logger.debug("Enqueued packet %s (%s)", packet.packet_id, packet.packet_type.value)
            return True

    def update_packet(self, packet: Packet) -> bool:
        """
        Replace an existing packet in the queue with the updated version.

        Called by AnimationEngine after advancing a packet's position or status.
        Uses the _index dict for O(1) replacement.

        Parameters
        ----------
        packet : Packet
            The modified packet. Must have a packet_id that already exists.

        Returns
        -------
        bool
            True if updated, False if packet_id not found.
        """
        with self._lock:
            idx = self._index.get(packet.packet_id)
            if idx is None:
                logger.debug(
                    "update_packet: packet_id '%s' not found.", packet.packet_id
                )
                return False
            self._packets[idx] = packet
            return True

    def clear(self) -> int:
        """
        Remove all packets from the queue and reset the index.

        Returns
        -------
        int
            Number of packets that were cleared.
        """
        with self._lock:
            count = len(self._packets)
            self._packets.clear()
            self._index.clear()
            logger.info("PacketQueue cleared (%d packets removed).", count)
            return count

    # ── Eviction ─────────────────────────────────────────────────────────────

    def evict_completed(self, ttl_seconds: float = 3.0) -> int:
        """
        Remove packets that have been in a terminal state longer than ttl_seconds.

        Terminal states: DELIVERED, BLOCKED, DROPPED, COMPLETED.
        This bounds queue memory: without eviction, completed packets accumulate
        indefinitely and the list grows without bound.

        Called by AnimationEngine at the start of each tick.

        Parameters
        ----------
        ttl_seconds : float
            Packets completed more than this many seconds ago will be removed.

        Returns
        -------
        int
            Number of packets evicted.
        """
        now = unix_now()
        cutoff = now - ttl_seconds

        with self._lock:
            survivors: List[Packet] = []
            evicted_count = 0

            for packet in self._packets:
                should_evict = (
                    packet.is_terminal()
                    and packet.completed_at is not None
                    and packet.completed_at < cutoff
                )
                if not should_evict:
                    survivors.append(packet)
                else:
                    evicted_count += 1

            if evicted_count > 0:
                # Rebuild packet list and index from survivors
                self._packets = survivors
                self._index = {
                    p.packet_id: i for i, p in enumerate(self._packets)
                }
                logger.debug("Evicted %d completed packets.", evicted_count)

            return evicted_count

    # ── Read Operations ───────────────────────────────────────────────────────

    def get_active(self) -> List[Packet]:
        """
        Return a snapshot list of all packets not yet in a terminal state.

        This is the hot read path — called by AnimationEngine every 50ms.
        Returns a shallow copy so AnimationEngine can iterate without
        holding the lock for the full tick duration.

        Returns
        -------
        List[Packet]
            All packets with status in {CREATED, QUEUED, MOVING,
            AT_SWITCH, AT_CONTROLLER, FORWARDED}.
        """
        with self._lock:
            return [p for p in self._packets if p.is_active()]

    def get_all(self) -> List[Packet]:
        """
        Return a snapshot of ALL packets (active + terminal).

        Used by SimulationManager.get_packet_list() for the REST API.
        Returns a shallow copy.

        Returns
        -------
        List[Packet]
        """
        with self._lock:
            return list(self._packets)

    def get_by_id(self, packet_id: str) -> Optional[Packet]:
        """
        Retrieve a specific packet by its ID in O(1) time.

        Parameters
        ----------
        packet_id : str

        Returns
        -------
        Packet | None
            The packet if found, None otherwise.
        """
        with self._lock:
            idx = self._index.get(packet_id)
            if idx is None:
                return None
            return self._packets[idx]

    def get_by_status(self, status: PacketStatus) -> List[Packet]:
        """
        Return all packets currently in a specific status.

        Parameters
        ----------
        status : PacketStatus

        Returns
        -------
        List[Packet]
        """
        with self._lock:
            return [p for p in self._packets if p.status == status]

    def get_by_type(self, packet_type: PacketType) -> List[Packet]:
        """
        Return all packets of a specific type.

        Parameters
        ----------
        packet_type : PacketType

        Returns
        -------
        List[Packet]
        """
        with self._lock:
            return [p for p in self._packets if p.packet_type == packet_type]

    # ── Statistical Aggregates ────────────────────────────────────────────────

    def count_by_status(self) -> Dict[str, int]:
        """
        Return packet counts grouped by status name.

        Returns
        -------
        Dict[str, int]
            e.g. {"CREATED": 0, "QUEUED": 5, "MOVING": 20, "DELIVERED": 12, ...}
        """
        counts: Dict[str, int] = {status.name: 0 for status in PacketStatus}
        with self._lock:
            for packet in self._packets:
                counts[packet.status.name] += 1
        return counts

    def count_by_type(self) -> Dict[str, int]:
        """
        Return packet counts grouped by type name.

        Returns
        -------
        Dict[str, int]
            e.g. {"NORMAL": 40, "SYN_FLOOD": 94, "UDP_FLOOD": 0, ...}
        """
        counts: Dict[str, int] = {pt.value: 0 for pt in PacketType}
        with self._lock:
            for packet in self._packets:
                counts[packet.packet_type.value] += 1
        return counts

    def count_active(self) -> int:
        """Return the number of packets not yet in a terminal state."""
        with self._lock:
            return sum(1 for p in self._packets if p.is_active())

    def count_terminal(self) -> int:
        """Return the number of packets in a terminal state."""
        with self._lock:
            return sum(1 for p in self._packets if p.is_terminal())

    # ── Capacity ──────────────────────────────────────────────────────────────

    def size(self) -> int:
        """Return the total number of packets currently in the queue."""
        with self._lock:
            return len(self._packets)

    def is_full(self) -> bool:
        """Return True if the queue has reached max_size."""
        with self._lock:
            return len(self._packets) >= self._max_size

    def is_empty(self) -> bool:
        """Return True if the queue contains no packets."""
        with self._lock:
            return len(self._packets) == 0

    def capacity(self) -> int:
        """Return the maximum number of packets this queue can hold."""
        return self._max_size

    def available_slots(self) -> int:
        """Return how many more packets can be enqueued before the queue is full."""
        with self._lock:
            return self._max_size - len(self._packets)

    def __len__(self) -> int:
        return self.size()

    def __repr__(self) -> str:
        return (
            f"PacketQueue("
            f"size={self.size()}/{self._max_size}, "
            f"active={self.count_active()}, "
            f"terminal={self.count_terminal()})"
        )

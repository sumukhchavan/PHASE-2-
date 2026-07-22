"""
simulation_events.py
────────────────────
Lightweight publish-subscribe event bus for the simulation module.

This is the primary decoupling mechanism. Components never call each other
directly — they only emit and subscribe to events. This means:

  - AnimationEngine fires PACKET_DELIVERED without knowing SimulationManager exists.
  - SimulationManager receives the event and updates counters without knowing
    how AnimationEngine works internally.
  - External code (Flask API, tests) can subscribe to any event without
    modifying any simulation internals.

Classes:
  EventType       — Enum of all simulation events
  SimulationEvent — Immutable value object carrying event payload
  EventBus        — Thread-safe pub-sub dispatcher

Thread safety:
  EventBus.emit() may be called from the AnimationEngine tick thread.
  Handlers (subscribers) must be safe to call from that thread.
  The subscriber dictionary itself is protected by a threading.RLock.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from collections import deque
from enum import Enum, auto
from typing import Any, Callable, Deque, Dict, List, Optional

from simulation.utils import generate_subscription_id, unix_now

logger = logging.getLogger(__name__)


# ──────────────────────────────────────────────────────────────────────────────
# EventType
# ──────────────────────────────────────────────────────────────────────────────

class EventType(Enum):
    """All event types the simulation can emit."""

    # ── Packet Lifecycle ──────────────────────────────────────────────────────
    PACKET_CREATED      = auto()   # Packet constructed by PacketFactory
    PACKET_QUEUED       = auto()   # Packet placed in PacketQueue
    PACKET_STARTED      = auto()   # Packet begins moving (first tick)
    PACKET_AT_SWITCH    = auto()   # Packet arrived at an OpenFlow switch
    PACKET_AT_CONTROLLER= auto()   # Packet arrived at the Ryu controller node
    PACKET_FORWARDED    = auto()   # Switch forwarded the packet onward
    PACKET_DELIVERED    = auto()   # Packet reached its destination — success
    PACKET_BLOCKED      = auto()   # Packet stopped (attack traffic blocked)
    PACKET_DROPPED      = auto()   # Packet discarded (congestion / error)
    PACKET_COMPLETED    = auto()   # Packet TTL expired; removed from queue

    # ── Simulation Lifecycle ──────────────────────────────────────────────────
    SIMULATION_STARTED  = auto()   # start_simulation() called successfully
    SIMULATION_STOPPED  = auto()   # stop_simulation() called
    SIMULATION_PAUSED   = auto()   # pause_simulation() called
    SIMULATION_RESUMED  = auto()   # resume_simulation() called

    def display_name(self) -> str:
        """Return a human-readable label for this event type."""
        return self.name.replace("_", " ").title()


# ──────────────────────────────────────────────────────────────────────────────
# SimulationEvent
# ──────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class SimulationEvent:
    """
    Immutable value object representing a single simulation event.

    Frozen so it cannot be modified after creation — events are facts,
    not mutable state.

    Parameters
    ----------
    event_type  : EventType
        What happened.
    timestamp   : float
        Unix timestamp of when the event occurred.
    packet_id   : str | None
        The ID of the affected packet (None for simulation-level events).
    node_id     : str | None
        The topology node where the event occurred (None if not applicable).
    data        : dict
        Any additional payload (packet type, confidence, etc.).
    """

    event_type: EventType
    timestamp:  float             = field(default_factory=unix_now)
    packet_id:  Optional[str]     = None
    node_id:    Optional[str]     = None
    data:       Dict[str, Any]    = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Serialise this event to a JSON-safe dictionary."""
        return {
            "event_type": self.event_type.name,
            "timestamp":  self.timestamp,
            "packet_id":  self.packet_id,
            "node_id":    self.node_id,
            "data":       self.data,
        }

    def __repr__(self) -> str:
        parts = [self.event_type.name]
        if self.packet_id:
            parts.append(f"packet={self.packet_id}")
        if self.node_id:
            parts.append(f"node={self.node_id}")
        return f"SimulationEvent({', '.join(parts)})"


# ──────────────────────────────────────────────────────────────────────────────
# EventBus
# ──────────────────────────────────────────────────────────────────────────────

class EventBus:
    """
    Thread-safe publish-subscribe event dispatcher.

    Usage
    -----
    >>> bus = EventBus()

    # Subscribe to an event
    >>> def on_delivered(event: SimulationEvent) -> None:
    ...     print(f"Delivered: {event.packet_id}")
    >>> sub_id = bus.subscribe(EventType.PACKET_DELIVERED, on_delivered)

    # Emit an event (typically called by AnimationEngine)
    >>> event = SimulationEvent(EventType.PACKET_DELIVERED, packet_id="abc123")
    >>> bus.emit(event)

    # Unsubscribe when done
    >>> bus.unsubscribe(sub_id)
    """

    # Maximum events to keep in the history ring buffer
    _HISTORY_MAXLEN: int = 500

    def __init__(self) -> None:
        # Maps EventType → {subscription_id: handler_callable}
        self._subscribers: Dict[EventType, Dict[str, Callable]] = {
            et: {} for et in EventType
        }
        self._lock = threading.RLock()

        # Circular buffer of recent events for get_event_history()
        self._history: Deque[SimulationEvent] = deque(maxlen=self._HISTORY_MAXLEN)

        logger.debug("EventBus initialised with %d event types.", len(EventType))

    # ── Subscribe / Unsubscribe ───────────────────────────────────────────

    def subscribe(
        self,
        event_type: EventType,
        handler: Callable[[SimulationEvent], None],
    ) -> str:
        """
        Register a handler function for a specific event type.

        The handler is called synchronously from the thread that calls emit().
        Handlers must be fast (< 1ms) to avoid blocking the animation tick.

        Parameters
        ----------
        event_type : EventType
            The event to subscribe to.
        handler : Callable[[SimulationEvent], None]
            Function called with the SimulationEvent when it fires.

        Returns
        -------
        str
            A subscription ID token. Store this to call unsubscribe() later.

        Raises
        ------
        TypeError
            If handler is not callable.
        """
        if not callable(handler):
            raise TypeError(
                f"handler must be callable, got {type(handler).__name__}"
            )

        subscription_id = generate_subscription_id()

        with self._lock:
            self._subscribers[event_type][subscription_id] = handler

        logger.debug(
            "EventBus: subscribed to %s (id=%s)",
            event_type.name, subscription_id[:8]
        )
        return subscription_id

    def unsubscribe(self, subscription_id: str) -> bool:
        """
        Remove a previously registered subscription.

        Parameters
        ----------
        subscription_id : str
            The token returned by subscribe().

        Returns
        -------
        bool
            True if the subscription was found and removed, False if not found.
        """
        with self._lock:
            for handlers in self._subscribers.values():
                if subscription_id in handlers:
                    del handlers[subscription_id]
                    logger.debug(
                        "EventBus: unsubscribed id=%s", subscription_id[:8]
                    )
                    return True
        logger.warning(
            "EventBus.unsubscribe: id=%s not found.", subscription_id[:8]
        )
        return False

    def subscribe_many(
        self,
        event_types: List[EventType],
        handler: Callable[[SimulationEvent], None],
    ) -> List[str]:
        """
        Subscribe the same handler to multiple event types at once.

        Parameters
        ----------
        event_types : List[EventType]
        handler     : Callable

        Returns
        -------
        List[str]
            List of subscription IDs (one per event type).
        """
        return [self.subscribe(et, handler) for et in event_types]

    # ── Emit ─────────────────────────────────────────────────────────────

    def emit(self, event: SimulationEvent) -> None:
        """
        Fire an event, calling all registered handlers synchronously.

        This is the hot path — called every tick by AnimationEngine.
        Handler exceptions are caught and logged to prevent one bad handler
        from breaking the animation loop.

        Parameters
        ----------
        event : SimulationEvent
            The event to dispatch.
        """
        # Snapshot handlers under lock to avoid holding lock during handler calls
        with self._lock:
            handlers = dict(self._subscribers.get(event.event_type, {}))
            self._history.append(event)

        for sub_id, handler in handlers.items():
            try:
                handler(event)
            except Exception as exc:
                logger.error(
                    "EventBus: handler error for %s (sub=%s): %s",
                    event.event_type.name, sub_id[:8], exc,
                    exc_info=True,
                )

    # ── History ───────────────────────────────────────────────────────────

    def get_event_history(
        self,
        limit: int = 50,
        event_type: Optional[EventType] = None,
    ) -> List[SimulationEvent]:
        """
        Return recent events from the history ring buffer.

        Parameters
        ----------
        limit : int
            Maximum number of events to return (most recent first).
        event_type : EventType | None
            If provided, filter to only this event type.

        Returns
        -------
        List[SimulationEvent]
            Most recent events, up to limit, most recent first.
        """
        with self._lock:
            history = list(self._history)

        if event_type is not None:
            history = [e for e in history if e.event_type == event_type]

        # Return most recent first, limited to `limit`
        return history[-limit:][::-1]

    def clear_history(self) -> None:
        """Clear the event history buffer."""
        with self._lock:
            self._history.clear()

    def get_subscriber_count(self, event_type: Optional[EventType] = None) -> int:
        """
        Return the total number of active subscriptions.

        Parameters
        ----------
        event_type : EventType | None
            If provided, count only subscriptions for this event type.
        """
        with self._lock:
            if event_type is not None:
                return len(self._subscribers.get(event_type, {}))
            return sum(len(h) for h in self._subscribers.values())

    def clear_all_subscriptions(self) -> None:
        """Remove all subscriptions. Useful for teardown in tests."""
        with self._lock:
            for et in EventType:
                self._subscribers[et].clear()
        logger.debug("EventBus: all subscriptions cleared.")

    def __repr__(self) -> str:
        return (
            f"EventBus("
            f"subscribers={self.get_subscriber_count()}, "
            f"history={len(self._history)})"
        )

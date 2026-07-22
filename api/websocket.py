"""
api/websocket.py
────────────────
API WebSocket broadcaster using Flask-SocketIO.

This module is the real-time bridge between the simulation's EventBus
and all connected API WebSocket clients (mobile apps, desktop clients,
future integrations).

Architecture
------------
  SimulationManager._event_bus  (existing, untouched EventBus)
            │
            │ subscribe (non-intrusive)
            ▼
  APISocketBroadcaster
            │
            │ socketio.emit()
            ▼
  Connected WebSocket Clients
  (ws://localhost:5001)

WebSocket Events Broadcast (server → client)
--------------------------------------------
  packet_created        — new packet entered the simulation
  packet_started        — packet began moving (first tick)
  packet_at_switch      — packet arrived at an OpenFlow switch
  packet_at_controller  — packet arrived at the controller node
  packet_forwarded      — switch forwarded packet onward
  packet_delivered      — packet reached its destination
  packet_blocked        — attack packet was blocked
  packet_dropped        — packet discarded (congestion/TTL)
  prediction_updated    — new prediction record (from blocked event)
  alert_triggered       — DDoS alert (from blocked event)
  statistics_updated    — statistics push (every 1 second)
  simulation_started    — simulation lifecycle event
  simulation_stopped    — simulation lifecycle event
  simulation_paused     — simulation lifecycle event
  simulation_resumed    — simulation lifecycle event
  frame_update          — animation frame (every 100ms, if packets in flight)

WebSocket Events Received (client → server)
-------------------------------------------
  connect               — sends full initial state to new client
  disconnect            — logs disconnection
  ping                  — client keepalive, returns pong

Shared Stores
-------------
This module writes to:
  - api.prediction_api._prediction_history  (via record_prediction())
  - api.logs_api._all_logs / _all_alerts    (via append_log / append_alert)

Design Decisions
----------------
- All event handlers run as thread-safe callbacks on the EventBus thread.
  They must be fast (< 1ms) — only queue the emit, never block.
- Background broadcaster threads use daemon=True so they don't prevent
  process shutdown.
- socketio.emit() calls are wrapped in try/except to prevent one bad
  client from crashing the broadcaster.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from flask_socketio import SocketIO, emit

if TYPE_CHECKING:
    from simulation.simulation_manager import SimulationManager
    from simulation.simulation_events import SimulationEvent

logger = logging.getLogger("api.websocket")


class APISocketBroadcaster:
    """
    Subscribes to the simulation's EventBus and re-emits all events
    over SocketIO to connected API clients.

    This class is instantiated once by api/app.py and lives for the
    lifetime of the server process.

    Parameters
    ----------
    socketio : SocketIO
        The Flask-SocketIO instance.
    sim : SimulationManager
        The shared simulation manager (existing module, not modified).
    cfg : module
        api.config module reference.
    """

    def __init__(self, socketio: SocketIO, sim: "SimulationManager", cfg) -> None:
        self._sio  = socketio
        self._sim  = sim
        self._cfg  = cfg

        self._sub_ids: List[str] = []
        self._running  = False
        self._lock     = threading.Lock()

        # Import shared stores (lazy to avoid circular imports at module load)
        self._record_prediction = None
        self._append_log        = None
        self._append_alert      = None

        logger.info("APISocketBroadcaster created.")

    # ── Startup ───────────────────────────────────────────────────────────────

    def start(self) -> None:
        """
        Subscribe to all EventBus events and start broadcaster threads.

        Called once by api/app.py after SocketIO is created.
        """
        # Lazy import of shared stores (avoids circular import at module level)
        from api.prediction_api import record_prediction
        from api.logs_api import append_log, append_alert

        self._record_prediction = record_prediction
        self._append_log        = append_log
        self._append_alert      = append_alert

        self._subscribe_to_events()
        self._start_broadcaster_threads()
        self._running = True
        logger.info("APISocketBroadcaster started.")

    def stop(self) -> None:
        """Unsubscribe from events and stop broadcaster threads."""
        self._running = False
        for sub_id in self._sub_ids:
            try:
                self._sim.unsubscribe(sub_id)
            except Exception:
                pass
        self._sub_ids.clear()
        logger.info("APISocketBroadcaster stopped.")

    # ── Event Subscriptions ───────────────────────────────────────────────────

    def _subscribe_to_events(self) -> None:
        """Register handlers for all simulation EventTypes."""
        from simulation.simulation_events import EventType

        EVENT_HANDLERS = {
            EventType.PACKET_CREATED:        self._on_packet_created,
            EventType.PACKET_STARTED:        self._on_packet_started,
            EventType.PACKET_AT_SWITCH:      self._on_packet_at_switch,
            EventType.PACKET_AT_CONTROLLER:  self._on_packet_at_controller,
            EventType.PACKET_FORWARDED:      self._on_packet_forwarded,
            EventType.PACKET_DELIVERED:      self._on_packet_delivered,
            EventType.PACKET_BLOCKED:        self._on_packet_blocked,
            EventType.PACKET_DROPPED:        self._on_packet_dropped,
            EventType.SIMULATION_STARTED:    self._on_sim_started,
            EventType.SIMULATION_STOPPED:    self._on_sim_stopped,
            EventType.SIMULATION_PAUSED:     self._on_sim_paused,
            EventType.SIMULATION_RESUMED:    self._on_sim_resumed,
        }

        for event_type, handler in EVENT_HANDLERS.items():
            try:
                sub_id = self._sim._event_bus.subscribe(event_type, handler)
                self._sub_ids.append(sub_id)
            except Exception as exc:
                logger.error(
                    "Failed to subscribe to %s: %s", event_type.name, exc
                )

        logger.info(
            "APISocketBroadcaster subscribed to %d event types.",
            len(self._sub_ids)
        )

    # ── Packet Event Handlers ─────────────────────────────────────────────────

    def _on_packet_created(self, event: "SimulationEvent") -> None:
        payload = {
            "event":       "packet_created",
            "packet_id":   event.packet_id,
            "packet_type": event.data.get("packet_type", "NORMAL"),
            "source":      event.data.get("source"),
            "destination": event.data.get("destination"),
            "confidence":  event.data.get("confidence", 0.0),
            "timestamp":   event.timestamp,
        }
        self._emit("packet_created", payload)
        self._append_log(
            "INFO",
            f"Packet {(event.packet_id or '')[:8]} created "
            f"[{event.data.get('packet_type','?')}] "
            f"{event.data.get('source','?')} → {event.data.get('destination','?')}",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )

    def _on_packet_started(self, event: "SimulationEvent") -> None:
        self._emit("packet_started", {
            "event":     "packet_started",
            "packet_id": event.packet_id,
            "node_id":   event.node_id,
            "timestamp": event.timestamp,
        })

    def _on_packet_at_switch(self, event: "SimulationEvent") -> None:
        self._emit("packet_at_switch", {
            "event":     "packet_at_switch",
            "packet_id": event.packet_id,
            "node_id":   event.node_id,
            "timestamp": event.timestamp,
        })

    def _on_packet_at_controller(self, event: "SimulationEvent") -> None:
        confidence = event.data.get("confidence", 0.0)
        ptype      = event.data.get("packet_type", "NORMAL")

        self._emit("packet_at_controller", {
            "event":       "packet_at_controller",
            "packet_id":   event.packet_id,
            "node_id":     event.node_id,
            "confidence":  confidence,
            "packet_type": ptype,
            "timestamp":   event.timestamp,
        })

        # Record as a prediction entry (normal traffic passing through controller)
        if confidence > 0:
            label = "DDoS" if ptype not in ("NORMAL", "ARP") else "Normal"
            self._record_prediction(
                label       = label,
                confidence  = confidence,
                packet_id   = event.packet_id,
                packet_type = ptype,
                node_id     = event.node_id,
            )
            self._emit("prediction_updated", {
                "event":       "prediction_updated",
                "label":       label,
                "confidence":  confidence,
                "packet_id":   event.packet_id,
                "packet_type": ptype,
                "timestamp":   event.timestamp,
            })

    def _on_packet_forwarded(self, event: "SimulationEvent") -> None:
        self._emit("packet_forwarded", {
            "event":     "packet_forwarded",
            "packet_id": event.packet_id,
            "node_id":   event.node_id,
            "timestamp": event.timestamp,
        })

    def _on_packet_delivered(self, event: "SimulationEvent") -> None:
        self._emit("packet_delivered", {
            "event":       "packet_delivered",
            "packet_id":   event.packet_id,
            "node_id":     event.node_id,
            "lifetime_ms": event.data.get("lifetime_ms", 0),
            "packet_type": event.data.get("packet_type", "NORMAL"),
            "timestamp":   event.timestamp,
        })
        self._append_log(
            "SUCCESS",
            f"Packet {(event.packet_id or '')[:8]} DELIVERED "
            f"in {event.data.get('lifetime_ms', 0):.1f}ms",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )

    def _on_packet_blocked(self, event: "SimulationEvent") -> None:
        src_ip     = event.data.get("src_ip", "unknown")
        confidence = event.data.get("confidence", 0.0)
        ptype      = event.data.get("packet_type", "ATTACK")

        # 1. Broadcast the block event
        self._emit("packet_blocked", {
            "event":       "packet_blocked",
            "packet_id":   event.packet_id,
            "node_id":     event.node_id,
            "src_ip":      src_ip,
            "confidence":  confidence,
            "packet_type": ptype,
            "timestamp":   event.timestamp,
        })

        # 2. Record as a DDoS prediction
        self._record_prediction(
            label       = "DDoS",
            confidence  = confidence,
            packet_id   = event.packet_id,
            packet_type = ptype,
            node_id     = event.node_id,
        )

        # 3. Emit a prediction_updated event
        self._emit("prediction_updated", {
            "event":       "prediction_updated",
            "label":       "DDoS",
            "confidence":  confidence,
            "packet_id":   event.packet_id,
            "packet_type": ptype,
            "is_attack":   True,
            "timestamp":   event.timestamp,
        })

        # 4. Record in the alert log
        self._append_alert(
            "DDOS_BLOCKED",
            f"DDoS Attack Blocked — {ptype} from {src_ip}",
            src_ip      = src_ip,
            confidence  = confidence,
            packet_type = ptype,
        )

        # 5. Emit the alert event
        self._emit("alert_triggered", {
            "event":       "alert_triggered",
            "type":        "DDOS_BLOCKED",
            "message":     f"DDoS Attack Blocked — {ptype} from {src_ip}",
            "src_ip":      src_ip,
            "confidence":  confidence,
            "packet_type": ptype,
            "timestamp":   event.timestamp,
        })

        # 6. Write an ALERT log entry so it appears in the live log feed
        self._append_log(
            "ALERT",
            f"MITIGATION: {ptype} packet BLOCKED from {src_ip} "
            f"at {event.node_id} [conf={confidence:.0%}]",
            node_id   = event.node_id,
            packet_id = event.packet_id,
        )

    def _on_packet_dropped(self, event: "SimulationEvent") -> None:
        self._emit("packet_dropped", {
            "event":     "packet_dropped",
            "packet_id": event.packet_id,
            "reason":    event.data.get("reason", "unknown"),
            "timestamp": event.timestamp,
        })
        self._append_log(
            "WARNING",
            f"Packet {(event.packet_id or '')[:8]} DROPPED — "
            f"{event.data.get('reason', 'unknown')}",
            packet_id=event.packet_id,
        )

    # ── Simulation Lifecycle Handlers ─────────────────────────────────────────

    def _on_sim_started(self, event: "SimulationEvent") -> None:
        mode = event.data.get("mode", "?")
        self._emit("simulation_started", {
            "event": "simulation_started",
            "mode":  mode,
            "timestamp": event.timestamp,
        })
        self._append_log("SUCCESS", f"Simulation STARTED — mode: {mode}")

    def _on_sim_stopped(self, event: "SimulationEvent") -> None:
        self._emit("simulation_stopped", {
            "event":      "simulation_stopped",
            "statistics": self._sim.get_statistics(),
            "timestamp":  event.timestamp,
        })
        self._append_log("INFO", "Simulation STOPPED")

    def _on_sim_paused(self, event: "SimulationEvent") -> None:
        self._emit("simulation_paused", {
            "event":     "simulation_paused",
            "timestamp": event.timestamp,
        })
        self._append_log("INFO", "Simulation PAUSED")

    def _on_sim_resumed(self, event: "SimulationEvent") -> None:
        self._emit("simulation_resumed", {
            "event":     "simulation_resumed",
            "timestamp": event.timestamp,
        })
        self._append_log("INFO", "Simulation RESUMED")

    # ── Background Broadcaster Threads ────────────────────────────────────────

    def _start_broadcaster_threads(self) -> None:
        """Start statistics and frame broadcaster daemon threads."""
        stats_interval = getattr(self._cfg, "STATS_BROADCAST_SEC", 1.0)
        frame_interval = getattr(self._cfg, "FRAME_BROADCAST_SEC", 0.1)

        threading.Thread(
            target    = self._stats_broadcaster,
            args      = (stats_interval,),
            name      = "API-StatsBroadcaster",
            daemon    = True,
        ).start()

        threading.Thread(
            target    = self._frame_broadcaster,
            args      = (frame_interval,),
            name      = "API-FrameBroadcaster",
            daemon    = True,
        ).start()

        logger.info(
            "Broadcaster threads started (stats=%.1fs, frame=%.1fs).",
            stats_interval, frame_interval
        )

    def _stats_broadcaster(self, interval: float) -> None:
        """Push statistics snapshot every `interval` seconds."""
        while self._running:
            try:
                stats = self._sim.get_statistics()
                self._emit("statistics_updated", {
                    "event":      "statistics_updated",
                    "statistics": stats,
                })
            except Exception as exc:
                logger.debug("Stats broadcast error: %s", exc)
            time.sleep(interval)

    def _frame_broadcaster(self, interval: float) -> None:
        """Push animation frame every `interval` seconds (if packets exist)."""
        while self._running:
            try:
                frame = self._sim.get_current_frame()
                if frame.get("packets"):
                    self._emit("frame_update", {
                        "event": "frame_update",
                        "frame": frame,
                    })
            except Exception as exc:
                logger.debug("Frame broadcast error: %s", exc)
            time.sleep(interval)

    # ── SocketIO Connect/Disconnect ───────────────────────────────────────────

    def register_socket_handlers(self) -> None:
        """
        Register SocketIO connect/disconnect/ping handlers.

        Called once by api/app.py after the broadcaster is created.
        The closure captures self so the handlers have access to _sim.
        """
        sio = self._sio

        @sio.on("connect", namespace="/")
        def on_connect():
            """Send initial state snapshot to newly connected client."""
            logger.info("API WebSocket client connected.")
            try:
                emit("topology_init", self._sim.get_topology())
                emit("statistics_updated", {
                    "event":      "statistics_updated",
                    "statistics": self._sim.get_statistics(),
                })
                emit("state_update", {"state": self._sim.get_state()})
            except Exception as exc:
                logger.warning("Error sending initial state: %s", exc)

        @sio.on("disconnect", namespace="/")
        def on_disconnect():
            logger.info("API WebSocket client disconnected.")

        @sio.on("ping", namespace="/")
        def on_ping(data=None):
            """Client keepalive — returns a pong."""
            emit("pong", {"ts": time.time()})

        @sio.on("request_stats", namespace="/")
        def on_request_stats(data=None):
            """Client requests an immediate stats push."""
            try:
                emit("statistics_updated", {
                    "event":      "statistics_updated",
                    "statistics": self._sim.get_statistics(),
                })
            except Exception as exc:
                logger.warning("request_stats error: %s", exc)

        @sio.on("request_topology", namespace="/")
        def on_request_topology(data=None):
            """Client requests the topology graph."""
            try:
                emit("topology_init", self._sim.get_topology())
            except Exception as exc:
                logger.warning("request_topology error: %s", exc)

        logger.info("SocketIO event handlers registered.")

    # ── Internal Emit ─────────────────────────────────────────────────────────

    def _emit(self, event: str, data: Dict[str, Any]) -> None:
        """
        Safely emit a SocketIO event to all connected clients.

        Wrapped in try/except to prevent broadcaster crashes if a
        client disconnects mid-emit.
        """
        try:
            self._sio.emit(event, data)
        except Exception as exc:
            logger.debug("Emit error (%s): %s", event, exc)

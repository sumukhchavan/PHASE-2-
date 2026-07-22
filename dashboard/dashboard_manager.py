"""
dashboard/dashboard_manager.py
───────────────────────────────
Bridge between SimulationManager and the Flask/SocketIO layer.

This is the ONLY place where the simulation module is imported.
All other dashboard files (routes, ws_handler) call DashboardManager methods.

Responsibilities:
  - Hold the SimulationManager singleton
  - Subscribe to EventBus and forward events as SocketIO emits
  - Run broadcaster threads (animation frame + statistics)
  - Maintain in-memory log and alert buffers
  - Provide a clean API for routes.py and websocket_handler.py
"""
from __future__ import annotations

import logging
import platform
import threading
import time
from collections import deque
from typing import Any, Callable, Deque, Dict, List, Optional

# ── Dashboard config ──────────────────────────────────────────────────────────
from dashboard.config import (
    FRAME_INTERVAL_SEC,
    STATS_INTERVAL_SEC,
    MAX_LOG_ENTRIES,
    MAX_ALERT_ENTRIES,
    LOG_LEVEL,
)

# ── Simulation module (the ONLY import from the project) ─────────────────────
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from simulation import SimulationManager, EventType, SimulationEvent

logger = logging.getLogger("DashboardManager")

# SocketIO instance — injected by app.py after Flask is created
_socketio = None


def init_socketio(sio) -> None:
    """Called by app.py to inject the SocketIO instance."""
    global _socketio
    _socketio = sio


def _emit(event: str, data: Any, room: str = None) -> None:
    """Safely emit a SocketIO event; silently drops if SocketIO not ready."""
    if _socketio is None:
        return
    try:
        if room:
            _socketio.emit(event, data, room=room)
        else:
            _socketio.emit(event, data)
    except Exception as exc:
        logger.debug("Emit error (%s): %s", event, exc)


# ──────────────────────────────────────────────────────────────────────────────
# LogEntry / AlertEntry
# ──────────────────────────────────────────────────────────────────────────────

def _ts() -> str:
    """Return a formatted timestamp string for log entries."""
    return time.strftime("%H:%M:%S")


def _make_log(level: str, message: str, node_id: str = None, packet_id: str = None) -> dict:
    return {
        "ts":        _ts(),
        "level":     level,
        "message":   message,
        "node_id":   node_id,
        "packet_id": packet_id,
    }


def _make_alert(alert_type: str, message: str, src_ip: str = None, confidence: float = None) -> dict:
    return {
        "ts":         _ts(),
        "type":       alert_type,
        "message":    message,
        "src_ip":     src_ip,
        "confidence": confidence,
    }


# ──────────────────────────────────────────────────────────────────────────────
# DashboardManager
# ──────────────────────────────────────────────────────────────────────────────

class DashboardManager:
    """
    Singleton bridge between SimulationManager and the Flask dashboard.

    External code (routes.py, websocket_handler.py) calls methods on
    the single `dm` instance exported at the bottom of this file.
    """

    def __init__(self) -> None:
        # ── Simulation engine ────────────────────────────────────────────────
        self._sim = SimulationManager()
        self._sim_lock = threading.Lock()

        # ── In-memory buffers ────────────────────────────────────────────────
        self._logs:   Deque[dict] = deque(maxlen=MAX_LOG_ENTRIES)
        self._alerts: Deque[dict] = deque(maxlen=MAX_ALERT_ENTRIES)
        self._buf_lock = threading.Lock()

        # ── Subscription IDs ─────────────────────────────────────────────────
        self._sub_ids: List[str] = []

        # ── Broadcaster threads ──────────────────────────────────────────────
        self._frame_thread: Optional[threading.Thread] = None
        self._stats_thread: Optional[threading.Thread] = None
        self._running = False

        # ── Subscribe to simulation events ───────────────────────────────────
        self._setup_event_subscriptions()

        logger.info("DashboardManager initialised.")

    # ── Event Subscriptions ──────────────────────────────────────────────────

    def _setup_event_subscriptions(self) -> None:
        """Subscribe to every simulation event and bridge to SocketIO."""
        mapping = {
            EventType.PACKET_CREATED:       self._on_packet_created,
            EventType.PACKET_AT_SWITCH:     self._on_packet_at_switch,
            EventType.PACKET_AT_CONTROLLER: self._on_packet_at_controller,
            EventType.PACKET_DELIVERED:     self._on_packet_delivered,
            EventType.PACKET_BLOCKED:       self._on_packet_blocked,
            EventType.PACKET_DROPPED:       self._on_packet_dropped,
            EventType.SIMULATION_STARTED:   self._on_sim_started,
            EventType.SIMULATION_STOPPED:   self._on_sim_stopped,
            EventType.SIMULATION_PAUSED:    self._on_sim_paused,
            EventType.SIMULATION_RESUMED:   self._on_sim_resumed,
        }
        for event_type, handler in mapping.items():
            sub_id = self._sim._event_bus.subscribe(event_type, handler)
            self._sub_ids.append(sub_id)

    # ── Simulation Event Handlers ────────────────────────────────────────────

    def _on_packet_created(self, event: SimulationEvent) -> None:
        entry = _make_log(
            "INFO",
            f"Packet {event.packet_id[:6]} created [{event.data.get('packet_type','?')}] "
            f"{event.data.get('source','?')} -> {event.data.get('destination','?')}",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )
        self._append_log(entry)
        _emit("packet_created", {
            "packet_id":   event.packet_id,
            "packet_type": event.data.get("packet_type"),
            "source":      event.data.get("source"),
            "destination": event.data.get("destination"),
            "confidence":  event.data.get("confidence", 0.0),
        })

    def _on_packet_at_switch(self, event: SimulationEvent) -> None:
        entry = _make_log(
            "INFO",
            f"Packet {event.packet_id[:6]} arrived at {event.node_id}",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )
        self._append_log(entry)
        _emit("packet_at_switch", {"packet_id": event.packet_id, "node_id": event.node_id})

    def _on_packet_at_controller(self, event: SimulationEvent) -> None:
        entry = _make_log(
            "INFO",
            f"Packet {event.packet_id[:6]} at Controller "
            f"[conf={event.data.get('confidence',0):.2f}]",
            node_id="controller",
            packet_id=event.packet_id,
        )
        self._append_log(entry)
        _emit("packet_at_controller", {
            "packet_id":  event.packet_id,
            "confidence": event.data.get("confidence", 0.0),
        })

    def _on_packet_delivered(self, event: SimulationEvent) -> None:
        entry = _make_log(
            "SUCCESS",
            f"Packet {event.packet_id[:6]} DELIVERED in {event.data.get('lifetime_ms',0):.1f}ms",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )
        self._append_log(entry)
        _emit("packet_delivered", {
            "packet_id":   event.packet_id,
            "lifetime_ms": event.data.get("lifetime_ms", 0),
            "packet_type": event.data.get("packet_type", "NORMAL"),
        })

    def _on_packet_blocked(self, event: SimulationEvent) -> None:
        src_ip     = event.data.get("src_ip", "unknown")
        conf       = event.data.get("confidence", 0.0)
        ptype      = event.data.get("packet_type", "ATTACK")
        entry = _make_log(
            "ALERT",
            f"Packet {event.packet_id[:6]} BLOCKED at {event.node_id} "
            f"[{ptype}] from {src_ip} (conf={conf:.2f})",
            node_id=event.node_id,
            packet_id=event.packet_id,
        )
        self._append_log(entry)
        alert = _make_alert(
            "DDOS_BLOCKED",
            f"DDoS Attack Blocked — {ptype} from {src_ip}",
            src_ip=src_ip,
            confidence=conf,
        )
        self._append_alert(alert)
        _emit("packet_blocked", {
            "packet_id":   event.packet_id,
            "node_id":     event.node_id,
            "src_ip":      src_ip,
            "confidence":  conf,
            "packet_type": ptype,
        })
        _emit("new_alert", alert)

    def _on_packet_dropped(self, event: SimulationEvent) -> None:
        entry = _make_log(
            "WARNING",
            f"Packet {event.packet_id[:6]} DROPPED — {event.data.get('reason','?')}",
            packet_id=event.packet_id,
        )
        self._append_log(entry)

    def _on_sim_started(self, event: SimulationEvent) -> None:
        mode = event.data.get("mode", "?")
        entry = _make_log("SUCCESS", f"Simulation STARTED in mode: {mode}")
        self._append_log(entry)
        _emit("sim_started", {"mode": mode})

    def _on_sim_stopped(self, event: SimulationEvent) -> None:
        entry = _make_log("INFO", "Simulation STOPPED")
        self._append_log(entry)
        _emit("sim_stopped", self._sim.get_statistics())

    def _on_sim_paused(self, event: SimulationEvent) -> None:
        entry = _make_log("INFO", "Simulation PAUSED")
        self._append_log(entry)
        _emit("sim_paused", {})

    def _on_sim_resumed(self, event: SimulationEvent) -> None:
        entry = _make_log("INFO", "Simulation RESUMED")
        self._append_log(entry)
        _emit("sim_resumed", {})

    # ── Buffer helpers ────────────────────────────────────────────────────────

    def _append_log(self, entry: dict) -> None:
        with self._buf_lock:
            self._logs.append(entry)

    def _append_alert(self, entry: dict) -> None:
        with self._buf_lock:
            self._alerts.append(entry)

    # ── Broadcaster Threads ───────────────────────────────────────────────────

    def start_broadcasters(self) -> None:
        """Start the frame and stats broadcaster daemon threads."""
        if self._running:
            return
        self._running = True

        self._frame_thread = threading.Thread(
            target=self._frame_broadcaster, name="FrameBroadcaster", daemon=True
        )
        self._stats_thread = threading.Thread(
            target=self._stats_broadcaster, name="StatsBroadcaster", daemon=True
        )
        self._frame_thread.start()
        self._stats_thread.start()
        logger.info("Broadcaster threads started.")

    def _frame_broadcaster(self) -> None:
        """Push animation frame every FRAME_INTERVAL_SEC."""
        while self._running:
            try:
                frame = self._sim.get_current_frame()
                if frame.get("packets"):   # only emit if there are packets
                    _emit("animation_frame", frame)
            except Exception as exc:
                logger.debug("Frame broadcast error: %s", exc)
            time.sleep(FRAME_INTERVAL_SEC)

    def _stats_broadcaster(self) -> None:
        """Push statistics every STATS_INTERVAL_SEC."""
        while self._running:
            try:
                stats = self.get_stats()
                _emit("stats_update", stats)
            except Exception as exc:
                logger.debug("Stats broadcast error: %s", exc)
            time.sleep(STATS_INTERVAL_SEC)

    def stop_broadcasters(self) -> None:
        self._running = False

    # ── Public API ────────────────────────────────────────────────────────────

    def start(self, mode: str = "SEND_50") -> dict:
        """Start simulation and return current stats."""
        result = self._sim.start_simulation(mode)
        return {"success": result, "mode": mode, "state": self._sim.get_state()}

    def stop(self) -> dict:
        result = self._sim.stop_simulation()
        return {"success": result, "state": self._sim.get_state()}

    def pause(self) -> dict:
        result = self._sim.pause_simulation()
        return {"success": result, "state": self._sim.get_state()}

    def resume(self) -> dict:
        result = self._sim.resume_simulation()
        return {"success": result, "state": self._sim.get_state()}

    def reset(self) -> dict:
        self._sim.reset()
        with self._buf_lock:
            self._logs.clear()
            self._alerts.clear()
        return {"success": True, "state": self._sim.get_state()}

    def trigger_packets(
        self,
        count: int,
        packet_type: str = "NORMAL",
        source: str = "host_a",
        destination: str = "server",
        confidence: float = 0.97,
    ) -> dict:
        """Manually spawn packets — called by mobile remote endpoint."""
        try:
            ids = self._sim.create_packets(
                count=count,
                packet_type=packet_type,
                source=source,
                destination=destination,
                confidence=confidence,
            )
            return {"success": True, "created": len(ids), "ids": ids}
        except ValueError as exc:
            return {"success": False, "error": str(exc)}

    def get_stats(self) -> dict:
        """Return full stats dict including system info."""
        stats = self._sim.get_statistics()
        stats["system"] = self._get_system_info()
        return stats

    def get_topology(self) -> dict:
        return self._sim.get_topology()

    def get_packets(
        self,
        status_filter: str = None,
        type_filter: str = None,
        limit: int = 200,
    ) -> list:
        return self._sim.get_packet_list(
            status_filter=status_filter,
            type_filter=type_filter,
            limit=limit,
        )

    def get_state(self) -> str:
        return self._sim.get_state()

    def get_logs(self, limit: int = 100) -> list:
        with self._buf_lock:
            logs = list(self._logs)
        return logs[-limit:][::-1]

    def get_alerts(self, limit: int = 50) -> list:
        with self._buf_lock:
            alerts = list(self._alerts)
        return alerts[-limit:][::-1]

    def get_event_history(self, limit: int = 50, event_type: str = None) -> list:
        return self._sim.get_event_history(limit=limit, event_type=event_type)

    def get_initial_state(self) -> dict:
        """Called on WebSocket connect — sends everything the client needs."""
        return {
            "topology":  self.get_topology(),
            "stats":     self.get_stats(),
            "state":     self.get_state(),
            "logs":      self.get_logs(50),
            "alerts":    self.get_alerts(20),
        }

    # ── System Info ───────────────────────────────────────────────────────────

    @staticmethod
    def _get_system_info() -> dict:
        """Return CPU/RAM usage using psutil if available, else zeros."""
        try:
            import psutil
            cpu = psutil.cpu_percent(interval=None)
            mem = psutil.virtual_memory()
            return {
                "cpu_percent":   round(cpu, 1),
                "ram_percent":   round(mem.percent, 1),
                "ram_used_gb":   round(mem.used / 1024**3, 2),
                "ram_total_gb":  round(mem.total / 1024**3, 2),
            }
        except ImportError:
            return {"cpu_percent": 0, "ram_percent": 0, "ram_used_gb": 0, "ram_total_gb": 0}


# ── Singleton ────────────────────────────────────────────────────────────────
dm = DashboardManager()

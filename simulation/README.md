# simulation/ — Real-Time Packet Simulation Engine

A self-contained, production-quality packet animation engine for the
**Hybrid SVM-RF Framework for DDoS Detection in Software Defined Networking**.

This module is a **visualisation layer only**. It does not send real network traffic,
does not replace Mininet, does not replace Ryu, and does not modify the ML pipeline.

---

## Architecture at a Glance

```
simulation/
├── config.py             All constants and configuration (imports nothing)
├── utils.py              Pure helper functions (imports nothing)
├── packet.py             Packet dataclass + PacketStatus/Type/Protocol enums
├── network_topology.py   Node, Link, NetworkTopology — BFS path resolution
├── simulation_events.py  EventBus — pub-sub decoupling between components
├── packet_queue.py       Thread-safe Packet storage (RLock-protected)
├── packet_generator.py   SimulationMode + PacketFactory + generator thread
├── animation_engine.py   20 FPS tick loop — moves packets, fires events
├── simulation_manager.py Facade — the ONLY class external code interacts with
└── __init__.py           Public API exports
```

**Dependency order (DAG — zero circular imports):**

```
config.py ─────────────────────────────────────────► everything
utils.py  ─────────────────────────────────────────► everything
packet.py          (config, utils)
network_topology.py (config, utils)
simulation_events.py (utils)
packet_queue.py    (packet, config)
packet_generator.py (packet, queue, topology, events, config, utils)
animation_engine.py (packet, queue, topology, events, config, utils)
simulation_manager.py (ALL of the above)
__init__.py        (simulation_manager + re-exports)
```

---

## Quick Start

```python
from simulation import SimulationManager

# Create and start
manager = SimulationManager()
manager.start_simulation(mode="SEND_50")   # Spawn 50 normal packets

import time
time.sleep(5)   # watch them animate

# Read state
stats   = manager.get_statistics()
packets = manager.get_packet_list()

print(f"Delivered: {stats['packets_delivered']}")
print(f"In flight: {stats['packets_in_flight']}")
print(f"PPS: {stats['packets_per_second']}")

# Stop
manager.stop_simulation()
```

---

## Simulation Modes

| Mode | Packets | Behaviour |
|---|---|---|
| `SEND_10` | 10 | Spawns 10 normal packets, then stops |
| `SEND_50` | 50 | Spawns 50 normal packets, then stops |
| `SEND_100` | 100 | Spawns 100 normal packets, then stops |
| `SEND_1000` | 1000 | Spawns 1000 packets in batches of 25, then stops |
| `CONTINUOUS` | ∞ | 5 packets/cycle every 1 second — runs until stopped |
| `ATTACK` | ∞ | 50 SYN_FLOOD packets every 200ms — runs until stopped |
| `DEMO` | scripted | 4-phase demo: normal → ramp → attack → recovery |

---

## Packet Lifecycle

```
CREATED ──► QUEUED ──► MOVING ──► AT_SWITCH ──► AT_CONTROLLER
                                            │
                                            ├──► FORWARDED ──► DELIVERED ✓
                                            ├──► BLOCKED   (attack stopped)
                                            └──► DROPPED   (error/congestion)
                                  (after TTL)──► COMPLETED  (evicted)
```

---

## Packet Colors

| Color | Hex | Meaning |
|---|---|---|
| 🔵 Blue | `#1976D2` | Normal / Moving |
| 🟦 Cyan | `#00BCD4` | At Switch |
| 🟣 Purple | `#7C4DFF` | At Controller |
| 🟢 Green | `#00E676` | Delivered |
| 🔴 Red | `#FF1744` | SYN Flood attack |
| 🟠 Orange | `#FF9100` | Blocked |
| ⚫ Grey | `#78909C` | Dropped |

---

## Public API Reference

All methods are on `SimulationManager`.

### Control

```python
manager.start_simulation(mode: str = "SEND_50") → bool
manager.stop_simulation()  → bool
manager.pause_simulation() → bool
manager.resume_simulation() → bool
manager.reset()            → None
```

### Packet Creation

```python
# Manually spawn packets (used by Flask API for mobile remote)
ids = manager.create_packets(
    count=10,
    packet_type="SYN_FLOOD",   # "NORMAL" | "SYN_FLOOD" | "UDP_FLOOD" | "ICMP_FLOOD"
    source="attacker",
    destination="server",
    confidence=0.97,
    speed_override=9.0,
)
```

### Data Retrieval

```python
stats   = manager.get_statistics()      # Full stats dict
packets = manager.get_packet_list(
    status_filter="MOVING",   # optional
    type_filter="SYN_FLOOD",  # optional
    limit=100,                # default 200
)
topology = manager.get_topology()       # {"nodes": [...], "links": [...]}
state    = manager.get_state()          # "IDLE" | "RUNNING" | "PAUSED" | "STOPPED"
frame    = manager.get_current_frame()  # animation frame for WebSocket
```

### Events

```python
# Subscribe to any simulation event
def on_attack(event):
    print(f"Attack blocked: {event.data['src_ip']}")

sub_id = manager.subscribe_to_events("PACKET_BLOCKED", on_attack)
manager.unsubscribe(sub_id)   # cleanup

# Get recent event history
history = manager.get_event_history(limit=50, event_type="PACKET_DELIVERED")
```

---

## Network Topology (Default)

Mirrors `mininet_topology/topology.py`:

```
Host A (10.0.0.1) ─────┐
Host B (10.0.0.2) ─────┼──► Switch 1 ──► Switch 2 ──► Switch 3 ──► Server (10.0.0.10)
Attacker (10.0.0.99) ──┘        │
                                 └──► Controller (Ryu — logical node)
```

Normal packet path: `host_a → switch_1 → controller → switch_2 → switch_3 → server`
Attack packet path: `attacker → switch_1 → [BLOCKED]`

---

## Configuration

Override any default via `SimulationConfig`:

```python
from simulation import SimulationManager, SimulationConfig

cfg = SimulationConfig(
    tick_interval_ms=100,       # 10 FPS instead of 20
    attack_spawn_count=20,      # fewer attack packets per cycle
    edge_transit_ms=2000,       # slower movement
    log_packet_events=True,     # verbose per-packet DEBUG logs
)

manager = SimulationManager(config=cfg)
```

---

## Integration with Flask API

The simulation module integrates with the `api/` module without any code changes
to either. The Flask service calls `SimulationManager` methods directly:

```python
# In api/services/simulation_service.py
from simulation import SimulationManager

_manager = SimulationManager()   # singleton

def trigger_packets(count, packet_type, source, destination, confidence):
    return _manager.create_packets(count, packet_type, source, destination, confidence)

def get_frame():
    return _manager.get_current_frame()

def get_stats():
    return _manager.get_statistics()
```

WebSocket broadcaster subscribes to events:

```python
from simulation import SimulationManager, EventType

manager = SimulationManager()

def on_packet_blocked(event):
    socketio.emit("alert", event.to_dict(), room="dashboard")

manager.subscribe_to_events("PACKET_BLOCKED", on_packet_blocked)
manager.subscribe_to_events("PACKET_DELIVERED", on_packet_delivered)
```

---

## Constraints (Strictly Enforced)

| Rule | Status |
|---|---|
| Does NOT import from `detection/` | ✅ |
| Does NOT import from `ml_model/` | ✅ |
| Does NOT import from `ryu_controller/` | ✅ |
| Does NOT import from `mitigation/` | ✅ |
| Does NOT import from `alerts/` | ✅ |
| Does NOT modify any existing file | ✅ |
| Fully standalone — runnable without Mininet | ✅ |
| Fully standalone — runnable without Ryu | ✅ |

---

## Requirements

- Python 3.8+
- Standard library only (`threading`, `collections`, `dataclasses`, `enum`, `uuid`, `time`)
- No third-party dependencies

---

*Part of: Hybrid SVM-RF Framework for DDoS Detection in SDN — v1.0.0*

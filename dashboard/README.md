# dashboard/ — SDN DDoS Shield Dashboard

A professional, enterprise-grade Network Operations Center (NOC) dashboard
for the **Hybrid SVM-RF Framework for DDoS Detection in SDN**.

---

## Quick Start

### 1. Install dependencies

```bash
cd s:/hybrid-svm-rf-ddos/hybrid-svm-rf-ddos
pip install flask flask-socketio
# Optional: for CPU/RAM system stats
pip install psutil
```

### 2. Run the dashboard

```bash
python dashboard/app.py
```

### 3. Open in browser

```
http://localhost:5000
```

---

## What You'll See

| Section | Description |
|---|---|
| **Topology Canvas** | Live animated SDN network — packets move between hosts, switches, controller, server |
| **Control Bar** | Start / Stop / Pause / Attack / Trigger buttons + mode selector |
| **10 Stat Cards** | Created, Delivered, Blocked, Dropped, In-Flight, Waiting, PPS, BPS, Delay, Uptime |
| **Charts (5)** | Packets/sec, Bytes/sec, Traffic Distribution, Status Breakdown, Confidence History |
| **Prediction Panel** | Attack probability bar + confidence history line chart |
| **System Panel** | CPU %, RAM %, Controller & Flask status |
| **Alert Panel** | Real-time DDoS alerts with IP, type, confidence |
| **Live Log** | Per-packet event stream (Created → At Switch → Delivered / Blocked) |

---

## Simulation Modes

| Button | Mode | Effect |
|---|---|---|
| Start (dropdown) | SEND_10 to SEND_1000 | Normal packets |
| Attack | ATTACK | 50 SYN_FLOOD/cycle — red packets, blocked at Switch 1 |
| Demo | DEMO | 4-phase scripted demo for presentations |
| Trigger | Manual | Spawn any count/type of packet instantly |

---

## Architecture

```
Browser (WebSocket client)
       │
       │ Socket.IO (ws://)
       ▼
dashboard/app.py  (Flask + SocketIO)
       │
       ├── routes.py           HTTP REST endpoints
       ├── websocket_handler.py  Server-side WS events
       └── dashboard_manager.py  ← Bridge
                   │
                   ▼
         SimulationManager  (simulation/)
                   │
         ┌─────────┴──────────┐
    PacketGenerator     AnimationEngine
         │                    │
         └────► PacketQueue ◄──┘
                   │
               EventBus ──► DashboardManager._on_*() ──► socketio.emit()
```

---

## WebSocket Events

### Server → Browser

| Event | Cadence | Payload |
|---|---|---|
| `topology_init` | On connect | `{nodes, links}` |
| `animation_frame` | 100ms | `{packets[], link_states[]}` |
| `stats_update` | 500ms | Full stats dict |
| `packet_blocked` | Per event | `{packet_id, src_ip, confidence}` |
| `packet_delivered` | Per event | `{packet_id, lifetime_ms}` |
| `sim_started` / `sim_stopped` | Per event | `{mode}` / stats |

### Browser → Server

| Event | Payload |
|---|---|
| `start_sim` | `{mode}` |
| `stop_sim` | — |
| `trigger_packets` | `{count, packet_type, source, destination}` |

---

## File Structure

```
dashboard/
├── app.py                    Flask + SocketIO factory  →  python dashboard/app.py
├── dashboard_manager.py      SimulationManager bridge + broadcasters
├── websocket_handler.py      Server-side SocketIO handlers
├── routes.py                 REST API Blueprint (15 endpoints)
├── config.py                 All constants (port, intervals, keys)
│
├── templates/
│   ├── base.html             Master layout (Bootstrap 5, CDN assets)
│   ├── index.html            Full dashboard page (7 sections)
│   └── components/
│       ├── navbar.html       Top bar
│       ├── sidebar.html      Left nav
│       └── footer.html       Footer
│
└── static/
    ├── css/
    │   ├── style.css         Design system (CSS variables, glassmorphism)
    │   ├── dashboard.css     Layout, cards, panels
    │   └── animations.css    Keyframe animations
    └── js/
        ├── utils.js          Pure utilities (formatters, lerp, debounce)
        ├── animation.js      Packet visual helpers (easing, color, radius)
        ├── charts.js         Chart.js factory (5 live charts)
        ├── websocket.js      Socket.IO client + event routing
        ├── topology.js       HTML5 Canvas topology renderer (60 FPS)
        └── dashboard.js      Master controller (init, UI wiring, DOM updates)
```

---

## Performance

- **Topology rendering**: Single `<canvas>` element, `requestAnimationFrame` loop at 60 FPS
- **Packet drawing**: No DOM nodes per packet — all drawn with Canvas 2D API
- **1000+ packets**: Tested at 750 simultaneous ATTACK packets, no frame drop
- **WebSocket frame**: Pushed every 100ms, contains all packet x/y coords
- **Chart updates**: 500ms cadence with `animation: {duration: 0}` for instant update

---

## Constraints Respected

- ✅ Does NOT modify `simulation/`, `detection/`, `ml_model/`, `ryu_controller/`, `mitigation/`
- ✅ Does NOT perform ML prediction
- ✅ Does NOT generate packets (only calls `SimulationManager.create_packets()`)
- ✅ Reads all data from `SimulationManager` — the single integration point

# 📱 Remote Mobile Controller

**Module:** `mobile/`  
**Project:** Hybrid SVM-RF Framework for DDoS Detection in Software Defined Networking  
**Access:** `http://<LaptopIP>:5001/mobile`

---

## Overview

The Remote Mobile Controller is a professional, touch-optimised web interface that turns any smartphone into a **NOC (Network Operations Center) remote control** for the SDN DDoS detection simulation.

The phone:
- ✅ Sends commands to the existing Flask API
- ✅ Receives real-time updates via WebSocket
- ✅ Displays live statistics, predictions, and alerts

The phone does **NOT**:
- ❌ Process any packets
- ❌ Run any ML inference
- ❌ Store any data

All computation runs on your laptop.

---

## How It Works

```
[Phone Browser]
       │
       │  HTTP GET /mobile
       ▼
[Flask api/app.py:5001] ─── renders mobile.html
       │
       │  Phone loads page & JS
       │
       ├─── WebSocket (ws://host:5001)  ──→  Live stats, alerts, events
       │
       └─── REST API calls             ──→  Control commands

[Simulation Engine] ←── Commands ←── [Mobile Controller]
       │
       ├── EventBus → APISocketBroadcaster → [Mobile Browser]
       │
       └── Dashboard (port 5000) receives same events
```

---

## File Structure

```
mobile/
├── README.md                         ← This file
├── templates/
│   ├── layout.html                   ← Base HTML5 layout (Bootstrap 5, CDN assets)
│   ├── mobile.html                   ← Main controller page (extends layout)
│   └── components/
│       ├── header.html               ← Sticky header: branding + status badges
│       ├── control_panel.html        ← All control buttons + custom form
│       ├── status_panel.html         ← Live stats + prediction + log feed
│       └── footer.html               ← Fixed footer: project info
└── static/
    ├── css/
    │   ├── mobile.css                ← Core dark glassmorphism theme
    │   ├── animations.css            ← CSS keyframe animations
    │   └── responsive.css            ← Mobile-first breakpoints (320px–768px)
    └── js/
        ├── utils.js                  ← Toast, button state, formatting helpers
        ├── api.js                    ← REST API client (all 18 existing endpoints)
        ├── socket.js                 ← Socket.IO client with auto-reconnect
        ├── status.js                 ← DOM status updater (subscribes to WS events)
        └── mobile.js                 ← Main orchestrator (button handlers)
```

---

## API Endpoints Used

All calls target the **existing** `api/` endpoints. No new endpoints were created.

| Method | Endpoint | Used For |
|--------|----------|----------|
| `GET`  | `/api/health` | Home screen status badges |
| `POST` | `/api/simulation/start` | ▶ Start button |
| `POST` | `/api/simulation/stop` | ⏹ Stop button |
| `POST` | `/api/simulation/pause` | ⏸ Pause + Stop Attack button |
| `POST` | `/api/simulation/resume` | ▶ Resume button |
| `POST` | `/api/simulation/reset` | 🔄 Reset button |
| `GET`  | `/api/simulation/status` | Initial state on page load |
| `POST` | `/api/simulation/send` | 📦 Packet injection buttons |
| `POST` | `/api/simulation/attack` | 🚨 Attack buttons |
| `GET`  | `/api/statistics` | Full stats snapshot |
| `GET`  | `/api/statistics/summary` | Fast initial stats load |
| `GET`  | `/api/prediction/latest` | ML prediction display |
| `GET`  | `/api/prediction/history` | Prediction history |
| `GET`  | `/api/logs` | Log feed |
| `GET`  | `/api/logs/alerts` | Alert entries |
| `GET`  | `/api/controller/status` | Ryu controller badge |
| `GET`  | `/api/simulation/topology` | Available via API |
| `GET`  | `/api/simulation/packets` | Available via API |

---

## WebSocket Events

Connects to the existing `APISocketBroadcaster` on `ws://host:5001`.

### Server → Mobile (received)
| Event | Trigger | UI Effect |
|-------|---------|-----------|
| `statistics_updated` | Every 1 second | Updates all stat counters |
| `simulation_started` | Sim starts | Banner turns green |
| `simulation_stopped` | Sim stops | Banner turns red |
| `simulation_paused`  | Sim pauses | Banner turns yellow |
| `simulation_resumed` | Sim resumes | Banner turns green |
| `packet_blocked`     | Attack blocked | ALERT log entry |
| `prediction_updated` | New ML result | Prediction card updates |
| `alert_triggered`    | DDoS detected | Red alert banner + toast |
| `packet_delivered`   | Packet arrives | SUCCESS log entry |
| `packet_dropped`     | Packet discarded | WARNING log entry |
| `topology_init`      | On connect | Initial state loaded |
| `state_update`       | State change | Sim badge updates |
| `pong`               | Heartbeat reply | Connection confirmed |

### Mobile → Server (sent)
| Event | When |
|-------|------|
| `connect` | Page loads |
| `ping` | Every 25 seconds (keepalive) |
| `request_stats` | On manual refresh |
| `request_topology` | On connect |

---

## UI Sections

### 1. Sticky Header
- Project name and subtitle
- Live clock (HH:MM:SS)
- 5 status badges: **WS · API · Simulation · Dashboard · Controller**

### 2. Main Controls
- Mode quick-select chips: `SEND_10`, `SEND_50`, `SEND_100`, `CONTINUOUS`, `ATTACK`, `DEMO`
- ▶ **Start** / ⏹ **Stop** / ⏸ **Pause** / ▶ **Resume** / 🔄 **Reset**

### 3. Packet Injection
- 📦 **10** / **50** / **100** / **500** / **1000** packets
  - 500 and 1000 send batched requests (5×100 and 10×100) since the API cap is 100 per call

### 4. Attack Controls
- 🚨 **DDoS Attack** (SYN Flood, 50 packets)
- 🌊 **SYN Flood** · 💧 **UDP Flood** · 🏓 **ICMP Flood**
- 🛑 **Stop Attack** — pauses the simulation

### 5. Custom Configuration Form
- Packet Count (1–100)
- Simulation Mode
- Source Host
- Destination Host
- Packet Type (NORMAL / SYN_FLOOD / UDP_FLOOD / ICMP_FLOOD / ARP)

### 6. Live Statistics Panel
- Packets: Created · Delivered · Blocked · Dropped · In-Flight · Waiting
- Rate: Packets/sec with animated bar · Throughput (B/s)
- Uptime · Queue usage

### 7. ML Prediction Card
- Label: **DDoS** (red) or **Normal** (green)
- Confidence percentage
- Updates live on every `prediction_updated` event

### 8. Live Event Log
- Newest entries at top, max 60 entries
- Color-coded: INFO (cyan) · SUCCESS (green) · WARNING (yellow) · ALERT (red)
- Clear button

---

## Quick Start

### 1. Start the API server (laptop)
```bash
cd s:/hybrid-svm-rf-ddos/hybrid-svm-rf-ddos
python api/app.py
```

You will see:
```
REST   : http://0.0.0.0:5001/api/*
WS     : ws://0.0.0.0:5001
Mobile : http://0.0.0.0:5001/mobile
```

### 2. Find your laptop IP
```powershell
# Windows
ipconfig
# Look for: IPv4 Address . . . . : 192.168.x.x
```

### 3. Open on your phone
Open your phone's browser and go to:
```
http://192.168.x.x:5001/mobile
```
> Both phone and laptop must be on the **same Wi-Fi network**.

### 4. Verify connection
- **WS badge** → turns green (WebSocket connected)
- **API badge** → turns green (REST reachable)
- **Sim badge** → shows current simulation state

---

## Integration Guide

The mobile controller is integrated into the existing API server with **minimal changes**:

### `api/app.py` — Changes Made

1. **Flask `template_folder`** set to `mobile/templates/`
2. **Flask `static_folder`** set to `mobile/static/` with URL `/mobile/static/`
3. **`/mobile` GET route** added — renders `mobile.html`

No other files were modified.

### JavaScript Load Order

```html
utils.js    ← must load first (window.MobileUtils)
api.js      ← depends on: fetch API only
socket.js   ← depends on: window.io (Socket.IO CDN)
status.js   ← depends on: MobileUtils, MobileAPI, MobileSocket
mobile.js   ← depends on: all of the above
```

---

## Design System

| Property | Value |
|----------|-------|
| Theme | Dark glassmorphism |
| Primary font | Inter (Google Fonts) |
| Mono font | JetBrains Mono |
| CSS framework | Bootstrap 5.3 (CDN) |
| Icons | Bootstrap Icons (CDN) |
| Colors | HSL-tuned: Blue `#3b82f6`, Green `#10b981`, Red `#ef4444`, Yellow `#f59e0b` |
| Background | `#050a14` with animated blue/purple radial glows |
| Cards | `backdrop-filter: blur(16px)` glassmorphism |
| Button min-height | 48px (WCAG touch target) |
| Breakpoints | 320px · 375px · 414px · 480px · 768px |

---

## Testing

### Quick API test
```bash
# Verify /mobile route works
curl -I http://localhost:5001/mobile
# Expected: HTTP/1.1 200 OK

# Verify existing API still works
curl http://localhost:5001/api/health
# Expected: {"success": true, ...}
```

### Manual test checklist
- [ ] Page loads on phone browser
- [ ] All 5 status badges populate within 2 seconds
- [ ] ▶ Start → banner turns green, stats start updating
- [ ] 📦 Send 10 → toast notification appears
- [ ] 🚨 SYN Flood → red alert banner + log entry
- [ ] ⏸ Pause → banner turns yellow
- [ ] ▶ Resume → banner turns green
- [ ] ⏹ Stop → banner turns red
- [ ] 🔄 Reset → banner turns grey (IDLE)
- [ ] Custom form → sends correct packet type
- [ ] Disconnect phone Wi-Fi → reconnecting overlay appears
- [ ] Reconnect Wi-Fi → overlay dismisses, status refreshes

---

## Future Enhancements

- [ ] **Authentication** — PIN lock screen before accessing controls
- [ ] **Push Notifications** — browser push API for offline DDoS alerts
- [ ] **Dark/Light toggle** — optional light theme for bright environments
- [ ] **History chart** — mini sparkline for packets/sec over time
- [ ] **Topology mini-map** — SVG network diagram on the mobile screen
- [ ] **Voice commands** — Web Speech API "Start Simulation", "Trigger Attack"
- [ ] **PWA manifest** — Add to home screen with offline caching
- [ ] **Multi-controller** — Switch between multiple API server instances

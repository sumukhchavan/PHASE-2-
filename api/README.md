# API Integration Layer

**Hybrid SVM-RF DDoS Detection Framework — Central Communication Hub**

The `api/` module is a standalone Flask + Flask-SocketIO server that acts as
the communication bridge between all project components. It runs on
**port 5001** alongside the existing dashboard (port 5000).

---

## Quick Start

```bash
# From the project root
cd s:/hybrid-svm-rf-ddos/hybrid-svm-rf-ddos

# Install dependencies (if not already installed)
pip install flask flask-socketio

# Start the API server
python api/app.py
```

The server will be available at:
- **REST API**: `http://localhost:5001/api/*`
- **WebSocket**: `ws://localhost:5001`

---

## File Structure

```
api/
├── __init__.py          # Package marker, exports create_api_app
├── app.py               # Flask application factory (entry point)
├── config.py            # All configuration constants
├── routes.py            # Blueprint registration + dependency injection
├── websocket.py         # SocketIO broadcaster (EventBus → WebSocket)
├── middleware.py        # Request logging, CORS, error handling
├── exceptions.py        # Custom exception hierarchy
├── utils.py             # Response builders, validators, TCP probe
├── health_api.py        # Blueprint: /api/health
├── simulation_api.py    # Blueprint: /api/simulation/*
├── statistics_api.py    # Blueprint: /api/statistics
├── prediction_api.py    # Blueprint: /api/prediction/*
├── logs_api.py          # Blueprint: /api/logs/*
├── controller_api.py    # Blueprint: /api/controller/status
└── README.md            # This file
```

---

## REST API Endpoints

### Health

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Full system health (API, simulation, dashboard, controller) |

### Simulation Control

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/simulation/start` | Start simulation (`{"mode": "SEND_50"}`) |
| POST | `/api/simulation/stop` | Stop simulation |
| POST | `/api/simulation/pause` | Pause simulation |
| POST | `/api/simulation/resume` | Resume simulation |
| POST | `/api/simulation/reset` | Reset to IDLE state |
| GET  | `/api/simulation/status` | Current state + statistics snapshot |
| GET  | `/api/simulation/topology` | Network graph (nodes + links) |
| GET  | `/api/simulation/packets` | Packet list (filterable by status/type) |

### Packet Triggers

| Method | Endpoint | Body | Description |
|--------|----------|------|-------------|
| POST | `/api/simulation/send` | `{"count":10,"source":"host_a","destination":"server","packet_type":"NORMAL"}` | Spawn normal packets |
| POST | `/api/simulation/attack` | `{"count":50,"attack_type":"SYN_FLOOD"}` | Trigger attack burst |

**Valid Simulation Modes:** `SEND_10`, `SEND_50`, `SEND_100`, `SEND_1000`, `CONTINUOUS`, `ATTACK`, `DEMO`

**Valid Packet Types:** `NORMAL`, `SYN_FLOOD`, `UDP_FLOOD`, `ICMP_FLOOD`, `ARP`

### Statistics

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/statistics` | Full statistics snapshot |
| GET | `/api/statistics/summary` | Lightweight summary for constrained clients |

### Prediction

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/prediction/latest` | Most recent prediction record |
| GET | `/api/prediction/history?limit=50` | History of prediction records |

> **Note:** Prediction records are populated automatically when `PACKET_BLOCKED`
> events fire (which carry confidence scores from the simulation layer).
> The API never calls the ML model directly.

### Logs

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/logs?limit=100` | All log entries |
| GET | `/api/logs/errors?limit=50` | ERROR and WARNING entries only |
| GET | `/api/logs/alerts?limit=50` | DDoS attack alert entries |

### Controller

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/controller/status` | Ryu controller reachability probe |

---

## Standard JSON Response Format

### Success

```json
{
  "success": true,
  "message": "Simulation started in SEND_50 mode.",
  "timestamp": "2026-07-10T18:20:00Z",
  "data": {
    "mode": "SEND_50",
    "state": "RUNNING"
  }
}
```

### Error

```json
{
  "success": false,
  "error": "Field 'count' must be between 1 and 100, got 200.",
  "timestamp": "2026-07-10T18:20:00Z"
}
```

---

## WebSocket Events

Connect to `ws://localhost:5001` using any SocketIO client.

### Server → Client (Broadcast)

| Event | Payload | Trigger |
|-------|---------|---------|
| `packet_created` | `{packet_id, packet_type, source, destination}` | New packet spawned |
| `packet_started` | `{packet_id, node_id}` | Packet begins moving |
| `packet_at_switch` | `{packet_id, node_id}` | Packet reaches a switch |
| `packet_at_controller` | `{packet_id, confidence, packet_type}` | Packet at controller |
| `packet_forwarded` | `{packet_id, node_id}` | Switch forwards packet |
| `packet_delivered` | `{packet_id, lifetime_ms, packet_type}` | Successful delivery |
| `packet_blocked` | `{packet_id, src_ip, confidence, packet_type}` | Attack blocked |
| `packet_dropped` | `{packet_id, reason}` | Packet discarded |
| `prediction_updated` | `{label, confidence, packet_id, is_attack}` | ML prediction result |
| `alert_triggered` | `{type, message, src_ip, confidence}` | DDoS attack alert |
| `statistics_updated` | `{statistics: {...}}` | Every 1 second |
| `frame_update` | `{frame: {...}}` | Every 100ms (if packets in flight) |
| `simulation_started` | `{mode}` | Simulation lifecycle |
| `simulation_stopped` | `{statistics}` | Simulation lifecycle |
| `simulation_paused` | `{}` | Simulation lifecycle |
| `simulation_resumed` | `{}` | Simulation lifecycle |
| `topology_init` | `{nodes, links}` | On client connect |

### Client → Server

| Event | Payload | Description |
|-------|---------|-------------|
| `ping` | `{}` | Keepalive, returns `pong` |
| `request_stats` | `{}` | Request immediate stats push |
| `request_topology` | `{}` | Request topology graph |

---

## Configuration

Edit `api/config.py` or set environment variables:

| Variable | Default | Description |
|----------|---------|-------------|
| `API_HOST` | `0.0.0.0` | Bind address |
| `API_PORT` | `5001` | HTTP/WS port |
| `API_DEBUG` | `false` | Flask debug mode |
| `API_SECRET_KEY` | (built-in) | Flask session key |
| `API_CORS_ORIGINS` | `*` | Allowed CORS origins |
| `API_LOG_LEVEL` | `INFO` | Logging verbosity |
| `API_LOG_DIR` | `logs/api/` | Log file directory |
| `CONTROLLER_HOST` | `127.0.0.1` | Ryu controller host |
| `CONTROLLER_PORT` | `6633` | Ryu OpenFlow port |
| `DASHBOARD_HOST` | `127.0.0.1` | Dashboard host |
| `DASHBOARD_PORT` | `5000` | Dashboard port |

---

## Testing

```bash
# 1. Start the API server
python api/app.py

# 2. Test health
curl http://localhost:5001/api/health | python -m json.tool

# 3. Start simulation
curl -X POST http://localhost:5001/api/simulation/start \
  -H "Content-Type: application/json" \
  -d '{"mode": "SEND_50"}'

# 4. Check statistics
curl http://localhost:5001/api/statistics | python -m json.tool

# 5. Trigger attack packets
curl -X POST http://localhost:5001/api/simulation/attack \
  -H "Content-Type: application/json" \
  -d '{"count": 20, "attack_type": "SYN_FLOOD"}'

# 6. Check predictions
curl http://localhost:5001/api/prediction/history | python -m json.tool

# 7. Check alerts
curl http://localhost:5001/api/logs/alerts | python -m json.tool

# 8. Stop simulation
curl -X POST http://localhost:5001/api/simulation/stop

# 9. Controller status (will show offline without ryu-manager)
curl http://localhost:5001/api/controller/status | python -m json.tool
```

---

## Architecture Principles

- **No ML logic** — the API never calls `HybridDetector.predict()`
- **No modification** — all existing modules are read-only from the API's perspective
- **Dependency injection** — each blueprint receives the SimulationManager via `init_*()`, never imports it directly
- **Thread-safe** — all shared deques (logs, predictions, alerts) use Python's thread-safe deque; SimulationManager is already thread-safe
- **Graceful degradation** — if a service is unreachable, the API returns a clear error, never crashes
- **Standard responses** — every endpoint, success or error, returns the same JSON envelope

---

## Future Extension Guide

### Adding a new endpoint
1. Add a new Blueprint file `api/my_feature_api.py`
2. Implement `my_bp = Blueprint(...)` and `init_my_feature(sim)` 
3. Register in `api/routes.py` inside `register_blueprints()`

### Adding a new WebSocket event
1. Open `api/websocket.py`
2. Add a new `EventType` subscription in `_subscribe_to_events()`
3. Add the corresponding `_on_*` handler method
4. Call `self._emit("my_event", payload)` from the handler

### Connecting a mobile app
Use any SocketIO client library for your platform:
- **Android/Kotlin**: `io.socket:socket.io-client`
- **iOS/Swift**: `SocketIO` CocoaPod
- **React Native**: `socket.io-client` npm package

Connect to `ws://<server-ip>:5001` and listen for events listed above.

### Connecting a desktop client
- **Python**: `python-socketio` or standard `requests` for REST
- **Electron / JavaScript**: `socket.io-client` npm package
- **REST only**: Any HTTP client works with the `/api/*` endpoints

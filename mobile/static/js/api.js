/**
 * mobile/static/js/api.js
 * ────────────────────────
 * REST API communication layer for the Remote Mobile Controller.
 *
 * All calls target the existing Flask API on port 5001.
 * No new endpoints are created — every function maps 1:1 to an existing route.
 *
 * Existing endpoints used:
 *   GET  /api/health
 *   POST /api/simulation/start
 *   POST /api/simulation/stop
 *   POST /api/simulation/pause
 *   POST /api/simulation/resume
 *   POST /api/simulation/reset
 *   GET  /api/simulation/status
 *   POST /api/simulation/send
 *   POST /api/simulation/attack
 *   GET  /api/simulation/topology
 *   GET  /api/statistics
 *   GET  /api/statistics/summary
 *   GET  /api/prediction/latest
 *   GET  /api/prediction/history
 *   GET  /api/logs
 *   GET  /api/logs/alerts
 *   GET  /api/controller/status
 *
 * Error Handling:
 *   - Network failures throw a structured error object
 *   - Non-2xx HTTP responses return { success: false, error: "..." }
 *   - All functions return Promise<{ success, data?, error?, message? }>
 */

'use strict';

// ── Configuration ─────────────────────────────────────────────────────────────

// API base URL — same host:port as this page (mobile served from api/app.py on :5001)
const API_BASE = '';  // relative — no origin needed (same-origin)

// Dashboard base URL — port 5000 on the same host, for mirroring packet events
// so the dashboard topology animation reflects mobile controller actions.
const DASHBOARD_BASE = window.location.protocol + '//' + window.location.hostname + ':5000';

// Request defaults
const DEFAULT_HEADERS = {
  'Content-Type': 'application/json',
  'Accept':       'application/json',
};

const DEFAULT_TIMEOUT_MS = 8000;  // 8 seconds

// Retry config for transient failures
const MAX_RETRIES = 2;
const RETRY_DELAY_MS = 600;


// ── Core Fetch Wrapper ────────────────────────────────────────────────────────

/**
 * Send an HTTP request to the API with timeout, error parsing, and retry logic.
 *
 * @param {string} path          — URL path (e.g. "/api/simulation/start")
 * @param {Object} [options]     — fetch options (method, body, etc.)
 * @param {number} [retries]     — remaining retries
 * @returns {Promise<Object>}    — parsed JSON body
 */
async function _request(path, options = {}, retries = MAX_RETRIES) {
  const url = API_BASE + path;

  const controller = new AbortController();
  const timerId = setTimeout(() => controller.abort(), DEFAULT_TIMEOUT_MS);

  try {
    const response = await fetch(url, {
      headers: DEFAULT_HEADERS,
      signal:  controller.signal,
      ...options,
    });

    clearTimeout(timerId);

    // Parse JSON body (always expected)
    let body;
    try {
      body = await response.json();
    } catch {
      body = { success: false, error: `Non-JSON response (HTTP ${response.status})` };
    }

    return body;

  } catch (err) {
    clearTimeout(timerId);

    // Retry on network/timeout error
    if (retries > 0 && (err.name === 'AbortError' || err.name === 'TypeError')) {
      await _sleep(RETRY_DELAY_MS);
      return _request(path, options, retries - 1);
    }

    // Surface the error as a structured object
    return {
      success: false,
      error: err.name === 'AbortError'
        ? `Request timed out after ${DEFAULT_TIMEOUT_MS / 1000}s`
        : `Network error: ${err.message}`,
    };
  }
}

function _sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

function _get(path) {
  return _request(path, { method: 'GET' });
}

function _post(path, body = {}) {
  return _request(path, {
    method: 'POST',
    body:   JSON.stringify(body),
  });
}

/**
 * Silently mirror a packet or attack command to the dashboard (port 5000)
 * so the topology animation updates there too.
 * Failures are intentionally swallowed — dashboard mirror is best-effort.
 *
 * @param {string} path   — dashboard path, e.g. "/api/simulation/trigger"
 * @param {Object} body   — request payload
 */
function _mirrorToDashboard(path, body = {}) {
  try {
    fetch(DASHBOARD_BASE + path, {
      method:  'POST',
      headers: DEFAULT_HEADERS,
      body:    JSON.stringify(body),
    }).catch(() => {});  // swallow network errors — dashboard is optional
  } catch (_) {}
}


// ── Health ────────────────────────────────────────────────────────────────────

/**
 * GET /api/health
 * Fetch the full system health status.
 *
 * Returns:
 *   data.api.status        — "online"
 *   data.api.uptime_sec    — float
 *   data.simulation.status — "online" | "offline"
 *   data.simulation.state  — "IDLE" | "RUNNING" | "PAUSED" | "STOPPED"
 *   data.dashboard.status  — "online" | "offline"
 *   data.controller.status — "online" | "offline"
 *   data.overall           — "operational" | "degraded"
 */
async function getHealth() {
  return _get('/api/health');
}


// ── Simulation Controls ───────────────────────────────────────────────────────

/**
 * POST /api/simulation/start
 * Start the simulation in the given mode.
 *
 * @param {string} [mode="SEND_50"] — SEND_10 | SEND_50 | SEND_100 | SEND_1000 |
 *                                    CONTINUOUS | ATTACK | DEMO
 */
async function startSimulation(mode = 'SEND_50') {
  _mirrorToDashboard('/api/simulation/start', { mode: mode.toUpperCase() });
  return _post('/api/simulation/start', { mode: mode.toUpperCase() });
}

/**
 * POST /api/simulation/stop
 * Stop the running simulation.
 */
async function stopSimulation() {
  _mirrorToDashboard('/api/simulation/stop');
  return _post('/api/simulation/stop');
}

/**
 * POST /api/simulation/pause
 * Pause the simulation (freezes packet movement).
 */
async function pauseSimulation() {
  _mirrorToDashboard('/api/simulation/pause');
  return _post('/api/simulation/pause');
}

/**
 * POST /api/simulation/resume
 * Resume a paused simulation.
 */
async function resumeSimulation() {
  _mirrorToDashboard('/api/simulation/resume');
  return _post('/api/simulation/resume');
}

/**
 * POST /api/simulation/reset
 * Reset the simulation to IDLE state. Clears all counters.
 */
async function resetSimulation() {
  _mirrorToDashboard('/api/simulation/reset');
  return _post('/api/simulation/reset');
}

/**
 * GET /api/simulation/status
 * Fetch the current simulation state and statistics snapshot.
 *
 * Returns:
 *   data.state      — "RUNNING" | "PAUSED" | "STOPPED" | "IDLE"
 *   data.statistics — full stats object
 */
async function getSimulationStatus() {
  return _get('/api/simulation/status');
}


// ── Packet Sending ────────────────────────────────────────────────────────────

/**
 * POST /api/simulation/send
 * Inject normal packets into the simulation queue.
 *
 * @param {number} [count=10]            — 1–100 packets
 * @param {string} [source="host_a"]     — source node ID
 * @param {string} [destination="server"] — destination node ID
 * @param {string} [packetType="NORMAL"]  — NORMAL | ARP
 */
async function sendPackets(count = 10, source = 'host_a', destination = 'server', packetType = 'NORMAL') {
  const payload = {
    count:       Math.min(100, Math.max(1, parseInt(count) || 10)),
    source,
    destination,
    packet_type: packetType.toUpperCase(),
    confidence:  0.0,
  };
  // Mirror to dashboard so its topology animation shows the packets too
  _mirrorToDashboard('/api/simulation/trigger', {
    count:       payload.count,
    packet_type: payload.packet_type,
    source:      payload.source,
    destination: payload.destination,
    confidence:  0.0,
  });
  return _post('/api/simulation/send', payload);
}


// ── Attack Controls ───────────────────────────────────────────────────────────

/**
 * POST /api/simulation/attack
 * Trigger a DDoS attack packet burst.
 *
 * @param {string} [attackType="SYN_FLOOD"] — SYN_FLOOD | UDP_FLOOD | ICMP_FLOOD | ARP
 * @param {number} [count=50]               — 1–100 packets
 * @param {string} [source="attacker"]      — source node ID
 * @param {string} [destination="server"]   — destination node ID
 * @param {number} [confidence=0.97]        — ML confidence score to tag packets
 */
async function triggerAttack(
  attackType = 'SYN_FLOOD',
  count      = 50,
  source     = 'attacker',
  destination = 'server',
  confidence  = 0.97,
) {
  const payload = {
    attack_type: attackType.toUpperCase(),
    count:       Math.min(100, Math.max(1, parseInt(count) || 50)),
    source,
    destination,
    confidence:  parseFloat(confidence) || 0.97,
  };
  // Mirror attack to dashboard so its topology animation shows attack packets
  _mirrorToDashboard('/api/simulation/trigger', {
    count:       payload.count,
    packet_type: payload.attack_type,
    source:      payload.source,
    destination: payload.destination,
    confidence:  payload.confidence,
  });
  return _post('/api/simulation/attack', payload);
}

/**
 * Trigger a general DDoS attack (SYN_FLOOD default, large burst).
 */
async function triggerDDoSAttack(count = 50) {
  return triggerAttack('SYN_FLOOD', count);
}

/**
 * Trigger a SYN Flood attack.
 */
async function triggerSynFlood(count = 50) {
  return triggerAttack('SYN_FLOOD', count);
}

/**
 * Trigger a UDP Flood attack.
 */
async function triggerUdpFlood(count = 50) {
  return triggerAttack('UDP_FLOOD', count);
}

/**
 * Trigger an ICMP Flood attack.
 */
async function triggerIcmpFlood(count = 50) {
  return triggerAttack('ICMP_FLOOD', count);
}

/**
 * "Stop Attack" — sends 30 normal packets to flush the attacker source.
 * There is no dedicated "stop attack" endpoint; resetting the queue achieves this.
 */
async function stopAttack() {
  return pauseSimulation();
}


// ── Statistics ────────────────────────────────────────────────────────────────

/**
 * GET /api/statistics
 * Full real-time statistics snapshot (simulation + generator + system).
 */
async function getStatistics() {
  return _get('/api/statistics');
}

/**
 * GET /api/statistics/summary
 * Lightweight summary for constrained clients.
 *
 * Returns: state, packets_sent, packets_delivered, packets_blocked,
 *          packets_per_second, uptime_fmt
 */
async function getStatisticsSummary() {
  return _get('/api/statistics/summary');
}


// ── Predictions ───────────────────────────────────────────────────────────────

/**
 * GET /api/prediction/latest
 * The most recent ML prediction record.
 *
 * Returns: label, confidence, is_attack, packet_type, timestamp
 */
async function getLatestPrediction() {
  return _get('/api/prediction/latest');
}

/**
 * GET /api/prediction/history?limit=N
 * Recent prediction records, most recent first.
 *
 * @param {number} [limit=20]
 */
async function getPredictionHistory(limit = 20) {
  return _get(`/api/prediction/history?limit=${limit}`);
}


// ── Logs ──────────────────────────────────────────────────────────────────────

/**
 * GET /api/logs?limit=N
 * All recent log entries.
 *
 * @param {number} [limit=30]
 */
async function getLogs(limit = 30) {
  return _get(`/api/logs?limit=${limit}`);
}

/**
 * GET /api/logs/alerts?limit=N
 * DDoS alert entries only (from PACKET_BLOCKED events).
 *
 * @param {number} [limit=20]
 */
async function getAlerts(limit = 20) {
  return _get(`/api/logs/alerts?limit=${limit}`);
}


// ── Controller ────────────────────────────────────────────────────────────────

/**
 * GET /api/controller/status
 * Ryu SDN controller probe result.
 *
 * Returns: controller_online, switch_connected, openflow_version, response_time_ms
 */
async function getControllerStatus() {
  return _get('/api/controller/status');
}


// ── Custom Simulation ─────────────────────────────────────────────────────────

/**
 * Send a custom packet burst based on user form input.
 *
 * Reads values from form elements and calls the appropriate API:
 *  - If packet_type is an attack type  → /api/simulation/attack
 *  - Otherwise                         → /api/simulation/send
 *
 * @param {Object} params
 * @param {number} params.count
 * @param {string} params.source
 * @param {string} params.destination
 * @param {string} params.packetType
 * @param {number} params.confidence
 * @param {string} params.mode        — simulation mode for start
 */
async function sendCustomPackets({ count, source, destination, packetType, confidence }) {
  const attackTypes = ['SYN_FLOOD', 'UDP_FLOOD', 'ICMP_FLOOD', 'ARP'];
  const type = (packetType || 'NORMAL').toUpperCase();

  if (attackTypes.includes(type)) {
    return triggerAttack(type, count, source, destination, confidence || 0.97);
  }
  return sendPackets(count, source, destination, type);
}

/**
 * Start simulation with a given mode and optionally send initial packets.
 *
 * @param {string} mode
 */
async function startSimulationMode(mode) {
  return startSimulation(mode);
}


// ── Export ────────────────────────────────────────────────────────────────────

window.MobileAPI = {
  // Health
  getHealth,

  // Simulation controls
  startSimulation,
  stopSimulation,
  pauseSimulation,
  resumeSimulation,
  resetSimulation,
  getSimulationStatus,

  // Packets
  sendPackets,

  // Attacks
  triggerAttack,
  triggerDDoSAttack,
  triggerSynFlood,
  triggerUdpFlood,
  triggerIcmpFlood,
  stopAttack,

  // Statistics
  getStatistics,
  getStatisticsSummary,

  // Predictions
  getLatestPrediction,
  getPredictionHistory,

  // Logs
  getLogs,
  getAlerts,

  // Controller
  getControllerStatus,

  // Custom
  sendCustomPackets,
  startSimulationMode,
};

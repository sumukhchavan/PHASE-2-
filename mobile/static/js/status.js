/**
 * mobile/static/js/status.js
 * ──────────────────────────
 * Live Status Panel Manager for the Remote Mobile Controller.
 *
 * Subscribes to MobileSocket events and updates all DOM status
 * indicators in real time — no page refresh required.
 *
 * Managed DOM elements (IDs):
 *   Status badges:
 *     #badge-api         — API online/offline
 *     #badge-ws          — WebSocket connected/connecting/offline
 *     #badge-sim         — Simulation online/offline
 *     #badge-dashboard   — Dashboard online/offline
 *     #badge-controller  — Ryu controller online/offline
 *
 *   Simulation state:
 *     #sim-state-banner  — Running/Paused/Stopped/Idle banner
 *     #sim-state-text    — State text inside the banner
 *     #sim-state-icon    — Icon inside the banner
 *
 *   Stat counters:
 *     #stat-created      — packets_created
 *     #stat-delivered    — packets_delivered
 *     #stat-blocked      — packets_blocked
 *     #stat-dropped      — packets_dropped
 *     #stat-in-flight    — packets_in_flight
 *     #stat-waiting      — packets_waiting
 *     #stat-pps          — packets_per_second
 *     #stat-uptime       — uptime_fmt
 *     #stat-queue        — queue_size / queue_capacity
 *     #stat-bps          — bytes_per_second_fmt
 *
 *   Prediction:
 *     #pred-label        — "DDoS" | "Normal" | "—"
 *     #pred-confidence   — "98.47%"
 *     #pred-card         — prediction card element (gets attack/normal class)
 *     #pred-icon         — emoji icon
 *
 *   System info:
 *     #sys-cpu           — CPU %
 *     #sys-ram           — RAM %
 *     #rate-bar-pps      — packets/sec rate bar fill
 *
 *   Alert banner:
 *     #alert-banner      — shown on DDoS alert
 *     #alert-msg         — alert message text
 *
 *   Log feed:
 *     #log-feed          — scrollable log container
 *
 *   Connection overlay:
 *     #conn-overlay      — full-screen "Reconnecting..." overlay
 */

'use strict';

// ── Module State ──────────────────────────────────────────────────────────────

let _currentState = 'IDLE';
let _alertDismissTimer = null;
const MAX_LOG_ENTRIES = 60;  // Maximum log entries to keep in DOM

const {
  updateStatEl:   _updateStatEl,
  setStatusBadge: _setStatusBadge,
  setText:        _setText,
  setVisible:     _setVisible,
  setProgressBar: _setProgressBar,
  formatNumber:   _formatNumber,
  formatUptime:   _formatUptime,
  formatBytes:    _formatBytes,
  formatTimestamp: _formatTimestamp,
  getLevelClass:  _getLevelClass,
  showToast:      _showToast,
} = window.MobileUtils;


// ── Initialisation ────────────────────────────────────────────────────────────

/**
 * Initialise the status manager.
 * Must be called after MobileSocket.connect().
 * Subscribes to all relevant socket events and triggers initial health check.
 */
function init() {
  const socket = window.MobileSocket;

  // Connection state changes
  socket.on('connection_change', _onConnectionChange);
  socket.on('reconnecting',      _onReconnecting);
  socket.on('connection_lost',   _onConnectionLost);

  // Simulation lifecycle
  socket.on('simulation_started', _onSimStarted);
  socket.on('simulation_stopped', _onSimStopped);
  socket.on('simulation_paused',  _onSimPaused);
  socket.on('simulation_resumed', _onSimResumed);

  // Statistics
  socket.on('statistics_updated', _onStatsUpdated);

  // Packets
  socket.on('packet_created',   _onPacketCreated);
  socket.on('packet_delivered', _onPacketDelivered);
  socket.on('packet_blocked',   _onPacketBlocked);
  socket.on('packet_dropped',   _onPacketDropped);

  // Predictions
  socket.on('prediction_updated', _onPredictionUpdated);

  // Alerts
  socket.on('alert_triggered', _onAlertTriggered);

  // Initial health check via REST
  _fetchInitialHealth();
}


// ── Connection State Handlers ─────────────────────────────────────────────────

function _onConnectionChange({ connected, status }) {
  const badgeStatus = connected ? 'online' : 'offline';
  _setStatusBadge('badge-ws', badgeStatus);
  _setText('badge-ws-text', connected ? 'WS Connected' : 'WS Offline');

  const dot = document.querySelector('#badge-ws .status-dot');
  if (dot) {
    dot.className = 'status-dot' + (connected ? ' pulse' : '');
  }

  // NOTE: Do NOT show the full-screen overlay on disconnect —
  // all control buttons use REST API and work independently of WebSocket.
  // Only re-fetch health when reconnected to refresh status badges.
  if (connected) {
    const overlay = document.getElementById('conn-overlay');
    if (overlay) overlay.classList.remove('visible');
    _fetchInitialHealth();
  }
}

function _onReconnecting({ attempt, delay }) {
  const el = document.getElementById('conn-overlay-msg');
  if (el) {
    el.textContent = `Reconnecting... (attempt ${attempt}, retrying in ${Math.round(delay / 1000)}s)`;
  }
}

function _onConnectionLost({ permanent }) {
  // WebSocket permanently lost — show a non-blocking toast only
  _showToast('WebSocket disconnected — live stats paused. Controls still work.', 'warning', 6000);
  const el = document.getElementById('conn-overlay-msg');
  if (el) {
    el.textContent = 'WebSocket offline — stats paused. Controls still work.';
  }
}


// ── Simulation Lifecycle Handlers ─────────────────────────────────────────────

function _onSimStarted(data) {
  const mode = data?.mode || 'RUNNING';
  _setSimState('RUNNING');
  addLogEntry('SUCCESS', `Simulation started — mode: ${mode}`);
}

function _onSimStopped(data) {
  _setSimState('STOPPED');
  addLogEntry('INFO', 'Simulation stopped');
}

function _onSimPaused(data) {
  _setSimState('PAUSED');
  addLogEntry('INFO', 'Simulation paused');
}

function _onSimResumed(data) {
  _setSimState('RUNNING');
  addLogEntry('INFO', 'Simulation resumed');
}


// ── Statistics Handler ────────────────────────────────────────────────────────

function _onStatsUpdated(data) {
  const stats = data?.statistics || data;
  if (!stats) return;

  // Counters
  _updateStatEl('stat-created',   _formatNumber(stats.packets_created   || 0));
  _updateStatEl('stat-delivered', _formatNumber(stats.packets_delivered || 0));
  _updateStatEl('stat-blocked',   _formatNumber(stats.packets_blocked   || 0));
  _updateStatEl('stat-dropped',   _formatNumber(stats.packets_dropped   || 0));
  _updateStatEl('stat-in-flight', _formatNumber(stats.packets_in_flight || 0));
  _updateStatEl('stat-waiting',   _formatNumber(stats.packets_waiting   || 0));

  // Rates
  const pps = parseFloat(stats.packets_per_second || 0);
  _updateStatEl('stat-pps', pps.toFixed(1) + ' p/s');

  const bps = stats.bytes_per_second_fmt || _formatBytes(stats.bytes_per_second || 0);
  _updateStatEl('stat-bps', bps);

  // Uptime
  const uptime = stats.uptime_fmt || _formatUptime(stats.uptime_sec || 0);
  _updateStatEl('stat-uptime', uptime);

  // Queue
  const qSize = stats.queue_size || 0;
  const qCap  = stats.queue_capacity || 500;
  _updateStatEl('stat-queue', `${_formatNumber(qSize)} / ${_formatNumber(qCap)}`);

  // PPS rate bar (max scale: 100 pps → 100%)
  const ppsPercent = Math.min(100, (pps / 100) * 100);
  _setProgressBar('rate-bar-pps', ppsPercent);

  // Sync state if server has authoritative state
  const simState = (stats.simulation_state || '').toUpperCase();
  if (simState && simState !== _currentState) {
    _setSimState(simState);
  }
}


// ── Packet Event Handlers ─────────────────────────────────────────────────────

function _onPacketCreated(data) {
  const ptype = data?.packet_type || 'NORMAL';
  const src   = data?.source || '?';
  const dst   = data?.destination || '?';
  if (ptype !== 'NORMAL') {
    addLogEntry('WARNING', `Packet created [${ptype}] ${src} → ${dst}`);
  }
}

function _onPacketDelivered(data) {
  const ms = data?.lifetime_ms ? ` (${Math.round(data.lifetime_ms)}ms)` : '';
  addLogEntry('SUCCESS', `Packet delivered${ms}`);
}

function _onPacketBlocked(data) {
  const ptype = data?.packet_type || 'ATTACK';
  const conf  = data?.confidence ? ` [${(data.confidence * 100).toFixed(1)}%]` : '';
  const ip    = data?.src_ip ? ` from ${data.src_ip}` : '';
  addLogEntry('ALERT', `BLOCKED: ${ptype}${ip}${conf}`);
}

function _onPacketDropped(data) {
  addLogEntry('WARNING', `Packet dropped — ${data?.reason || 'unknown reason'}`);
}


// ── Prediction Handler ────────────────────────────────────────────────────────

function _onPredictionUpdated(data) {
  if (!data) return;

  const label      = data.label || '—';
  const conf       = parseFloat(data.confidence || 0);
  const isAttack   = data.is_attack === true || label.toUpperCase() === 'DDOS';
  const confPct    = (conf * 100).toFixed(2) + '%';

  // Update prediction panel
  _setText('pred-label', label);
  _setText('pred-confidence', `Confidence: ${confPct}`);

  const icon = isAttack ? '🚨' : '✅';
  _setText('pred-icon', icon);

  const card = document.getElementById('pred-card');
  if (card) {
    card.className = `prediction-card ${isAttack ? 'attack' : 'normal'}`;
  }

  // Update prediction label color
  const labelEl = document.getElementById('pred-label');
  if (labelEl) {
    labelEl.style.color = isAttack
      ? 'var(--color-danger)'
      : 'var(--color-success)';
  }
}


// ── Alert Handler ─────────────────────────────────────────────────────────────

function _onAlertTriggered(data) {
  if (!data) return;

  const msg       = data.message || 'DDoS Attack Detected!';
  const ptype     = data.packet_type || '';
  const conf      = data.confidence ? ` (${(data.confidence * 100).toFixed(1)}%)` : '';
  const fullMsg   = `🚨 ${msg}${conf}`;

  // Show alert banner
  const banner = document.getElementById('alert-banner');
  const alertMsg = document.getElementById('alert-msg');
  if (banner && alertMsg) {
    alertMsg.textContent = fullMsg;
    banner.classList.add('visible');

    // Auto-dismiss after 6 seconds
    clearTimeout(_alertDismissTimer);
    _alertDismissTimer = setTimeout(() => {
      banner.classList.remove('visible');
    }, 6000);
  }

  // Log it
  addLogEntry('ALERT', fullMsg);

  // Toast notification
  _showToast(`Attack Detected: ${ptype || 'DDoS'}`, 'error', 5000);
}


// ── Simulation State ──────────────────────────────────────────────────────────

/**
 * Update the simulation state banner UI.
 *
 * @param {'IDLE'|'RUNNING'|'PAUSED'|'STOPPED'|'UNKNOWN'} state
 */
function _setSimState(state) {
  _currentState = state;

  const banner = document.getElementById('sim-state-banner');
  const text   = document.getElementById('sim-state-text');
  const icon   = document.getElementById('sim-state-icon');

  if (!banner) return;

  // Remove all state classes
  banner.className = 'sim-state-banner';

  const stateConfig = {
    IDLE:    { cls: 'state-idle',    icon: '⬜', label: 'IDLE — Ready' },
    RUNNING: { cls: 'state-running', icon: '▶',  label: 'RUNNING' },
    PAUSED:  { cls: 'state-paused',  icon: '⏸',  label: 'PAUSED' },
    STOPPED: { cls: 'state-stopped', icon: '⏹',  label: 'STOPPED' },
    UNKNOWN: { cls: 'state-idle',    icon: '❔',  label: 'UNKNOWN' },
  };

  const cfg = stateConfig[state] || stateConfig['UNKNOWN'];
  banner.classList.add(cfg.cls);
  if (text) text.textContent = cfg.label;
  if (icon) icon.textContent = cfg.icon;

  // Update simulation status badge
  const simBadge = document.getElementById('badge-sim');
  if (simBadge) {
    const isOnline = ['RUNNING', 'PAUSED', 'IDLE', 'STOPPED'].includes(state);
    _setStatusBadge('badge-sim', isOnline ? 'online' : 'offline');
    _setText('badge-sim-text', `Sim: ${state}`);
  }
}


// ── Log Feed ──────────────────────────────────────────────────────────────────

/**
 * Prepend a log entry to the live log feed.
 *
 * @param {string} level   — INFO | SUCCESS | WARNING | ERROR | ALERT
 * @param {string} message
 */
function addLogEntry(level, message) {
  const feed = document.getElementById('log-feed');
  if (!feed) return;

  const now = new Date().toLocaleTimeString('en-GB', { hour12: false });
  const cls = _getLevelClass(level);

  const entry = document.createElement('div');
  entry.className = 'log-entry';
  entry.innerHTML = `
    <span class="log-time">${now}</span>
    <span class="log-level ${cls}">${level}</span>
    <span class="log-msg">${_escapeHtml(message)}</span>
  `;

  // Prepend (newest at top)
  feed.insertBefore(entry, feed.firstChild);

  // Trim old entries
  while (feed.children.length > MAX_LOG_ENTRIES) {
    feed.removeChild(feed.lastChild);
  }
}

function _escapeHtml(str) {
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}


// ── Initial Health Check ──────────────────────────────────────────────────────

async function _fetchInitialHealth() {
  try {
    const res = await window.MobileAPI.getHealth();
    if (!res?.success) return;

    const data = res.data;

    // API badge
    const apiStatus = data?.api?.status === 'online' ? 'online' : 'offline';
    _setStatusBadge('badge-api', apiStatus);
    _setText('badge-api-text', `API ${data?.api?.status || 'Unknown'}`);

    // Dashboard badge
    const dashStatus = data?.dashboard?.status === 'online' ? 'online' : 'offline';
    _setStatusBadge('badge-dashboard', dashStatus);
    _setText('badge-dashboard-text', `Dash: ${data?.dashboard?.status || 'Unknown'}`);

    // Controller badge
    const ctrlStatus = data?.controller?.status === 'online' ? 'online' : 'offline';
    _setStatusBadge('badge-controller', ctrlStatus);
    _setText('badge-controller-text', `Ctrl: ${data?.controller?.status || 'Unknown'}`);

    // Simulation state
    const simState = (data?.simulation?.state || 'IDLE').toUpperCase();
    _setSimState(simState);

    addLogEntry('INFO', 'Connected — system health OK');

  } catch (err) {
    console.error('[Status] Health check failed:', err);
    addLogEntry('ERROR', 'Health check failed — API unreachable');
  }
}


// ── Public Interface ──────────────────────────────────────────────────────────

/**
 * Manually refresh all status badges by calling the health API.
 * Can be called by mobile.js on manual refresh button.
 */
async function refreshHealth() {
  await _fetchInitialHealth();
}

/**
 * Get the current simulation state string.
 * @returns {string}
 */
function getCurrentState() {
  return _currentState;
}


// ── Export ────────────────────────────────────────────────────────────────────

window.MobileStatus = {
  init,
  addLogEntry,
  refreshHealth,
  getCurrentState,
};

/**
 * mobile/static/js/socket.js
 * ──────────────────────────
 * Socket.IO client for the Remote Mobile Controller.
 *
 * Connects to the existing APISocketBroadcaster running on the same
 * Flask server (ws://host:5001). No new Socket.IO events are defined —
 * only the existing events are consumed.
 *
 * Existing server → client events consumed:
 *   statistics_updated   — live stats push (every 1s)
 *   simulation_started   — lifecycle
 *   simulation_stopped   — lifecycle
 *   simulation_paused    — lifecycle
 *   simulation_resumed   — lifecycle
 *   packet_created       — new packet
 *   packet_delivered     — packet delivered
 *   packet_blocked       — attack blocked
 *   packet_dropped       — packet dropped
 *   prediction_updated   — ML prediction result
 *   alert_triggered      — DDoS alert
 *   frame_update         — animation frame (100ms, ignored on mobile)
 *   topology_init        — initial topology on connect
 *   state_update         — simulation state string
 *   pong                 — keepalive response
 *
 * Existing client → server events sent:
 *   connect              — auto on load
 *   ping                 — keepalive heartbeat
 *   request_stats        — on-demand stats pull
 *   request_topology     — topology request
 *
 * Features:
 *   - Automatic reconnection with exponential backoff
 *   - Connection state tracking
 *   - Event listener registry (subscribe/unsubscribe pattern)
 *   - Heartbeat to detect silent disconnections
 */

'use strict';

// ── Module State ──────────────────────────────────────────────────────────────

let _socket = null;
let _connected = false;
let _reconnectAttempts = 0;
const MAX_RECONNECT_ATTEMPTS = 10;
const RECONNECT_BASE_DELAY_MS = 1000;
const HEARTBEAT_INTERVAL_MS = 25000;  // 25s — must be < server ping timeout (60s)

// Event listener registry: Map<eventName, Set<handler>>
const _listeners = new Map();

// Heartbeat interval reference
let _heartbeatTimer = null;


// ── Public API ────────────────────────────────────────────────────────────────

/**
 * Initialise and connect the Socket.IO client.
 * Called once by mobile.js on page load.
 *
 * Uses Socket.IO global from CDN (window.io).
 */
function connect() {
  if (_socket) {
    console.warn('[Socket] Already connected or connecting.');
    return;
  }

  // Socket.IO connects to the same host:port that served this page.
  // Since both the mobile page AND the WebSocket live on port 5001,
  // we can use window.location.origin.
  const serverUrl = window.location.origin;

  _socket = io(serverUrl, {
    transports:          ['websocket', 'polling'],
    reconnection:        false,   // We manage reconnection manually for better UX
    timeout:             10000,
    forceNew:            true,
    path:                '/socket.io',
  });

  _bindSocketEvents();
}

/**
 * Disconnect the socket.
 */
function disconnect() {
  _stopHeartbeat();
  if (_socket) {
    _socket.disconnect();
    _socket = null;
  }
  _connected = false;
  _reconnectAttempts = 0;
}

/**
 * Register a handler for a named event.
 *
 * @param {string}   eventName — Socket.IO event name
 * @param {Function} handler   — Callback function(data)
 */
function on(eventName, handler) {
  if (!_listeners.has(eventName)) {
    _listeners.set(eventName, new Set());
  }
  _listeners.get(eventName).add(handler);
}

/**
 * Remove a previously registered handler.
 *
 * @param {string}   eventName
 * @param {Function} handler
 */
function off(eventName, handler) {
  _listeners.get(eventName)?.delete(handler);
}

/**
 * Request an immediate statistics push from the server.
 * The server will respond with a "statistics_updated" event.
 */
function requestStats() {
  _emit('request_stats');
}

/**
 * Request the network topology from the server.
 * The server will respond with a "topology_init" event.
 */
function requestTopology() {
  _emit('request_topology');
}

/**
 * Returns whether the socket is currently connected.
 *
 * @returns {boolean}
 */
function isConnected() {
  return _connected;
}


// ── Internal Socket Event Binding ─────────────────────────────────────────────

function _bindSocketEvents() {
  if (!_socket) return;

  // ── Connection lifecycle ───────────────────────────────────────────────────
  _socket.on('connect', _onConnect);
  _socket.on('disconnect', _onDisconnect);
  _socket.on('connect_error', _onConnectError);

  // ── Pong (keepalive) ──────────────────────────────────────────────────────
  _socket.on('pong', _onPong);

  // ── Initial state ─────────────────────────────────────────────────────────
  _socket.on('topology_init',    (d) => _dispatch('topology_init', d));
  _socket.on('state_update',     (d) => _dispatch('state_update', d));

  // ── Statistics (every 1 second from server) ───────────────────────────────
  _socket.on('statistics_updated', (d) => _dispatch('statistics_updated', d));

  // ── Simulation lifecycle ──────────────────────────────────────────────────
  _socket.on('simulation_started', (d) => _dispatch('simulation_started', d));
  _socket.on('simulation_stopped', (d) => _dispatch('simulation_stopped', d));
  _socket.on('simulation_paused',  (d) => _dispatch('simulation_paused', d));
  _socket.on('simulation_resumed', (d) => _dispatch('simulation_resumed', d));

  // ── Packet events ─────────────────────────────────────────────────────────
  _socket.on('packet_created',   (d) => _dispatch('packet_created', d));
  _socket.on('packet_started',   (d) => _dispatch('packet_started', d));
  _socket.on('packet_delivered', (d) => _dispatch('packet_delivered', d));
  _socket.on('packet_blocked',   (d) => _dispatch('packet_blocked', d));
  _socket.on('packet_dropped',   (d) => _dispatch('packet_dropped', d));
  _socket.on('packet_forwarded', (d) => _dispatch('packet_forwarded', d));
  _socket.on('packet_at_switch', (d) => _dispatch('packet_at_switch', d));
  _socket.on('packet_at_controller', (d) => _dispatch('packet_at_controller', d));

  // ── ML Predictions ────────────────────────────────────────────────────────
  _socket.on('prediction_updated', (d) => _dispatch('prediction_updated', d));

  // ── Alerts ────────────────────────────────────────────────────────────────
  _socket.on('alert_triggered', (d) => _dispatch('alert_triggered', d));

  // ── Animation frames (ignored on mobile — too frequent for UI updates) ────
  // _socket.on('frame_update', ...) — intentionally not subscribed
}


// ── Connection Handlers ───────────────────────────────────────────────────────

function _onConnect() {
  _connected = true;
  _reconnectAttempts = 0;
  console.log('[Socket] Connected to API WebSocket server.');

  // Notify UI subscribers
  _dispatch('connection_change', { connected: true, status: 'online' });

  // Start heartbeat
  _startHeartbeat();
}

function _onDisconnect(reason) {
  _connected = false;
  console.warn('[Socket] Disconnected. Reason:', reason);

  _stopHeartbeat();

  // Notify UI subscribers
  _dispatch('connection_change', { connected: false, status: 'offline', reason });

  // Attempt reconnection unless server deliberately closed the connection
  if (reason !== 'io server disconnect') {
    _scheduleReconnect();
  }
}

function _onConnectError(err) {
  _connected = false;
  console.error('[Socket] Connection error:', err.message);

  _dispatch('connection_change', { connected: false, status: 'offline', error: err.message });

  _scheduleReconnect();
}

function _onPong(data) {
  // Keepalive acknowledged
  _dispatch('pong', data);
}


// ── Reconnection ──────────────────────────────────────────────────────────────

function _scheduleReconnect() {
  if (_reconnectAttempts >= MAX_RECONNECT_ATTEMPTS) {
    console.error('[Socket] Max reconnection attempts reached. Giving up.');
    _dispatch('connection_lost', { permanent: true });
    return;
  }

  _reconnectAttempts++;

  // Exponential backoff: 1s, 2s, 4s, 8s, 8s (capped)
  const delay = Math.min(
    RECONNECT_BASE_DELAY_MS * Math.pow(2, _reconnectAttempts - 1),
    8000
  );

  console.log(`[Socket] Reconnect attempt ${_reconnectAttempts} in ${delay}ms...`);
  _dispatch('reconnecting', { attempt: _reconnectAttempts, delay });

  setTimeout(() => {
    if (_connected) return; // Already reconnected somehow

    // Destroy old socket and create new one
    if (_socket) {
      _socket.removeAllListeners();
      _socket.disconnect();
      _socket = null;
    }
    connect();
  }, delay);
}


// ── Heartbeat ─────────────────────────────────────────────────────────────────

function _startHeartbeat() {
  _stopHeartbeat();
  _heartbeatTimer = setInterval(() => {
    if (_connected && _socket) {
      _emit('ping', { ts: Date.now() });
    }
  }, HEARTBEAT_INTERVAL_MS);
}

function _stopHeartbeat() {
  if (_heartbeatTimer) {
    clearInterval(_heartbeatTimer);
    _heartbeatTimer = null;
  }
}


// ── Event Dispatch ────────────────────────────────────────────────────────────

/**
 * Dispatch an event to all registered handlers.
 *
 * @param {string} eventName
 * @param {*}      data
 */
function _dispatch(eventName, data) {
  const handlers = _listeners.get(eventName);
  if (!handlers || handlers.size === 0) return;
  for (const handler of handlers) {
    try {
      handler(data);
    } catch (err) {
      console.error(`[Socket] Handler error for event "${eventName}":`, err);
    }
  }
}

/**
 * Safely emit a client → server event.
 *
 * @param {string} eventName
 * @param {*}      [data]
 */
function _emit(eventName, data) {
  if (!_socket || !_connected) {
    console.warn(`[Socket] Cannot emit "${eventName}" — not connected.`);
    return;
  }
  try {
    _socket.emit(eventName, data);
  } catch (err) {
    console.error(`[Socket] Emit error for "${eventName}":`, err);
  }
}


// ── Export ────────────────────────────────────────────────────────────────────

window.MobileSocket = {
  connect,
  disconnect,
  on,
  off,
  isConnected,
  requestStats,
  requestTopology,
};

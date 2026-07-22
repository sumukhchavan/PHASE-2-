'use strict';
/**
 * websocket.js — Socket.IO client manager.
 *
 * Connects to the Flask-SocketIO server, handles all incoming events,
 * and routes them to the appropriate module (Dashboard, TopologyCanvas,
 * ChartsManager, LiveLog, AlertPanel).
 *
 * Exposes WS.emit(event, data) for sending to the server.
 */

const WS = (() => {

  let _socket = null;
  let _connected = false;

  // ── Connect ─────────────────────────────────────────────────────────────────

  function connect() {
    _socket = io(window.location.origin, {
      transports: ['polling', 'websocket'],   // polling first → upgrade to WS
      reconnectionDelay:      1000,
      reconnectionDelayMax:   5000,
      reconnectionAttempts:   Infinity,
    });

    // ── Connection lifecycle ─────────────────────────────────────────────────
    _socket.on('connect', () => {
      _connected = true;
      console.log('[WS] Connected:', _socket.id);
      _hideDisconnectOverlay();
      Dashboard.onConnected();
    });

    _socket.on('disconnect', () => {
      _connected = false;
      console.warn('[WS] Disconnected');
      _showDisconnectOverlay();
      Dashboard.onDisconnected();
    });

    _socket.on('connect_error', (err) => {
      console.error('[WS] Connection error:', err.message);
    });

    // ── Initial state on connect ─────────────────────────────────────────────
    _socket.on('topology_init', (data) => {
      TopologyCanvas.loadTopology(data);
    });

    _socket.on('initial_logs', (logs) => {
      if (Array.isArray(logs)) {
        logs.slice().reverse().forEach(entry => LiveLog.append(entry));
      }
    });

    _socket.on('initial_alerts', (alerts) => {
      if (Array.isArray(alerts)) {
        alerts.slice().reverse().forEach(a => AlertPanel.add(a));
      }
    });

    // ── Live animation frame (100ms cadence) ─────────────────────────────────
    // Dashboard server emits 'animation_frame' (dashboard_manager.py line 297)
    _socket.on('animation_frame', (frame) => {
      TopologyCanvas.applyFrame(frame);
    });

    // ── Statistics update (1s cadence) ───────────────────────────────────
    // Dashboard server emits 'stats_update' (dashboard_manager.py line 307)
    _socket.on('stats_update', (stats) => {
      Dashboard.updateStats(stats);
      ChartsManager.update(stats);
      // ── Early Warning: feed live stats to risk engine ──
      if (typeof EarlyWarning !== 'undefined') EarlyWarning.onStatsUpdate(stats);
    });

    // ── State change ─────────────────────────────────────────────────────────
    _socket.on('state_update', (data) => {
      Dashboard.updateState(data.state);
    });

    // ── Packet lifecycle events ───────────────────────────────────────────────
    _socket.on('packet_created', (data) => {
      LiveLog.append({
        level:   'INFO',
        message: `Packet ${(data.packet_id||'').slice(0,6)} created [${data.packet_type}] ${data.source} → ${data.destination}`,
        ts:      Utils.formatTimestamp(),
      });
    });

    _socket.on('packet_at_switch', (data) => {
      LiveLog.append({
        level:   'INFO',
        message: `Packet ${(data.packet_id||'').slice(0,6)} arrived at ${data.node_id}`,
        ts:      Utils.formatTimestamp(),
      });
    });

    _socket.on('packet_at_controller', (data) => {
      LiveLog.append({
        level:   'INFO',
        message: `Packet ${(data.packet_id||'').slice(0,6)} at Controller [conf=${(data.confidence||0).toFixed(2)}]`,
        ts:      Utils.formatTimestamp(),
      });
      // ── Control Plane: highlight ML Detector on every controller visit ──
      ControlPlane.onPacketAtController(data);
    });

    _socket.on('packet_delivered', (data) => {
      LiveLog.append({
        level:   'SUCCESS',
        message: `Packet ${(data.packet_id||'').slice(0,6)} DELIVERED in ${(data.lifetime_ms||0).toFixed(1)}ms`,
        ts:      Utils.formatTimestamp(),
      });
    });

    _socket.on('packet_blocked', (data) => {
      const msg = `Packet ${(data.packet_id||'').slice(0,6)} BLOCKED at ${data.node_id} [${data.packet_type}] from ${data.src_ip}`;
      LiveLog.append({ level: 'ALERT', message: msg, ts: Utils.formatTimestamp() });
      AlertPanel.add({
        type:       'DDOS_BLOCKED',
        message:    `DDoS Blocked — ${data.packet_type} from ${data.src_ip}`,
        confidence: data.confidence,
        ts:         Utils.formatTimestamp(),
      });
      ChartsManager.pushConfidence(data.confidence || 0);
      // Flash topology canvas red briefly
      TopologyCanvas.flashAttack();
      // ── XAI: auto-explain this attack after a short delay ────────────────
      if (typeof XAIPanel !== 'undefined') {
        setTimeout(() => XAIPanel.fetchLatest(data.packet_type || 'SYN_FLOOD'), 400);
      }
      // ── Mitigation status: instantly show BLOCKED ─────────────────────────
      _updateMitigationStatus('blocked', data.src_ip, data.packet_type, data.confidence);
      // ── Control Plane: animate full detection → block pipeline ───────────
      ControlPlane.onPacketBlocked(data);
      // ── Early Warning: register this block event in sliding window ─────
      if (typeof EarlyWarning !== 'undefined') EarlyWarning.onPacketBlocked(data);
    });


    // ── Simulation lifecycle ─────────────────────────────────────────────────
    // Dashboard server emits 'sim_started', 'sim_stopped', etc. (dashboard_manager.py)
    _socket.on('sim_started', (data) => {
      Dashboard.updateState('RUNNING');
      LiveLog.append({ level: 'SUCCESS', message: `Simulation STARTED — mode: ${(data && data.mode) || '?'}`, ts: Utils.formatTimestamp() });
    });

    _socket.on('sim_stopped', (data) => {
      Dashboard.updateState('STOPPED');
      LiveLog.append({ level: 'INFO', message: 'Simulation STOPPED', ts: Utils.formatTimestamp() });
      if (typeof EarlyWarning !== 'undefined') EarlyWarning.reset();
    });

    _socket.on('sim_paused', () => {
      Dashboard.updateState('PAUSED');
      LiveLog.append({ level: 'INFO', message: 'Simulation PAUSED', ts: Utils.formatTimestamp() });
    });

    _socket.on('sim_resumed', () => {
      Dashboard.updateState('RUNNING');
      LiveLog.append({ level: 'INFO', message: 'Simulation RESUMED', ts: Utils.formatTimestamp() });
    });

    // ── Alerts ───────────────────────────────────────────────────────────────
    _socket.on('new_alert', (alert) => {
      AlertPanel.add(alert);
    });

    // ── Control results ───────────────────────────────────────────────────────
    _socket.on('control_result', (data) => {
      console.log('[WS] control_result:', data);
    });

    _socket.on('trigger_result', (data) => {
      if (data.success) {
        LiveLog.append({ level: 'SUCCESS', message: `Triggered ${data.created} packet(s)`, ts: Utils.formatTimestamp() });
      } else {
        LiveLog.append({ level: 'WARNING', message: `Trigger failed: ${data.error}`, ts: Utils.formatTimestamp() });
      }
    });
  }

  // ── Public emit ─────────────────────────────────────────────────────────────

  function emit(event, data) {
    if (_socket && _connected) {
      _socket.emit(event, data || {});
    } else {
      console.warn('[WS] emit() called while disconnected:', event);
    }
  }

  // ── Mitigation Status ───────────────────────────────────────────────────────

  let _mitigationResetTimer = null;

  function _updateMitigationStatus(action, srcIp, ptype, confidence) {
    const badge      = document.getElementById('mitigation-status');
    const lastAction = document.getElementById('mitigation-last-action');
    const srcIpEl   = document.getElementById('mitigation-src-ip');

    if (action === 'blocked') {
      if (badge) {
        badge.textContent = '🚫 Blocked';
        badge.className   = 'badge-neon red';
        badge.style.fontSize = '11px';
        badge.style.padding  = '2px 10px';
      }
      if (lastAction) {
        const conf = confidence ? ` (${(confidence * 100).toFixed(0)}%)` : '';
        lastAction.textContent = `${ptype || 'ATTACK'}${conf} · ${Utils.formatTimestamp()}`;
      }
      if (srcIpEl) {
        srcIpEl.textContent = srcIp || '—';
      }

      // Auto-reset badge to "Allowed" after 4 seconds of no new attacks
      if (_mitigationResetTimer) clearTimeout(_mitigationResetTimer);
      _mitigationResetTimer = setTimeout(() => {
        if (badge) {
          badge.textContent = '✅ Allowed';
          badge.className   = 'badge-neon green';
          badge.style.fontSize = '11px';
          badge.style.padding  = '2px 10px';
        }
      }, 4000);
    }
  }

  // ── Disconnect overlay helpers ───────────────────────────────────────────────

  function _showDisconnectOverlay() {
    const el = document.getElementById('disconnect-overlay');
    if (el) el.style.display = 'flex';
  }

  function _hideDisconnectOverlay() {
    const el = document.getElementById('disconnect-overlay');
    if (el) el.style.display = 'none';
  }

  // ── Status ────────────────────────────────────────────────────────────────────

  function isConnected() { return _connected; }

  return { connect, emit, isConnected };
})();

// ── ControlPlane — drives the Control Plane visualization panel ─────────────
const ControlPlane = (() => {

  // Timers for auto-reset
  let _mlResetTimer    = null;
  let _ctrlResetTimer  = null;
  let _flowResetTimer  = null;

  // ── Helpers ──────────────────────────────────────────────────────────────

  function _el(id) { return document.getElementById(id); }

  function _setText(id, text) {
    const el = _el(id);
    if (el) el.textContent = text;
  }

  function _addClass(id, cls) {
    const el = _el(id);
    if (el) el.classList.add(cls);
  }

  function _removeClass(id, cls) {
    const el = _el(id);
    if (el) el.classList.remove(cls);
  }

  function _fireArrowDot(dotId, extraClass) {
    const dot = _el(dotId);
    if (!dot) return;
    // Remove then re-add class to restart animation
    dot.classList.remove('cp-dot-travel', 'cp-dot-rule');
    void dot.offsetWidth; // force reflow
    dot.classList.add(extraClass || 'cp-dot-travel');
    setTimeout(() => dot.classList.remove('cp-dot-travel', 'cp-dot-rule'), 1000);
  }

  // ── packet_at_controller: ML Detector lights up ──────────────────────────

  function onPacketAtController(data) {
    const conf     = data.confidence || 0;
    const isAttack = data.packet_type && data.packet_type !== 'NORMAL';

    if (!isAttack || conf < 0.1) return;  // only highlight on suspicious packets

    // 1. Highlight ML Detector node
    _addClass('cp-node-ml', 'cp-alert');
    _setText('cp-ml-status', `Analysing… ${(conf * 100).toFixed(0)}%`);
    _setText('cp-detection-status', '⚡ Detecting');
    const badge = _el('cp-detection-status');
    if (badge) { badge.className = 'badge-neon orange'; }

    // 2. Reset ML node after 2.5s
    if (_mlResetTimer) clearTimeout(_mlResetTimer);
    _mlResetTimer = setTimeout(() => {
      _removeClass('cp-node-ml', 'cp-alert');
      _setText('cp-ml-status', 'Monitoring');
      const b = _el('cp-detection-status');
      if (b) { b.className = 'badge-neon grey'; b.textContent = 'Idle'; }
    }, 2500);
  }

  // ── packet_blocked: animate the full detection pipeline ──────────────────

  function onPacketBlocked(data) {
    const ptype = data.packet_type || 'ATTACK';
    const conf  = data.confidence  || 0;
    const srcIp = data.src_ip      || '?';

    // Step 0: update status bar immediately
    _setText('cp-last-attack-type', ptype.replace('_', ' '));
    _setText('cp-last-confidence',  `${(conf * 100).toFixed(0)}%`);
    _setText('cp-blocked-from',     srcIp);
    _setText('cp-flow-rule-text',   `DROP src=${srcIp}`);

    // Step 1 (t=0): ML Detector alert glow
    _addClass('cp-node-ml', 'cp-alert');
    _setText('cp-ml-status', `🔴 ${ptype.replace('_',' ')} DETECTED`);
    _setText('cp-detection-status', '🔴 Attack');
    const detBadge = _el('cp-detection-status');
    if (detBadge) detBadge.className = 'badge-neon red';

    // Activate alert arrow (ML → Controller)
    _addClass('cp-arrow-ml-ctrl', 'cp-active-arrow');
    _setText('cp-arrow-ml-label', '⚡ Alert Sent');

    // Step 2 (t=500ms): alert dot travels ML → Controller
    setTimeout(() => {
      _fireArrowDot('cp-dot-alert', 'cp-dot-travel');
    }, 500);

    // Step 3 (t=1100ms): Controller activates
    setTimeout(() => {
      _addClass('cp-node-ctrl', 'cp-active-ctrl');
      _setText('cp-ctrl-status', '🟣 Processing');
      // Start rule arrow
      _addClass('cp-arrow-ctrl-sw', 'cp-rule-arrow');
      _setText('cp-arrow-ctrl-label', '📋 Flow Rule');
      // Rule dot travels Controller → Flow Manager
      _fireArrowDot('cp-dot-rule', 'cp-dot-rule');
    }, 1100);

    // Step 4 (t=2000ms): Flow Rule Manager activates — block confirmed
    setTimeout(() => {
      _addClass('cp-node-flow', 'cp-blocked');
      _setText('cp-flow-status', '🔒 BLOCKED');
      _setText('cp-mitigation-result', '✅ Attack Blocked');
      const mit = _el('cp-mitigation-result');
      if (mit) mit.style.color = '#FF9100';
      _setText('cp-controller-status', '● Active');
    }, 2000);

    // Step 5 (t=5000ms): reset all nodes back to idle
    if (_mlResetTimer)   clearTimeout(_mlResetTimer);
    if (_ctrlResetTimer) clearTimeout(_ctrlResetTimer);
    if (_flowResetTimer) clearTimeout(_flowResetTimer);

    _mlResetTimer = setTimeout(() => {
      _removeClass('cp-node-ml', 'cp-alert');
      _removeClass('cp-arrow-ml-ctrl', 'cp-active-arrow');
      _setText('cp-ml-status', 'Monitoring');
      _setText('cp-arrow-ml-label', '⚡ Alert');
      const b = _el('cp-detection-status');
      if (b) { b.className = 'badge-neon grey'; b.textContent = 'Idle'; }
    }, 5000);

    _ctrlResetTimer = setTimeout(() => {
      _removeClass('cp-node-ctrl', 'cp-active-ctrl');
      _removeClass('cp-arrow-ctrl-sw', 'cp-rule-arrow');
      _setText('cp-ctrl-status', 'Ready');
      _setText('cp-arrow-ctrl-label', '📋 Flow Rule');
    }, 5500);

    _flowResetTimer = setTimeout(() => {
      _removeClass('cp-node-flow', 'cp-blocked');
      _setText('cp-flow-status', 'Standby');
      const mit = _el('cp-mitigation-result');
      if (mit) { mit.textContent = '—'; mit.style.color = '#43A047'; }
    }, 6000);
  }

  return { onPacketAtController, onPacketBlocked };
})();

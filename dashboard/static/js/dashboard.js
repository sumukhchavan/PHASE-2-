'use strict';
/**
 * dashboard.js — Master entry point.
 *
 * Initialises all modules in order, wires UI controls to WS events,
 * updates all DOM panels from incoming data.
 *
 * Modules initialised here:
 *   1. ChartsManager.init()
 *   2. TopologyCanvas.init()
 *   3. WS.connect()
 *   4. Clock ticker
 *   5. Control button event listeners
 */

// ── LiveLog ────────────────────────────────────────────────────────────────────
const LiveLog = (() => {
  const MAX = 200;
  let _list = null;

  function _getList() {
    if (!_list) _list = document.getElementById('log-list');
    return _list;
  }

  function append(entry) {
    const list = _getList();
    if (!list) return;

    const item = document.createElement('div');
    item.className = `log-item ${entry.level || 'INFO'}`;
    item.innerHTML =
      `<span class="log-ts">${entry.ts || Utils.formatTimestamp()}</span>` +
      `<span class="log-level">${entry.level || 'INFO'}</span>` +
      `<span class="log-msg">${_escape(entry.message || '')}</span>`;

    // Prepend (newest at top)
    list.insertBefore(item, list.firstChild);

    // Cap at MAX entries
    while (list.children.length > MAX) {
      list.removeChild(list.lastChild);
    }
  }

  function clear() {
    const list = _getList();
    if (list) list.innerHTML = '';
  }

  function _escape(str) {
    return String(str)
      .replace(/&/g,'&amp;')
      .replace(/</g,'&lt;')
      .replace(/>/g,'&gt;');
  }

  return { append, clear };
})();

// ── AlertPanel ────────────────────────────────────────────────────────────────
const AlertPanel = (() => {
  const MAX = 50;
  let _list = null;
  let _badge = null;
  let _count = 0;

  function _getList() {
    if (!_list) _list = document.getElementById('alert-list');
    return _list;
  }

  function add(alert) {
    const list = _getList();
    if (!list) return;
    _count++;

    // Update badge
    _badge = _badge || document.getElementById('alert-badge');
    if (_badge) {
      _badge.textContent = _count;
      _badge.style.display = 'inline';
    }

    const item = document.createElement('div');
    item.className = 'alert-item';
    item.innerHTML =
      `<span class="alert-icon">🔴</span>` +
      `<div class="alert-body">` +
        `<div class="alert-msg">${_escape(alert.message || 'Alert')}</div>` +
        `<div class="alert-meta">` +
          `${alert.ts || Utils.formatTimestamp()}` +
          `${alert.src_ip ? ' · ' + alert.src_ip : ''}` +
          `${alert.confidence ? ' · conf=' + (alert.confidence * 100).toFixed(1) + '%' : ''}` +
        `</div>` +
      `</div>`;

    list.insertBefore(item, list.firstChild);
    while (list.children.length > MAX) list.removeChild(list.lastChild);

    // Remove "no alerts" placeholder
    const empty = list.querySelector('.alert-empty');
    if (empty) empty.remove();
  }

  function clearCount() {
    _count = 0;
    if (_badge) { _badge.textContent = '0'; _badge.style.display = 'none'; }
  }

  function _escape(str) {
    return String(str).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
  }

  return { add, clearCount };
})();

// ── Dashboard (main controller) ───────────────────────────────────────────────
const Dashboard = (() => {

  let _state = 'IDLE';

  // ── Stat element IDs ──────────────────────────────────────────────────────
  const STAT_IDS = {
    packets_created:    'stat-created',
    packets_delivered:  'stat-delivered',
    packets_blocked:    'stat-blocked',
    packets_dropped:    'stat-dropped',
    packets_in_flight:  'stat-inflight',
    packets_waiting:    'stat-waiting',
    packets_per_second: 'stat-pps',
    bytes_per_second:   'stat-bps',
    avg_delay_ms:       'stat-delay',
    uptime_fmt:         'stat-uptime',
  };

  // ── Init ──────────────────────────────────────────────────────────────────
  function init() {
    // 1. Charts
    ChartsManager.init();

    // 2. Topology canvas
    const topology = window.__INITIAL_TOPOLOGY__ || null;
    TopologyCanvas.init('topology-canvas', topology);

    // 3. Clock
    _startClock();

    // 4. UI controls
    _bindControls();

    // 5. WebSocket (last — after all listeners are ready)
    WS.connect();

    console.log('[Dashboard] Initialised.');
  }

  // ── Clock ─────────────────────────────────────────────────────────────────
  function _startClock() {
    const el = document.getElementById('clock');
    function tick() { if (el) el.textContent = Utils.clockString(); }
    tick();
    setInterval(tick, 1000);
  }

  // ── UI Controls ──────────────────────────────────────────────────────────
  function _bindControls() {
    // Simulation buttons
    _on('btn-start',   'click', () => {
      const mode = document.getElementById('mode-select')?.value || 'SEND_50';
      WS.emit('start_sim', { mode });
    });
    _on('btn-stop',    'click', () => WS.emit('stop_sim', {}));
    _on('btn-pause',   'click', () => WS.emit('pause_sim', {}));
    _on('btn-resume',  'click', () => WS.emit('resume_sim', {}));
    _on('btn-reset',   'click', () => WS.emit('reset_sim', {}));
    _on('btn-attack',  'click', () => WS.emit('start_sim', { mode: 'ATTACK' }));

    // Manual packet trigger
    _on('btn-trigger', 'click', () => {
      const count = parseInt(document.getElementById('trigger-count')?.value || '10');
      const type  = document.getElementById('trigger-type')?.value || 'NORMAL';
      WS.emit('trigger_packets', { count, packet_type: type });
    });

    // Sidebar toggle (mobile)
    _on('sidebar-toggle', 'click', () => {
      const sb = document.getElementById('sidebar');
      if (sb) sb.classList.toggle('open');
    });

    // Sidebar nav items
    document.querySelectorAll('.sidebar-nav-item').forEach(item => {
      item.addEventListener('click', () => {
        document.querySelectorAll('.sidebar-nav-item').forEach(i => i.classList.remove('active'));
        item.classList.add('active');
        // Scroll to section
        const target = item.dataset.target;
        if (target) {
          const el = document.getElementById(target);
          if (el) el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    });

    // Clear log button
    _on('btn-clear-log', 'click', () => LiveLog.clear());

    // Clear alerts button
    _on('btn-clear-alerts', 'click', () => {
      const list = document.getElementById('alert-list');
      if (list) list.innerHTML = '<div class="alert-empty">No active alerts</div>';
      AlertPanel.clearCount();
    });
  }

  function _on(id, event, handler) {
    const el = document.getElementById(id);
    if (el) el.addEventListener(event, handler);
  }

  // ── Stats Update ──────────────────────────────────────────────────────────
  function updateStats(stats) {
    if (!stats) return;

    // Stat cards
    Utils.setTextFlash('stat-created',   Utils.formatNumber(stats.packets_created));
    Utils.setTextFlash('stat-delivered', Utils.formatNumber(stats.packets_delivered));
    Utils.setTextFlash('stat-blocked',   Utils.formatNumber(stats.packets_blocked));
    Utils.setTextFlash('stat-dropped',   Utils.formatNumber(stats.packets_dropped));
    Utils.setTextFlash('stat-inflight',  Utils.formatNumber(stats.packets_in_flight));
    Utils.setTextFlash('stat-waiting',   Utils.formatNumber(stats.packets_waiting));
    Utils.setText('stat-pps',     Utils.formatRate(stats.packets_per_second));
    Utils.setText('stat-bps',     Utils.formatBytes(stats.bytes_per_second) + '/s');
    Utils.setText('stat-delay',   (stats.avg_delay_ms || 0).toFixed(1) + ' ms');
    Utils.setText('stat-uptime',  stats.uptime_fmt || '0s');
    Utils.setText('stat-total-bytes', stats.total_bytes_fmt || '0 B');

    // System panel
    if (stats.system) {
      _updateSystem(stats.system);
    }

    // Prediction panel — use blocked ratio as attack probability
    const total   = (stats.packets_created || 1);
    const blocked = stats.packets_blocked || 0;
    const attackProb = Utils.clamp(blocked / total, 0, 1);
    _updatePrediction(attackProb, blocked > 0);

    // Navbar pps
    Utils.setText('nav-pps',   Utils.formatRate(stats.packets_per_second));
    Utils.setText('nav-state', stats.simulation_state || 'IDLE');
  }

  function _updateSystem(sys) {
    const cpu = sys.cpu_percent || 0;
    const ram = sys.ram_percent || 0;

    Utils.setText('sys-cpu',     cpu.toFixed(1) + '%');
    Utils.setText('sys-ram',     ram.toFixed(1) + '%');
    Utils.setText('sys-ram-gb',  `${sys.ram_used_gb || 0} / ${sys.ram_total_gb || 0} GB`);

    const cpuBar = document.getElementById('cpu-bar');
    if (cpuBar) {
      cpuBar.style.width = cpu + '%';
      cpuBar.className = 'usage-bar' + (cpu > 80 ? ' high' : cpu > 50 ? ' medium' : '');
    }

    const ramBar = document.getElementById('ram-bar');
    if (ramBar) {
      ramBar.style.width = ram + '%';
      ramBar.className = 'usage-bar' + (ram > 80 ? ' high' : ram > 60 ? ' medium' : '');
    }
  }

  function _updatePrediction(prob, isAttack) {
    const bar    = document.getElementById('confidence-bar');
    const status = document.getElementById('prediction-status');
    const probEl = document.getElementById('prediction-prob');

    if (bar) {
      bar.style.width = (prob * 100) + '%';
      bar.className   = 'confidence-bar' + (isAttack ? ' attack' : '');
    }
    if (status) {
      status.textContent  = isAttack ? '⚠ ATTACK DETECTED' : '✓ NORMAL TRAFFIC';
      status.className    = 'prediction-status ' + (isAttack ? 'attack' : 'normal');
    }
    if (probEl) {
      probEl.textContent = (prob * 100).toFixed(1) + '%';
    }

    // Toggle attack border glow on topology
    const topoPanel = document.getElementById('topology-panel');
    if (topoPanel) {
      if (isAttack) topoPanel.classList.add('attack-mode-glow');
      else          topoPanel.classList.remove('attack-mode-glow');
    }
  }

  // ── State Update ──────────────────────────────────────────────────────────
  function updateState(state) {
    _state = state;

    Utils.setText('nav-state', state);

    const stateEl = document.getElementById('sim-state-badge');
    if (stateEl) {
      stateEl.textContent = state;
      stateEl.className   = 'badge-neon ' + _stateColor(state);
    }

    // Enable/disable buttons
    const running = state === 'RUNNING';
    const paused  = state === 'PAUSED';
    const stopped = state === 'STOPPED' || state === 'IDLE';

    _setDisabled('btn-start',  running);
    _setDisabled('btn-stop',   stopped);
    _setDisabled('btn-pause',  !running);
    _setDisabled('btn-resume', !paused);
    _setDisabled('btn-attack', running);
  }

  function _stateColor(state) {
    const map = { RUNNING: 'green', PAUSED: 'orange', STOPPED: 'grey', IDLE: 'grey' };
    return map[state] || 'blue';
  }

  function _setDisabled(id, disabled) {
    const el = document.getElementById(id);
    if (el) el.disabled = disabled;
  }

  // ── WS callbacks ──────────────────────────────────────────────────────────
  function onConnected() {
    const dot = document.getElementById('conn-dot');
    const lbl = document.getElementById('conn-label');
    if (dot) dot.className = 'pulse-dot green';
    if (lbl) lbl.textContent = 'Connected';
  }

  function onDisconnected() {
    const dot = document.getElementById('conn-dot');
    const lbl = document.getElementById('conn-label');
    if (dot) dot.className = 'pulse-dot red';
    if (lbl) lbl.textContent = 'Disconnected';
  }

  return {
    init,
    updateStats,
    updateState,
    onConnected,
    onDisconnected,
  };
})();

// ── Bootstrap ─────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => Dashboard.init());

/**
 * mobile/static/js/mobile.js
 * ──────────────────────────
 * Main orchestrator for the Remote Mobile Controller.
 *
 * Responsibilities:
 *   - Bind all button click handlers
 *   - Wire MobileAPI calls with loading/success/error states
 *   - Coordinate MobileSocket, MobileStatus, and MobileUtils
 *   - Handle the Custom Simulation form
 *   - Manage global UI state (disable groups of buttons, etc.)
 *   - Run page initialisation sequence
 *
 * Architecture:
 *   mobile.js  ─→  MobileAPI    (REST calls)
 *              ─→  MobileSocket (WebSocket)
 *              ─→  MobileStatus (DOM updates from WS)
 *              ─→  MobileUtils  (UI helpers)
 *
 * This file contains NO business logic — it only coordinates the
 * existing API calls and UI layer.
 */

'use strict';

// ── Shorthand aliases ─────────────────────────────────────────────────────────
const API    = window.MobileAPI;
const Socket = window.MobileSocket;
const Status = window.MobileStatus;
const Utils  = window.MobileUtils;


// ── Button Element Registry ───────────────────────────────────────────────────

const Btns = {
  // Main controls
  start:    () => document.getElementById('btn-start'),
  pause:    () => document.getElementById('btn-pause'),
  resume:   () => document.getElementById('btn-resume'),
  stop:     () => document.getElementById('btn-stop'),
  reset:    () => document.getElementById('btn-reset'),

  // Packet controls
  pkt10:    () => document.getElementById('btn-pkt-10'),
  pkt50:    () => document.getElementById('btn-pkt-50'),
  pkt100:   () => document.getElementById('btn-pkt-100'),
  pkt500:   () => document.getElementById('btn-pkt-500'),
  pkt1000:  () => document.getElementById('btn-pkt-1000'),

  // Attack controls
  ddos:     () => document.getElementById('btn-ddos'),
  synFlood: () => document.getElementById('btn-syn'),
  udpFlood: () => document.getElementById('btn-udp'),
  icmpFlood:() => document.getElementById('btn-icmp'),
  stopAtk:  () => document.getElementById('btn-stop-attack'),

  // Custom sim
  customSend: () => document.getElementById('btn-custom-send'),

  // Refresh
  refresh:  () => document.getElementById('btn-refresh'),
};


// ── Generic Command Runner ────────────────────────────────────────────────────

/**
 * Execute an API command with full loading/success/error UX.
 *
 * @param {HTMLButtonElement} btn       — the button element
 * @param {Function}          apiFn    — async function that returns API response
 * @param {string}            successMsg
 * @param {string}            [logLevel='INFO']
 */
async function runCommand(btn, apiFn, successMsg, logLevel = 'INFO') {
  if (!btn || btn.disabled) return;

  Utils.triggerRipple(btn);
  Utils.setButtonLoading(btn, true);

  try {
    const res = await apiFn();

    if (res?.success) {
      Utils.showToast(successMsg, 'success', 3000);
      Status.addLogEntry(logLevel, successMsg);
    } else {
      const errMsg = res?.error || res?.message || 'Command failed';
      Utils.showToast(errMsg, 'error', 4000);
      Status.addLogEntry('ERROR', errMsg);
      Utils.triggerErrorShake(btn);
    }
  } catch (err) {
    const errMsg = `Error: ${err.message || 'Unknown error'}`;
    Utils.showToast(errMsg, 'error', 4000);
    Status.addLogEntry('ERROR', errMsg);
    Utils.triggerErrorShake(btn);
  } finally {
    Utils.setButtonLoading(btn, false);
    Utils.cooldownButton(btn, 1200);  // prevent double-tap
  }
}


// ── Main Simulation Controls ──────────────────────────────────────────────────

function bindMainControls() {

  // ▶ Start Simulation
  Btns.start()?.addEventListener('click', async function () {
    const modeSelect = document.getElementById('start-mode-select');
    const mode = modeSelect?.value || 'SEND_50';
    await runCommand(
      this,
      () => API.startSimulation(mode),
      `Simulation started — mode: ${mode}`,
      'SUCCESS'
    );
  });

  // ⏸ Pause Simulation
  Btns.pause()?.addEventListener('click', async function () {
    await runCommand(
      this,
      () => API.pauseSimulation(),
      'Simulation paused',
      'INFO'
    );
  });

  // ▶ Resume Simulation
  Btns.resume()?.addEventListener('click', async function () {
    await runCommand(
      this,
      () => API.resumeSimulation(),
      'Simulation resumed',
      'SUCCESS'
    );
  });

  // ⏹ Stop Simulation
  Btns.stop()?.addEventListener('click', async function () {
    await runCommand(
      this,
      () => API.stopSimulation(),
      'Simulation stopped',
      'INFO'
    );
  });

  // 🔄 Reset Simulation
  Btns.reset()?.addEventListener('click', async function () {
    await runCommand(
      this,
      () => API.resetSimulation(),
      'Simulation reset to IDLE',
      'INFO'
    );
  });
}


// ── Packet Controls ───────────────────────────────────────────────────────────

function bindPacketControls() {
  const packetCounts = [
    { btnFn: Btns.pkt10,   count: 10  },
    { btnFn: Btns.pkt50,   count: 50  },
    { btnFn: Btns.pkt100,  count: 100 },
    { btnFn: Btns.pkt500,  count: 100 },   // API cap is 100; 500 sends 5 batches
    { btnFn: Btns.pkt1000, count: 100 },   // API cap is 100; 1000 sends 10 batches
  ];

  const displayCounts = [10, 50, 100, 500, 1000];

  packetCounts.forEach(({ btnFn, count }, idx) => {
    const displayCount = displayCounts[idx];
    const btn = btnFn();
    if (!btn) return;

    btn.addEventListener('click', async function () {
      Utils.triggerRipple(this);
      Utils.setButtonLoading(this, true);

      try {
        // For 500 and 1000, send multiple batches of 100
        const batches = Math.ceil(displayCount / 100);
        let totalCreated = 0;
        let lastRes;

        for (let i = 0; i < batches; i++) {
          const batchCount = Math.min(100, displayCount - totalCreated);
          lastRes = await API.sendPackets(batchCount);
          if (lastRes?.success) {
            totalCreated += lastRes?.data?.created || batchCount;
          }
          // Small delay between batches to avoid flooding
          if (i < batches - 1) await new Promise(r => setTimeout(r, 150));
        }

        if (lastRes?.success || totalCreated > 0) {
          const msg = `${totalCreated} packets injected`;
          Utils.showToast(msg, 'success', 2500);
          Status.addLogEntry('SUCCESS', msg);
        } else {
          const err = lastRes?.error || 'Failed to send packets';
          Utils.showToast(err, 'error', 3500);
          Status.addLogEntry('ERROR', err);
          Utils.triggerErrorShake(this);
        }
      } catch (err) {
        Utils.showToast(`Error: ${err.message}`, 'error', 4000);
        Utils.triggerErrorShake(this);
      } finally {
        Utils.setButtonLoading(this, false);
        Utils.cooldownButton(this, 1500);
      }
    });
  });
}


// ── Attack Controls ───────────────────────────────────────────────────────────

function bindAttackControls() {
  const attackBtns = [
    { btnFn: Btns.ddos,     type: 'SYN_FLOOD', label: 'DDoS Attack' },
    { btnFn: Btns.synFlood, type: 'SYN_FLOOD', label: 'SYN Flood' },
    { btnFn: Btns.udpFlood, type: 'UDP_FLOOD', label: 'UDP Flood' },
    { btnFn: Btns.icmpFlood,type: 'ICMP_FLOOD', label: 'ICMP Flood' },
  ];

  attackBtns.forEach(({ btnFn, type, label }) => {
    const btn = btnFn();
    if (!btn) return;

    btn.addEventListener('click', async function () {
      Utils.triggerRipple(this);
      Utils.setButtonLoading(this, true);

      // Add pulsing animation to show attack is active
      this.classList.add('active-attack');

      try {
        const res = await API.triggerAttack(type, 50);

        if (res?.success) {
          const created = res?.data?.created || 50;
          const msg = `${label} triggered — ${created} attack packets`;
          Utils.showToast(`🚨 ${msg}`, 'error', 4000);
          Status.addLogEntry('ALERT', msg);
        } else {
          const err = res?.error || `Failed to trigger ${label}`;
          Utils.showToast(err, 'error', 3500);
          Status.addLogEntry('ERROR', err);
          Utils.triggerErrorShake(this);
        }
      } catch (err) {
        Utils.showToast(`Error: ${err.message}`, 'error', 4000);
        Utils.triggerErrorShake(this);
      } finally {
        Utils.setButtonLoading(this, false);
        Utils.cooldownButton(this, 2000);
        setTimeout(() => this?.classList.remove('active-attack'), 3000);
      }
    });
  });

  // 🛑 Stop Attack — pauses simulation
  Btns.stopAtk()?.addEventListener('click', async function () {
    await runCommand(
      this,
      () => API.pauseSimulation(),
      'Attack halted — simulation paused',
      'INFO'
    );
  });
}


// ── Custom Simulation Form ────────────────────────────────────────────────────

function bindCustomSimForm() {
  const btn = Btns.customSend();
  if (!btn) return;

  btn.addEventListener('click', async function () {
    // Read form values
    const countInput  = document.getElementById('custom-count');
    const srcSelect   = document.getElementById('custom-source');
    const dstSelect   = document.getElementById('custom-destination');
    const typeSelect  = document.getElementById('custom-packet-type');
    const modeSelect  = document.getElementById('custom-mode');

    const count       = parseInt(countInput?.value || '10');
    const source      = srcSelect?.value   || 'host_a';
    const destination = dstSelect?.value   || 'server';
    const packetType  = typeSelect?.value  || 'NORMAL';
    const mode        = modeSelect?.value  || 'SEND_50';

    // Validate count
    if (isNaN(count) || count < 1 || count > 100) {
      Utils.showToast('Packet count must be 1–100', 'warning', 3000);
      Utils.triggerErrorShake(countInput);
      return;
    }

    Utils.triggerRipple(this);
    Utils.setButtonLoading(this, true);

    try {
      // Start simulation first if idle
      if (Status.getCurrentState() === 'IDLE') {
        await API.startSimulation(mode);
        await new Promise(r => setTimeout(r, 300));
      }

      const res = await API.sendCustomPackets({
        count,
        source,
        destination,
        packetType,
        confidence: packetType === 'NORMAL' ? 0.0 : 0.97,
      });

      if (res?.success) {
        const created = res?.data?.created || count;
        const msg = `Custom: ${created}× ${packetType} — ${source} → ${destination}`;
        Utils.showToast(msg, 'success', 3000);
        Status.addLogEntry('SUCCESS', msg);
      } else {
        const err = res?.error || 'Custom send failed';
        Utils.showToast(err, 'error', 3500);
        Status.addLogEntry('ERROR', err);
        Utils.triggerErrorShake(this);
      }
    } catch (err) {
      Utils.showToast(`Error: ${err.message}`, 'error', 4000);
      Utils.triggerErrorShake(this);
    } finally {
      Utils.setButtonLoading(this, false);
      Utils.cooldownButton(this, 1500);
    }
  });

  // Mode selector changes count input hint
  const modeSelect = document.getElementById('custom-mode');
  modeSelect?.addEventListener('change', function () {
    const modeCountHints = {
      'SEND_10':    10,
      'SEND_50':    50,
      'SEND_100':   100,
      'SEND_1000':  100, // API max
      'CONTINUOUS': 50,
      'ATTACK':     50,
      'DEMO':       20,
    };
    const hint = modeCountHints[this.value];
    const countInput = document.getElementById('custom-count');
    if (hint && countInput && !countInput._userEdited) {
      countInput.value = hint;
    }
  });

  // Track if user manually edited count
  const countInput = document.getElementById('custom-count');
  countInput?.addEventListener('input', function () {
    this._userEdited = true;
  });
}


// ── Refresh Button ────────────────────────────────────────────────────────────

function bindRefreshButton() {
  Btns.refresh()?.addEventListener('click', async function () {
    Utils.triggerRipple(this);
    Utils.setButtonLoading(this, true);
    try {
      await Status.refreshHealth();
      Socket.requestStats();
      Utils.showToast('Status refreshed', 'info', 2000);
    } finally {
      Utils.setButtonLoading(this, false);
    }
  });
}


// ── Log Feed Controls ─────────────────────────────────────────────────────────

function bindLogControls() {
  // Clear log button
  const clearBtn = document.getElementById('btn-clear-log');
  clearBtn?.addEventListener('click', function () {
    const feed = document.getElementById('log-feed');
    if (feed) feed.innerHTML = '';
    Utils.showToast('Log cleared', 'info', 1500);
  });
}


// ── Start Mode Quick Selector ─────────────────────────────────────────────────

function bindStartModeChips() {
  const chips = document.querySelectorAll('.mode-chip');
  const modeSelect = document.getElementById('start-mode-select');

  chips.forEach(chip => {
    chip.addEventListener('click', function () {
      // Remove active from all
      chips.forEach(c => c.classList.remove('active'));
      this.classList.add('active');

      const mode = this.dataset.mode;
      if (modeSelect) modeSelect.value = mode;
    });
  });
}


// ── Alert Banner Dismiss ──────────────────────────────────────────────────────

function bindAlertDismiss() {
  const dismissBtn = document.getElementById('btn-dismiss-alert');
  dismissBtn?.addEventListener('click', function () {
    const banner = document.getElementById('alert-banner');
    banner?.classList.remove('visible');
  });
}


// ── Page Initialisation ───────────────────────────────────────────────────────

async function init() {
  console.log('[Mobile] Remote Controller initialising...');

  // Read lazily so we get the fully-initialised objects (status.js may have
  // failed to define window.MobileStatus at parse time in older builds).
  const _Status = window.MobileStatus;
  const _Socket = window.MobileSocket;

  // 1. Start the live clock
  try { Utils.startLiveClock('live-clock'); } catch (e) { console.warn('[Mobile] Clock error:', e); }

  // 2. Connect WebSocket (non-blocking — REST buttons work without it)
  try { _Socket?.connect(); } catch (e) { console.warn('[Mobile] Socket connect error:', e); }

  // 3. Initialise status manager (subscribes to socket events)
  try { _Status?.init(); } catch (e) { console.warn('[Mobile] Status init error:', e); }

  // 4. Bind all button handlers — always runs regardless of WS/Status state
  bindMainControls();
  bindPacketControls();
  bindAttackControls();
  bindCustomSimForm();
  bindRefreshButton();
  bindLogControls();
  bindStartModeChips();
  bindAlertDismiss();

  // 5. Initial stats pull via REST (in case WebSocket takes a moment)
  setTimeout(async () => {
    try {
      const res = await API.getStatisticsSummary();
      if (res?.success && res?.data) {
        const s = res.data;
        Utils.updateStatEl('stat-created',   Utils.formatNumber(s.packets_sent      || 0));
        Utils.updateStatEl('stat-delivered', Utils.formatNumber(s.packets_delivered || 0));
        Utils.updateStatEl('stat-blocked',   Utils.formatNumber(s.packets_blocked   || 0));
        Utils.updateStatEl('stat-pps',       (parseFloat(s.packets_per_second || 0)).toFixed(1) + ' p/s');
        Utils.updateStatEl('stat-uptime',    s.uptime_fmt || '0s');
      }
    } catch (e) {
      // Non-critical — WebSocket will fill in data
    }
  }, 800);

  // 6. Log first entry
  try { _Status?.addLogEntry('INFO', 'Remote Mobile Controller ready'); } catch (e) {}

  console.log('[Mobile] Controller ready — all buttons bound.');
}


// ── Bootstrap on DOM ready ────────────────────────────────────────────────────

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}


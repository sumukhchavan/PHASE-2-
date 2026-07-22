'use strict';
/**
 * charts.js — Chart.js chart factory and live-update manager.
 *
 * Creates 5 charts:
 *   1. ppsChart        — Packets/sec rolling 60-second line chart
 *   2. bpsChart        — Bytes/sec rolling 60-second line chart
 *   3. distChart       — Packet type distribution doughnut
 *   4. statusChart     — Status breakdown bar chart
 *   5. confChart       — Prediction confidence history line chart
 */

const ChartsManager = (() => {

  // ── Chart instances ────────────────────────────────────────────────────────
  let ppsChart   = null;
  let bpsChart   = null;
  let distChart  = null;
  let statusChart = null;
  let confChart  = null;

  // Rolling time-series data (60 points = 60 × 500ms = 30 seconds of history)
  const MAX_POINTS = 60;
  const ppsData    = [];
  const bpsData    = [];
  const confData   = [];
  const labels     = [];

  // ── Global Chart.js Defaults ──────────────────────────────────────────────
  function applyGlobalDefaults() {
    Chart.defaults.color          = '#6b7fa0';
    Chart.defaults.borderColor    = 'rgba(99,179,237,0.07)';
    Chart.defaults.font.family    = "'JetBrains Mono', 'Inter', monospace";
    Chart.defaults.font.size      = 10;
    Chart.defaults.plugins.legend.labels.color    = '#6b7fa0';
    Chart.defaults.plugins.legend.labels.boxWidth = 10;
    Chart.defaults.plugins.legend.labels.padding  = 14;
    Chart.defaults.plugins.tooltip.backgroundColor = 'rgba(5,12,32,0.92)';
    Chart.defaults.plugins.tooltip.borderColor     = 'rgba(6,234,255,0.25)';
    Chart.defaults.plugins.tooltip.borderWidth     = 1;
    Chart.defaults.plugins.tooltip.titleColor      = '#dceeff';
    Chart.defaults.plugins.tooltip.bodyColor       = '#6b7fa0';
    Chart.defaults.plugins.tooltip.padding         = 12;
    Chart.defaults.plugins.tooltip.cornerRadius    = 8;
    Chart.defaults.plugins.tooltip.boxPadding      = 4;
  }

  // ── Line Chart Template ────────────────────────────────────────────────────
  function makeLineChart(ctx, label, color, yLabel = '') {
    return new Chart(ctx, {
      type: 'line',
      data: {
        labels:   [],
        datasets: [{
          label:        label,
          data:         [],
          borderColor:  color,
          backgroundColor: Utils.hexToRgba(color, 0.08),
          borderWidth:  2,
          pointRadius:  0,
          pointHoverRadius: 4,
          tension:      0.4,
          fill:         true,
        }],
      },
      options: {
        responsive:        true,
        maintainAspectRatio: true,
        animation:         { duration: 0 },
        interaction:       { mode: 'index', intersect: false },
        plugins:           { legend: { display: false } },
        scales: {
          x: {
            ticks: { maxTicksLimit: 8, color: '#37486a' },
            grid:  { color: 'rgba(99,179,237,0.05)' },
          },
          y: {
            beginAtZero: true,
            ticks: { color: '#37486a' },
            grid:  { color: 'rgba(99,179,237,0.05)' },
            title: {
              display: !!yLabel,
              text:    yLabel,
              color:   '#5C6379',
              font:    { size: 10 },
            },
          },
        },
      },
    });
  }

  // ── Doughnut Chart ────────────────────────────────────────────────────────
  function makeDistChart(ctx) {
    return new Chart(ctx, {
      type: 'doughnut',
      data: {
        labels:   ['Normal', 'SYN Flood', 'UDP Flood', 'ICMP Flood', 'ARP'],
        datasets: [{
          data:            [1, 0, 0, 0, 0],
          backgroundColor: [
            'rgba(0,255,163,0.75)',
            'rgba(255,45,85,0.75)',
            'rgba(255,159,10,0.75)',
            'rgba(191,90,242,0.75)',
            'rgba(56,189,248,0.75)',
          ],
          borderColor:     'rgba(99,179,237,0.12)',
          borderWidth:     1.5,
          hoverOffset:     6,
        }],
      },
      options: {
        responsive:        true,
        maintainAspectRatio: true,
        animation:         { duration: 300 },
        cutout:            '68%',
        plugins: {
          legend: { position: 'right', labels: { padding: 10, boxWidth: 10 } },
        },
      },
    });
  }

  // ── Status Bar Chart ──────────────────────────────────────────────────────
  function makeStatusChart(ctx) {
    return new Chart(ctx, {
      type: 'bar',
      data: {
        labels: ['Delivered', 'Blocked', 'Dropped', 'In-Flight', 'Waiting'],
        datasets: [{
          label: 'Packets',
          data:  [0, 0, 0, 0, 0],
          backgroundColor: [
            'rgba(0,255,163,0.60)',
            'rgba(255,45,85,0.60)',
            'rgba(142,155,176,0.55)',
            'rgba(14,165,233,0.60)',
            'rgba(191,90,242,0.60)',
          ],
          borderColor: [
            'rgba(0,255,163,0.90)',
            'rgba(255,45,85,0.90)',
            'rgba(142,155,176,0.85)',
            'rgba(14,165,233,0.90)',
            'rgba(191,90,242,0.90)',
          ],
          borderWidth: 1.5,
          borderRadius: 6,
        }],
      },
      options: {
        responsive:        true,
        maintainAspectRatio: true,
        animation:         { duration: 200 },
        plugins:           { legend: { display: false } },
        scales: {
          x: { ticks: { color: '#37486a' }, grid: { display: false } },
          y: { beginAtZero: true, ticks: { color: '#37486a' }, grid: { color: 'rgba(99,179,237,0.05)' } },
        },
      },
    });
  }

  // ── Confidence Line Chart ─────────────────────────────────────────────────
  function makeConfChart(ctx) {
    return new Chart(ctx, {
      type: 'line',
      data: {
        labels:   [],
        datasets: [{
          label:           'Confidence',
          data:            [],
          borderColor:     '#bf5af2',
          backgroundColor: 'rgba(191,90,242,0.10)',
          borderWidth:     2,
          pointRadius:     3,
          pointHoverRadius: 5,
          pointBackgroundColor: '#bf5af2',
          tension:         0.3,
          fill:            true,
        }],
      },
      options: {
        responsive:        true,
        maintainAspectRatio: true,
        animation:         { duration: 0 },
        plugins:           { legend: { display: false } },
        scales: {
          x: { ticks: { maxTicksLimit: 8, color: '#37486a' }, grid: { color: 'rgba(99,179,237,0.05)' } },
          y: {
            min: 0, max: 1,
            ticks: { stepSize: 0.2, color: '#37486a', callback: v => (v * 100).toFixed(0) + '%' },
            grid: { color: 'rgba(99,179,237,0.05)' },
          },
        },
      },
    });
  }

  // ── Helpers ────────────────────────────────────────────────────────────────
  function pushPoint(arr, val, maxLen = MAX_POINTS) {
    arr.push(val);
    if (arr.length > maxLen) arr.shift();
  }

  function currentTimeLabel() {
    const d = new Date();
    return String(d.getMinutes()).padStart(2,'0') + ':' + String(d.getSeconds()).padStart(2,'0');
  }

  // ── Public API ─────────────────────────────────────────────────────────────

  function init() {
    if (typeof Chart === 'undefined') {
      console.warn('ChartsManager: Chart.js not loaded.');
      return;
    }
    applyGlobalDefaults();

    const ppsCtx    = document.getElementById('ppsChart');
    const bpsCtx    = document.getElementById('bpsChart');
    const distCtx   = document.getElementById('distChart');
    const statusCtx = document.getElementById('statusChart');
    const confCtx   = document.getElementById('confChart');

    if (ppsCtx)    ppsChart    = makeLineChart(ppsCtx,    'Packets/sec', '#06eaff', 'pps');
    if (bpsCtx)    bpsChart    = makeLineChart(bpsCtx,    'Bytes/sec',   '#38bdf8', 'bps');
    if (distCtx)   distChart   = makeDistChart(distCtx);
    if (statusCtx) statusChart = makeStatusChart(statusCtx);
    if (confCtx)   confChart   = makeConfChart(confCtx);

    console.log('ChartsManager: initialised.');
  }

  /**
   * Update all charts with a new stats object.
   * Called by Dashboard.updateStats() every 500ms.
   */
  function update(stats) {
    if (!stats) return;
    const label = currentTimeLabel();

    // ── PPS chart ──────────────────────────────────────────────────────────
    if (ppsChart) {
      pushPoint(labels,  label);
      pushPoint(ppsData, stats.packets_per_second || 0);
      ppsChart.data.labels             = [...labels];
      ppsChart.data.datasets[0].data   = [...ppsData];
      ppsChart.update('none');
    }

    // ── BPS chart ──────────────────────────────────────────────────────────
    if (bpsChart) {
      pushPoint(bpsData, stats.bytes_per_second || 0);
      bpsChart.data.labels           = [...labels];
      bpsChart.data.datasets[0].data = [...bpsData];
      bpsChart.update('none');
    }

    // ── Distribution doughnut ──────────────────────────────────────────────
    if (distChart && stats.by_type) {
      const bt = stats.by_type;
      distChart.data.datasets[0].data = [
        bt.NORMAL    || 0,
        bt.SYN_FLOOD || 0,
        bt.UDP_FLOOD || 0,
        bt.ICMP_FLOOD || 0,
        bt.ARP       || 0,
      ];
      distChart.update();
    }

    // ── Attack-type classification rows ────────────────────────────────────
    // Updates the per-type count, percentage, and bar-fill for every attack row.
    if (stats.by_type) {
      const bt = stats.by_type;
      const grandTotal = (bt.NORMAL || 0) + (bt.SYN_FLOOD || 0) +
                         (bt.UDP_FLOOD || 0) + (bt.ICMP_FLOOD || 0) + (bt.ARP || 0);
      const denom = grandTotal || 1;

      ['SYN_FLOOD', 'UDP_FLOOD', 'ICMP_FLOOD', 'ARP'].forEach(key => {
        const count   = bt[key] || 0;
        const pct     = ((count / denom) * 100);
        const countEl = document.getElementById('atk-count-' + key);
        const pctEl   = document.getElementById('atk-pct-'   + key);
        const barEl   = document.getElementById('atk-bar-'   + key);
        if (countEl) countEl.textContent = count;
        if (pctEl)   pctEl.textContent   = pct.toFixed(1) + '%';
        if (barEl)   barEl.style.width   = Math.min(pct, 100) + '%';
      });

      // Normal traffic row (if it exists in the HTML)
      const normCount = bt.NORMAL || 0;
      const normPct   = ((normCount / denom) * 100);
      const normCountEl = document.getElementById('atk-count-NORMAL');
      const normPctEl   = document.getElementById('atk-pct-NORMAL');
      const normBarEl   = document.getElementById('atk-bar-NORMAL');
      if (normCountEl) normCountEl.textContent = normCount;
      if (normPctEl)   normPctEl.textContent   = normPct.toFixed(1) + '%';
      if (normBarEl)   normBarEl.style.width   = Math.min(normPct, 100) + '%';
    }

    // ── Status bar chart ───────────────────────────────────────────────────
    if (statusChart) {
      statusChart.data.datasets[0].data = [
        stats.packets_delivered  || 0,
        stats.packets_blocked    || 0,
        stats.packets_dropped    || 0,
        stats.packets_in_flight  || 0,
        stats.packets_waiting    || 0,
      ];
      statusChart.update();
    }
  }

  /** Push a single confidence reading (called per blocked packet event) */
  function pushConfidence(confidence) {
    if (!confChart) return;
    const label = currentTimeLabel();
    pushPoint(confData, Utils.clamp(confidence, 0, 1));
    confChart.data.labels           = confData.map((_, i) => i % 5 === 0 ? currentTimeLabel() : '');
    confChart.data.datasets[0].data = [...confData];
    confChart.update();
  }

  return { init, update, pushConfidence };
})();

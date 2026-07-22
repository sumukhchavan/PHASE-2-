'use strict';
/**
 * xai.js — AI Explanation (SHAP) Panel
 *
 * Self-contained module following the existing dashboard.js conventions.
 * Fetches SHAP explanations from GET /api/prediction/explain (port 5001)
 * and renders a horizontal bar chart + feature table + summary text.
 *
 * Public API:
 *   XAIPanel.init()          — wire button, initialise chart
 *   XAIPanel.fetchLatest()   — fetch and render latest explanation
 *   XAIPanel.update(data)    — render from a data object directly
 *
 * Auto-triggers on:
 *   - "Explain Last Prediction" button click
 *   - packet_blocked WebSocket event (attack explanation auto-shown)
 */

const XAIPanel = (() => {

  // ── Config ────────────────────────────────────────────────────────────────
  // The XAI endpoint lives on the API server (port 5001)
  const API_BASE = window.location.protocol + '//' + window.location.hostname + ':5001';
  const EXPLAIN_URL = API_BASE + '/api/prediction/explain';

  // Chart instance
  let _chart = null;
  let _lastPacketType = 'SYN_FLOOD';  // updated on packet_blocked events
  let _loading = false;

  // ── DOM refs (lazy) ────────────────────────────────────────────────────────
  function _el(id) { return document.getElementById(id); }

  // ── Init ──────────────────────────────────────────────────────────────────
  function init() {
    // Wire button
    const btn = _el('btn-explain');
    if (btn) {
      btn.addEventListener('click', () => {
        if (!_loading) fetchLatest();
      });
    }

    // Initialise empty chart
    _initChart();

    // Note: auto-explain on packet_blocked is wired in websocket.js
    // which calls XAIPanel.fetchLatest(packet_type) after each blocked attack.

    console.log('[XAIPanel] Initialised.');
  }

  // ── Chart init ────────────────────────────────────────────────────────────
  function _initChart() {
    const canvas = _el('xaiChart');
    if (!canvas || typeof Chart === 'undefined') return;

    _chart = new Chart(canvas, {
      type: 'bar',
      data: {
        labels: [],
        datasets: [{
          label: 'SHAP Impact',
          data: [],
          backgroundColor: [],
          borderRadius: 4,
          borderSkipped: false,
        }],
      },
      options: {
        indexAxis: 'y',          // horizontal bar
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 500 },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: ctx => {
                const v = ctx.raw;
                const dir = v > 0 ? '↑ Attack' : '↓ Normal';
                return ` SHAP: ${v > 0 ? '+' : ''}${v.toFixed(4)}  ${dir}`;
              },
            },
          },
        },
        scales: {
          x: {
            grid:  { color: 'rgba(255,255,255,0.06)' },
            ticks: { color: '#8892a4', font: { size: 10 } },
          },
          y: {
            grid:  { display: false },
            ticks: { color: '#cdd5e0', font: { size: 11 } },
          },
        },
      },
    });
  }

  // ── Fetch & render ─────────────────────────────────────────────────────────
  function fetchLatest(packetType) {
    if (_loading) return;
    _loading = true;
    _setStatus('loading');

    const url = packetType
      ? EXPLAIN_URL + '?packet_type=' + encodeURIComponent(packetType)
      : EXPLAIN_URL;

    fetch(url, { headers: { Accept: 'application/json' } })
      .then(r => r.json())
      .then(json => {
        _loading = false;
        if (json && json.success && json.data) {
          update(json.data);
          _setStatus('ok');
        } else {
          _setStatus('error');
          console.warn('[XAIPanel] API error:', json);
        }
      })
      .catch(err => {
        _loading = false;
        _setStatus('error');
        console.warn('[XAIPanel] Fetch error:', err);
      });
  }

  // ── Render explanation data ───────────────────────────────────────────────
  function update(data) {
    if (!data) return;

    const isDdos      = data.prediction === 'DDoS';
    const confidence  = ((data.confidence || 0) * 100).toFixed(1);
    const topFeatures = data.top_features || [];

    // Verdict banner
    const verdict = _el('xai-verdict');
    if (verdict) {
      verdict.className = 'xai-verdict ' + (isDdos ? 'attack' : 'normal');
      const icon  = _el('xai-verdict-icon');
      const label = _el('xai-verdict-label');
      if (icon)  icon.textContent  = isDdos ? '⚠' : '✓';
      if (label) label.textContent = isDdos ? 'DDoS ATTACK' : 'NORMAL TRAFFIC';
    }

    // Confidence
    const confEl = _el('xai-confidence');
    if (confEl) confEl.textContent = confidence + '%';

    // Summary
    const summaryEl = _el('xai-summary');
    if (summaryEl) summaryEl.textContent = data.summary || '';

    // Timestamp
    const tsEl = _el('xai-timestamp');
    if (tsEl) tsEl.textContent = new Date().toLocaleTimeString();

    // Feature count
    const fcEl = _el('xai-feat-count');
    if (fcEl) fcEl.textContent = (data.feature_names || []).length + ' selected';

    // Update chart
    _updateChart(topFeatures);

    // Update feature list table
    _updateFeatureList(topFeatures);
  }

  // ── Chart update ──────────────────────────────────────────────────────────
  function _updateChart(features) {
    if (!_chart) return;

    const labels = features.map(f => f.name);
    const values = features.map(f => f.impact);
    const colors = features.map(f =>
      f.impact > 0
        ? 'rgba(255, 65, 105, 0.75)'   // red → DDoS driver
        : 'rgba(0, 230, 118, 0.65)'    // green → normal driver
    );

    _chart.data.labels                    = labels;
    _chart.data.datasets[0].data         = values;
    _chart.data.datasets[0].backgroundColor = colors;
    _chart.canvas.parentNode.style.height = Math.max(160, features.length * 30) + 'px';
    _chart.update();
  }

  // ── Feature list table ────────────────────────────────────────────────────
  function _updateFeatureList(features) {
    const list = _el('xai-feature-list');
    if (!list) return;

    if (!features || features.length === 0) {
      list.innerHTML = '<div class="xai-empty">No features</div>';
      return;
    }

    const maxAbs = Math.max(...features.map(f => Math.abs(f.impact)), 0.001);

    list.innerHTML = features.map((f, i) => {
      const pct    = Math.round((Math.abs(f.impact) / maxAbs) * 100);
      const isAtk  = f.impact > 0;
      const color  = isAtk ? 'var(--accent-red, #ff4169)' : 'var(--accent-green, #00e676)';
      const sign   = f.impact >= 0 ? '+' : '';
      return `
        <div class="xai-feature-row">
          <div class="xai-feat-rank">${i + 1}</div>
          <div class="xai-feat-info">
            <div class="xai-feat-name">${_esc(f.name)}</div>
            <div class="xai-feat-bar-wrap">
              <div class="xai-feat-bar" style="width:${pct}%; background:${color};"></div>
            </div>
          </div>
          <div class="xai-feat-val" style="color:${color};">
            ${sign}${f.impact.toFixed(4)}
          </div>
        </div>`;
    }).join('');
  }

  // ── Status badge ──────────────────────────────────────────────────────────
  function _setStatus(state) {
    const badge = _el('xai-status-badge');
    const btn   = _el('btn-explain');
    if (!badge) return;

    const map = {
      loading: { text: '⏳ Loading…', cls: 'badge-neon blue'  },
      ok:      { text: '✓ Updated',  cls: 'badge-neon green' },
      error:   { text: '✗ Error',    cls: 'badge-neon red'   },
      ready:   { text: 'Ready',      cls: 'badge-neon grey'  },
    };
    const s = map[state] || map.ready;
    badge.textContent = s.text;
    badge.className   = s.cls;
    badge.style.fontSize = '10px';

    if (btn) btn.disabled = state === 'loading';

    // Auto-clear 'Updated' badge after 4s
    if (state === 'ok') {
      setTimeout(() => {
        if (badge.textContent === '✓ Updated') {
          badge.textContent = 'Ready';
          badge.className   = 'badge-neon grey';
          badge.style.fontSize = '10px';
        }
      }, 4000);
    }
  }

  // ── Helpers ───────────────────────────────────────────────────────────────
  function _esc(str) {
    return String(str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');
  }

  // ── Auto-init when DOM ready ──────────────────────────────────────────────
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

  return { init, fetchLatest, update };

})();

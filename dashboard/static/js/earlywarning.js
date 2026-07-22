'use strict';
/**
 * earlywarning.js -- Attack Prediction (Early Warning) Module
 *
 * Pure-frontend. Consumes existing WebSocket events with zero backend changes:
 *   stats_update   (every 500ms): packets_created, packets_blocked, packets_per_second
 *   packet_blocked (on block):    packet_type, confidence, src_ip
 *
 * Risk score (0-100):
 *   block_rate   (blocked events / total created) -> up to 50 pts
 *   avg_conf     (mean confidence in last 30s)    -> up to 35 pts
 *   pps_spike    (current pps / peak pps)         -> up to 15 pts
 *
 *   score >= 55  -> HIGH
 *   score >= 25  -> MEDIUM
 *   score  < 25  -> LOW
 */

const EarlyWarning = (() => {

  const WINDOW_MS    = 30000;
  const _win         = [];
  let _stats         = null;
  let _curPPS        = 0;
  let _peakPPS       = 1;

  function _prune() {
    const cut = Date.now() - WINDOW_MS;
    while (_win.length && _win[0].ts < cut) _win.shift();
  }

  function _calc() {
    _prune();

    const total     = _stats ? (_stats.packets_created || 1) : 1;
    const nBlock    = _win.length;
    const blockRate = nBlock / Math.max(total, 1);
    const avgConf   = nBlock > 0 ? _win.reduce((s, e) => s + e.conf, 0) / nBlock : 0;
    const ppsRatio  = _peakPPS > 0 ? _curPPS / _peakPPS : 0;

    let score = Math.min(blockRate * 200, 50)
              + Math.min(avgConf   *  35, 35)
              + Math.min(ppsRatio  *  15, 15);

    let level, label, color, icon, msg;
    if (score >= 55) {
      level = 'HIGH';   label = 'HIGH RISK';   color = '#FF1744'; icon = '🚨';
      msg = `Attack likely imminent — ${r.nBlock} block${r.nBlock !== 1 ? 's' : ''} in 30s, avg confidence ${(r.avgConf * 100).toFixed(0)}%.`;
    } else if (score >= 25) {
      level = 'MEDIUM'; label = 'MEDIUM RISK'; color = '#FF9100'; icon = '⚠️';
      msg = 'Suspicious activity detected - elevated block rate. Monitor closely.';
    } else {
      level = 'LOW';    label = 'LOW RISK';    color = '#43A047'; icon = '✅';
      msg = 'Traffic appears normal. No attack indicators detected.';
    }

    // Dominant attack type
    const typeCounts = {};
    _win.forEach(e => { typeCounts[e.ptype] = (typeCounts[e.ptype] || 0) + 1; });
    let dominant = 'NORMAL', domCount = 0;
    for (const [k, v] of Object.entries(typeCounts)) {
      if (v > domCount) { dominant = k; domCount = v; }
    }

    return { level, label, color, icon, msg, score, blockRate, avgConf, ppsRatio, dominant, nBlock };
  }

  function _el(id)         { return document.getElementById(id); }
  function _txt(id, v)     { const e = _el(id); if (e) e.textContent = v; }
  function _sty(id, p, v)  { const e = _el(id); if (e) e.style[p] = v; }

  function _render() {
    const r = _calc();

    // Risk badge
    const badge = _el('ew-risk-badge');
    if (badge) {
      badge.textContent   = r.label;
      badge.style.color   = r.color;
      badge.style.background   = r.color + '22';
      badge.style.borderColor  = r.color + '88';
    }

    // Score bar + value
    _sty('ew-score-bar', 'width',      Math.min(r.score, 100) + '%');
    _sty('ew-score-bar', 'background', r.color);
    _txt('ew-score-val',  r.score.toFixed(0) + '/100');

    // Block rate
    _txt('ew-block-rate', (r.blockRate * 100).toFixed(1) + '%');
    _txt('ew-blocks-30s', r.nBlock + ' block' + (r.nBlock !== 1 ? 's' : ''));

    // Confidence bar
    _sty('ew-conf-bar', 'width',      Math.min(r.avgConf * 100, 100) + '%');
    _sty('ew-conf-bar', 'background', r.avgConf > 0.75 ? '#FF1744' : r.avgConf > 0.5 ? '#FF9100' : '#43A047');
    _txt('ew-avg-conf', r.nBlock > 0 ? (r.avgConf * 100).toFixed(0) + '%' : '--');

    // PPS bar
    _sty('ew-pps-bar', 'width',      Math.min(r.ppsRatio * 100, 100) + '%');
    _sty('ew-pps-bar', 'background', r.ppsRatio > 0.75 ? '#FF9100' : '#4A90D9');
    _txt('ew-pps', _curPPS.toFixed(1));

    // Attack type
    _txt('ew-attack-type', r.dominant !== 'NORMAL' ? r.dominant.replace(/_/g, ' ') : '--');
    _sty('ew-attack-type', 'color', r.dominant !== 'NORMAL' ? '#FF9100' : '#607D8B');

    // Message
    _txt('ew-message', r.msg);
    _sty('ew-message-box', 'borderLeftColor', r.color);

    // Icon and panel border
    _txt('ew-icon', r.icon);
    const panel = _el('ew-panel');
    if (panel) panel.style.borderTopColor = r.color + '66';

    // Timestamp
    _txt('ew-updated-at', new Date().toLocaleTimeString());
  }

  function onStatsUpdate(stats) {
    _stats   = stats;
    _curPPS  = stats.packets_per_second || 0;
    if (_curPPS > _peakPPS) _peakPPS = _curPPS;
    _render();
  }

  function onPacketBlocked(data) {
    _win.push({ ts: Date.now(), ptype: data.packet_type || 'UNKNOWN', conf: data.confidence || 0 });
    _render();
  }

  function reset() {
    _win.length = 0;
    _stats = null; _curPPS = 0; _peakPPS = 1;
    _render();
  }

  return { onStatsUpdate, onPacketBlocked, reset };
})();

'use strict';
/**
 * perf.js — Performance Comparison Dashboard
 *
 * Fetches /api/performance (static JSON, no retraining) and renders
 * 5 Chart.js bar charts + a summary table using the existing Chart.js
 * instance already loaded in base.html.
 *
 * Loaded via {% block scripts_extra %} in index.html.
 */

(function () {

  // ── Chart defaults (match the dark dashboard theme) ────────────────────────
  const BASE_OPTS = {
    responsive:          true,
    maintainAspectRatio: true,
    animation:           { duration: 600 },
    plugins: {
      legend: { display: false },
      tooltip: {
        callbacks: {
          label: (ctx) => ` ${ctx.parsed.y.toFixed(2)}${ctx.dataset.unit || ''}`,
        },
      },
    },
    scales: {
      x: {
        grid:  { color: 'rgba(255,255,255,0.05)' },
        ticks: { color: '#90A4AE', font: { size: 11 } },
      },
      y: {
        grid:    { color: 'rgba(255,255,255,0.05)' },
        ticks:   { color: '#90A4AE', font: { size: 10 } },
        beginAtZero: false,
      },
    },
  };

  function _makeBarChart(id, labels, values, colors, unit, yMin) {
    const ctx = document.getElementById(id);
    if (!ctx) return;
    new Chart(ctx, {
      type: 'bar',
      data: {
        labels,
        datasets: [{
          data:            values,
          backgroundColor: colors.map(c => c + 'CC'),
          borderColor:     colors,
          borderWidth:     1.5,
          borderRadius:    5,
          unit,
        }],
      },
      options: {
        ...BASE_OPTS,
        scales: {
          ...BASE_OPTS.scales,
          y: {
            ...BASE_OPTS.scales.y,
            min: yMin,
            ticks: {
              ...BASE_OPTS.scales.y.ticks,
              callback: (v) => v + (unit || ''),
            },
          },
        },
      },
    });
  }

  function _setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  // ── Fetch and render ────────────────────────────────────────────────────────
  function init() {
    fetch('/api/performance')
      .then((r) => r.ok ? r.json() : Promise.reject(r.status))
      .then((data) => {
        const models  = Object.values(data.models);
        const labels  = models.map(m => m.label);
        const colors  = models.map(m => m.color);

        // 5 Charts
        _makeBarChart('perfAccChart',  labels, models.map(m => m.accuracy),     colors, '%',  88);
        _makeBarChart('perfPrecChart', labels, models.map(m => m.precision),    colors, '%',  88);
        _makeBarChart('perfRecChart',  labels, models.map(m => m.recall),       colors, '%',  88);
        _makeBarChart('perfF1Chart',   labels, models.map(m => m.f1_score),     colors, '%',  88);
        _makeBarChart('perfTimeChart', labels, models.map(m => m.detection_ms), colors, ' ms', 0);

        // Summary cards
        const sum = data.summary;
        const bestM = data.models[Object.keys(data.models).find(k => data.models[k].label === sum.best_accuracy) || 'Hybrid'];
        const fastM = data.models[Object.keys(data.models).find(k => data.models[k].label === sum.fastest_detection) || 'RF'];

        _setText('perf-best-accuracy',     sum.best_accuracy);
        _setText('perf-best-accuracy-val', `Accuracy: ${bestM ? bestM.accuracy.toFixed(2) : '—'}%`);
        _setText('perf-fastest',           sum.fastest_detection);
        _setText('perf-fastest-val',       `Detection: ${fastM ? fastM.detection_ms.toFixed(1) : '—'} ms`);
        _setText('perf-recommended',       sum.recommended);
        _setText('perf-recommended-reason', sum.recommended_reason);

        // Table
        const tbody = document.getElementById('perf-table-body');
        if (tbody) {
          tbody.innerHTML = models.map(m => `
            <tr style="border-bottom:1px solid rgba(255,255,255,0.05);">
              <td style="padding:5px 6px; font-weight:600;" >
                <span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${m.color};margin-right:5px;"></span>
                ${m.label}
              </td>
              <td style="padding:5px 6px; text-align:right; color:${m.color}; font-weight:600;">${m.accuracy.toFixed(2)}%</td>
              <td style="padding:5px 6px; text-align:right;">${m.precision.toFixed(2)}%</td>
              <td style="padding:5px 6px; text-align:right;">${m.recall.toFixed(2)}%</td>
              <td style="padding:5px 6px; text-align:right;">${m.f1_score.toFixed(2)}%</td>
              <td style="padding:5px 6px; text-align:right; font-family:monospace;">${m.detection_ms.toFixed(1)}</td>
            </tr>
          `).join('');
        }

        // Hide loading label
        _setText('perf-loading', '✓ Loaded');
        const lbl = document.getElementById('perf-loading');
        if (lbl) { lbl.style.color = '#43A047'; }

      })
      .catch((err) => {
        console.error('[PerfDashboard] Failed to load metrics:', err);
        _setText('perf-loading', '⚠ Failed to load');
      });
  }

  // Run after DOM ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }

})();

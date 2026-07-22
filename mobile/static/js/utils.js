/**
 * mobile/static/js/utils.js
 * ─────────────────────────
 * Shared utility functions for the Remote Mobile Controller.
 *
 * Provides:
 *   - showToast()           — NOC-style notification toasts
 *   - setButtonLoading()    — button loading state management
 *   - triggerRipple()       — touch ripple effect on buttons
 *   - triggerErrorShake()   — error shake animation
 *   - formatNumber()        — number formatting (1234 → 1.2K)
 *   - formatUptime()        — seconds → "2h 3m 14s"
 *   - formatBytes()         — bytes → "1.4 MB/s"
 *   - getLevelColor()       — log level → CSS class
 *   - formatTimestamp()     — ISO → HH:MM:SS
 *   - debounce()            — debounce wrapper
 *   - throttle()            — throttle wrapper
 *   - updateClock()         — live clock updater
 */

'use strict';

// ── Toast Notification System ─────────────────────────────────────────────────

const _toastContainer = (() => {
  let container = document.getElementById('toast-container');
  if (!container) {
    container = document.createElement('div');
    container.id = 'toast-container';
    container.className = 'toast-container';
    document.body.appendChild(container);
  }
  return container;
})();

/**
 * Show a NOC-style toast notification.
 *
 * @param {string} message   - Text to display
 * @param {'success'|'error'|'warning'|'info'} type - Toast variant
 * @param {number} [duration=3500] - Auto-dismiss after ms (0 = persistent)
 */
function showToast(message, type = 'info', duration = 3500) {
  const icons = {
    success: '✓',
    error:   '✕',
    warning: '⚠',
    info:    'ℹ',
  };

  const toast = document.createElement('div');
  toast.className = `toast ${type}`;
  toast.innerHTML = `
    <span class="toast-icon">${icons[type] || 'ℹ'}</span>
    <span class="toast-msg">${message}</span>
  `;

  _toastContainer.appendChild(toast);

  if (duration > 0) {
    setTimeout(() => dismissToast(toast), duration);
  }

  return toast;
}

function dismissToast(toast) {
  if (!toast || !toast.parentNode) return;
  toast.classList.add('hide');
  setTimeout(() => {
    if (toast.parentNode) toast.parentNode.removeChild(toast);
  }, 280);
}

// ── Button State Management ───────────────────────────────────────────────────

/**
 * Set a control button into loading state.
 * Disables the button and shows the spinner.
 *
 * @param {HTMLButtonElement} btn - Button element
 * @param {boolean} loading       - true = loading, false = restore
 */
function setButtonLoading(btn, loading) {
  if (!btn) return;
  if (loading) {
    btn.disabled = true;
    btn.classList.add('loading');
    btn.dataset.originalLabel = btn.querySelector('.btn-label')?.textContent || '';
  } else {
    btn.disabled = false;
    btn.classList.remove('loading');
  }
}

/**
 * Temporarily disable a button for `ms` milliseconds.
 * Prevents rapid double-tapping the same control.
 *
 * @param {HTMLButtonElement} btn
 * @param {number} [ms=1500]
 */
function cooldownButton(btn, ms = 1500) {
  if (!btn) return;
  btn.disabled = true;
  setTimeout(() => { btn.disabled = false; }, ms);
}

/**
 * Trigger ripple animation on a button element.
 *
 * @param {HTMLButtonElement} btn
 */
function triggerRipple(btn) {
  if (!btn) return;
  btn.classList.remove('rippling');
  void btn.offsetWidth; // reflow
  btn.classList.add('rippling');
  setTimeout(() => btn.classList.remove('rippling'), 520);
}

/**
 * Trigger error shake animation on a button element.
 *
 * @param {HTMLButtonElement} btn
 */
function triggerErrorShake(btn) {
  if (!btn) return;
  btn.classList.remove('error-shake');
  void btn.offsetWidth;
  btn.classList.add('error-shake');
  setTimeout(() => btn.classList.remove('error-shake'), 420);
}

// ── Formatting Utilities ──────────────────────────────────────────────────────

/**
 * Format a number for compact display.
 * 1234 → "1.2K" | 1234567 → "1.2M"
 *
 * @param {number} n
 * @returns {string}
 */
function formatNumber(n) {
  if (typeof n !== 'number' || isNaN(n)) return '—';
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1) + 'M';
  if (n >= 10_000)    return (n / 1_000).toFixed(1) + 'K';
  return n.toLocaleString();
}

/**
 * Format seconds into a human-readable uptime string.
 * 3672 → "1h 1m 12s"
 *
 * @param {number} secs
 * @returns {string}
 */
function formatUptime(secs) {
  if (typeof secs !== 'number' || isNaN(secs) || secs < 0) return '—';
  const h = Math.floor(secs / 3600);
  const m = Math.floor((secs % 3600) / 60);
  const s = Math.floor(secs % 60);
  if (h > 0) return `${h}h ${m}m ${s}s`;
  if (m > 0) return `${m}m ${s}s`;
  return `${s}s`;
}

/**
 * Format bytes per second.
 * 1048576 → "1.0 MB/s"
 *
 * @param {number} bps  — bytes per second
 * @returns {string}
 */
function formatBytes(bps) {
  if (typeof bps !== 'number' || isNaN(bps)) return '—';
  if (bps >= 1_073_741_824) return (bps / 1_073_741_824).toFixed(1) + ' GB/s';
  if (bps >= 1_048_576)     return (bps / 1_048_576).toFixed(1) + ' MB/s';
  if (bps >= 1_024)         return (bps / 1_024).toFixed(1) + ' KB/s';
  return Math.round(bps) + ' B/s';
}

/**
 * Get CSS class name for a log level string.
 *
 * @param {string} level
 * @returns {string} — CSS class name
 */
function getLevelClass(level) {
  const map = {
    INFO:    'INFO',
    SUCCESS: 'SUCCESS',
    WARNING: 'WARNING',
    ERROR:   'ERROR',
    ALERT:   'ALERT',
  };
  return map[(level || '').toUpperCase()] || 'INFO';
}

/**
 * Format an ISO timestamp string to HH:MM:SS.
 *
 * @param {string} iso — ISO 8601 string (e.g. "2026-07-10T18:20:00Z")
 * @returns {string}
 */
function formatTimestamp(iso) {
  if (!iso) return '--:--:--';
  try {
    const d = new Date(iso);
    return d.toLocaleTimeString('en-GB', { hour12: false });
  } catch {
    return '--:--:--';
  }
}

/**
 * Format a Unix timestamp or Date to HH:MM:SS.
 *
 * @param {number|Date} ts
 * @returns {string}
 */
function formatTime(ts) {
  const d = ts instanceof Date ? ts : new Date(typeof ts === 'number' && ts < 1e12 ? ts * 1000 : ts);
  return d.toLocaleTimeString('en-GB', { hour12: false });
}

// ── Debounce & Throttle ───────────────────────────────────────────────────────

/**
 * Debounce — delay function call until `wait` ms after last invocation.
 *
 * @param {Function} fn
 * @param {number} wait — milliseconds
 * @returns {Function}
 */
function debounce(fn, wait) {
  let timer;
  return function (...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), wait);
  };
}

/**
 * Throttle — call function at most once every `limit` ms.
 *
 * @param {Function} fn
 * @param {number} limit — milliseconds
 * @returns {Function}
 */
function throttle(fn, limit) {
  let last = 0;
  return function (...args) {
    const now = Date.now();
    if (now - last >= limit) {
      last = now;
      fn.apply(this, args);
    }
  };
}

// ── Live Clock ────────────────────────────────────────────────────────────────

/**
 * Start the live clock, updating an element by ID every second.
 *
 * @param {string} elementId — ID of the element to update
 */
function startLiveClock(elementId) {
  const el = document.getElementById(elementId);
  if (!el) return;

  function tick() {
    const now = new Date();
    el.textContent = now.toLocaleTimeString('en-GB', { hour12: false });
  }
  tick();
  setInterval(tick, 1000);
}

// ── DOM Helpers ───────────────────────────────────────────────────────────────

/**
 * Safely update the textContent of an element by ID.
 * Adds "updating" class for CSS flash animation.
 *
 * @param {string} id     — element ID
 * @param {string} value  — new text content
 */
function updateStatEl(id, value) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el.textContent === String(value)) return; // no change
  el.textContent = value;
  el.classList.remove('updating');
  void el.offsetWidth;
  el.classList.add('updating');
  setTimeout(() => el.classList.remove('updating'), 380);
}

/**
 * Set the CSS class of a badge element based on online/offline/connecting.
 *
 * @param {string} id      — element ID
 * @param {'online'|'offline'|'connecting'} status
 */
function setStatusBadge(id, status) {
  const el = document.getElementById(id);
  if (!el) return;
  el.className = `status-badge ${status}`;
}

/**
 * Set the text content of an element if it exists.
 *
 * @param {string} id
 * @param {string} text
 */
function setText(id, text) {
  const el = document.getElementById(id);
  if (el) el.textContent = text;
}

/**
 * Show or hide an element by ID.
 *
 * @param {string} id
 * @param {boolean} visible
 */
function setVisible(id, visible) {
  const el = document.getElementById(id);
  if (!el) return;
  if (visible) {
    el.classList.add('visible');
    el.style.display = '';
  } else {
    el.classList.remove('visible');
    el.style.display = 'none';
  }
}

// ── Confidence Bar ────────────────────────────────────────────────────────────

/**
 * Update a rate/progress bar width.
 *
 * @param {string} id      — element ID of the .rate-bar element
 * @param {number} percent — 0–100
 */
function setProgressBar(id, percent) {
  const el = document.getElementById(id);
  if (!el) return;
  el.style.width = Math.max(0, Math.min(100, percent)) + '%';
}

// ── Export ─────────────────────────────────────────────────────────────────────
// (Available globally on window — no module system needed for Flask static files)

window.MobileUtils = {
  showToast,
  dismissToast,
  setButtonLoading,
  cooldownButton,
  triggerRipple,
  triggerErrorShake,
  formatNumber,
  formatUptime,
  formatBytes,
  getLevelClass,
  formatTimestamp,
  formatTime,
  debounce,
  throttle,
  startLiveClock,
  updateStatEl,
  setStatusBadge,
  setText,
  setVisible,
  setProgressBar,
};

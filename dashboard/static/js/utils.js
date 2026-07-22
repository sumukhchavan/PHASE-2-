'use strict';
/**
 * utils.js — Pure utility functions shared across all JS modules.
 * No DOM access. No side effects. No module state.
 */

const Utils = (() => {

  /** Format byte count as human-readable string */
  function formatBytes(n) {
    n = Math.floor(n || 0);
    if (n < 1024)       return n + ' B';
    if (n < 1048576)    return (n / 1024).toFixed(1) + ' KB';
    if (n < 1073741824) return (n / 1048576).toFixed(1) + ' MB';
    return (n / 1073741824).toFixed(2) + ' GB';
  }

  /** Format a packets-per-second rate */
  function formatRate(n, unit = 'pps') {
    n = Math.round(n || 0);
    if (n >= 1000) return n.toLocaleString() + ' ' + unit;
    return n + ' ' + unit;
  }

  /** Format seconds as human-readable duration */
  function formatDuration(sec) {
    sec = Math.floor(sec || 0);
    if (sec < 60)   return sec + 's';
    if (sec < 3600) return Math.floor(sec/60) + 'm ' + String(sec%60).padStart(2,'0') + 's';
    const h = Math.floor(sec/3600);
    const m = Math.floor((sec%3600)/60);
    const s = sec%60;
    return h + 'h ' + String(m).padStart(2,'0') + 'm ' + String(s).padStart(2,'0') + 's';
  }

  /** Format a Unix timestamp as HH:MM:SS.mmm */
  function formatTimestamp(ts) {
    const d = ts ? new Date(ts * 1000) : new Date();
    const hh = String(d.getHours()).padStart(2,'0');
    const mm = String(d.getMinutes()).padStart(2,'0');
    const ss = String(d.getSeconds()).padStart(2,'0');
    const ms = String(d.getMilliseconds()).padStart(3,'0');
    return `${hh}:${mm}:${ss}.${ms}`;
  }

  /** Format current wall-clock time as HH:MM:SS */
  function clockString() {
    const d = new Date();
    return [d.getHours(), d.getMinutes(), d.getSeconds()]
      .map(v => String(v).padStart(2,'0'))
      .join(':');
  }

  /** Linear interpolation */
  function lerp(a, b, t) { return a + (b - a) * t; }

  /** Clamp value between min and max */
  function clamp(v, lo, hi) { return Math.max(lo, Math.min(hi, v)); }

  /** Safe divide — returns def when denominator is 0 */
  function safeDiv(num, den, def = 0) { return den === 0 ? def : num / den; }

  /** Debounce: returns a function that fires at most once per `wait` ms */
  function debounce(fn, wait) {
    let timer;
    return function(...args) {
      clearTimeout(timer);
      timer = setTimeout(() => fn.apply(this, args), wait);
    };
  }

  /** Throttle: fire at most once per `wait` ms */
  function throttle(fn, wait) {
    let last = 0;
    return function(...args) {
      const now = Date.now();
      if (now - last >= wait) { last = now; fn.apply(this, args); }
    };
  }

  /** Convert hex color + alpha to rgba(...) string */
  function hexToRgba(hex, alpha = 1) {
    const r = parseInt(hex.slice(1,3), 16);
    const g = parseInt(hex.slice(3,5), 16);
    const b = parseInt(hex.slice(5,7), 16);
    return `rgba(${r},${g},${b},${alpha})`;
  }

  /** Format a number with commas */
  function formatNumber(n) {
    return Math.round(n || 0).toLocaleString();
  }

  /** Flash a DOM element with a class then remove it */
  function flashElement(el, cls = 'flash-update', duration = 500) {
    if (!el) return;
    el.classList.remove(cls);
    void el.offsetWidth; // reflow
    el.classList.add(cls);
    setTimeout(() => el.classList.remove(cls), duration);
  }

  /** Safely set text content of an element by ID */
  function setText(id, text) {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  }

  /** Safely set text + flash */
  function setTextFlash(id, text) {
    const el = document.getElementById(id);
    if (el) {
      el.textContent = text;
      flashElement(el);
    }
  }

  return {
    formatBytes, formatRate, formatDuration, formatTimestamp,
    clockString, lerp, clamp, safeDiv, debounce, throttle,
    hexToRgba, formatNumber, flashElement, setText, setTextFlash,
  };
})();

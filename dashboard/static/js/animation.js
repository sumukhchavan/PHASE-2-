'use strict';
/**
 * animation.js — Packet animation helpers used by topology.js.
 * Pure functions: no DOM, no canvas, no side effects.
 */

const Animation = (() => {

  // ── Easing ──────────────────────────────────────────────────────────────────

  /** Smooth ease-in-out cubic — makes packet movement feel physical */
  function easeInOutCubic(t) {
    return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
  }

  /** Linear — used for attack packets (they feel aggressive / mechanical) */
  function linear(t) { return t; }

  /** Get easing function for a packet type */
  function getEasing(packetType) {
    if (packetType === 'NORMAL') return easeInOutCubic;
    return linear;  // attack packets move linearly
  }

  // ── Visual Properties ────────────────────────────────────────────────────────

  /**
   * Get the pixel radius for a packet dot.
   * Normal packets: 5px | Attack packets: 4px | Completed: shrinks to 0
   */
  function getPacketRadius(status, packetType, age = 0) {
    if (status === 'COMPLETED') {
      return Math.max(0, 5 - age * 5);  // shrink as it fades
    }
    if (packetType === 'NORMAL') return 5;
    return 4;  // attack packets slightly smaller but many more
  }

  /** Get glow (shadow blur) for a packet */
  function getPacketGlow(status, packetType) {
    if (status === 'BLOCKED')   return 14;
    if (status === 'DELIVERED') return 10;
    if (packetType !== 'NORMAL') return 8;
    return 5;
  }

  /** Get opacity for a packet (terminal states fade out) */
  function getPacketAlpha(status, age = 0) {
    if (status === 'COMPLETED') return Math.max(0, 1 - age);
    if (status === 'DELIVERED') return 0.85;
    if (status === 'BLOCKED')   return 0.9;
    if (status === 'DROPPED')   return 0.5;
    return 1.0;
  }

  /**
   * Interpolate (x, y) between two node positions using progress.
   * Uses the packet's progress value and easing function.
   */
  function interpolatePosition(srcX, srcY, dstX, dstY, progress, easing = easeInOutCubic) {
    const t = Utils.clamp(easing(progress), 0, 1);
    return {
      x: Utils.lerp(srcX, dstX, t),
      y: Utils.lerp(srcY, dstY, t),
    };
  }

  // ── Color Helpers ────────────────────────────────────────────────────────────

  const STATUS_COLORS = {
    CREATED:        '#1976D2',
    QUEUED:         '#1565C0',
    MOVING:         '#1976D2',
    AT_SWITCH:      '#00BCD4',
    AT_CONTROLLER:  '#7C4DFF',
    FORWARDED:      '#43A047',
    DELIVERED:      '#00E676',
    BLOCKED:        '#FF9100',
    DROPPED:        '#78909C',
    COMPLETED:      '#00E676',
  };

  const ATTACK_COLORS = {
    SYN_FLOOD:  '#FF1744',
    UDP_FLOOD:  '#FF6D00',
    ICMP_FLOOD: '#FF9100',
    ARP:        '#FFD600',
  };

  /** Return the display color for a packet */
  function getPacketColor(packet) {
    if (packet.is_attack && ATTACK_COLORS[packet.packet_type]) {
      return ATTACK_COLORS[packet.packet_type];
    }
    return STATUS_COLORS[packet.status] || '#1976D2';
  }

  // ── Label Helpers ────────────────────────────────────────────────────────────

  const STATUS_LABELS = {
    CREATED: 'Created', QUEUED: 'Queued', MOVING: 'Moving',
    AT_SWITCH: 'At Switch', AT_CONTROLLER: 'At Controller',
    FORWARDED: 'Forwarded', DELIVERED: 'Delivered',
    BLOCKED: 'Blocked', DROPPED: 'Dropped', COMPLETED: 'Done',
  };

  function getStatusLabel(status) {
    return STATUS_LABELS[status] || status;
  }

  return {
    easeInOutCubic, linear, getEasing,
    getPacketRadius, getPacketGlow, getPacketAlpha,
    interpolatePosition,
    getPacketColor, STATUS_COLORS, ATTACK_COLORS,
    getStatusLabel,
  };
})();

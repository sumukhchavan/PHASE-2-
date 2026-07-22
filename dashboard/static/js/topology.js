'use strict';
/**
 * topology.js — HTML5 Canvas-based SDN topology renderer.
 *
 * The most critical frontend file.
 * Renders the full SDN network with animated packets at 60 FPS using
 * a single <canvas> element and requestAnimationFrame — no DOM nodes
 * per packet, handles 1000+ packets smoothly.
 *
 * Architecture:
 *   TopologyCanvas.init(canvasId, topology)  — sets up nodes & links
 *   TopologyCanvas.applyFrame(frame)         — updates packet map from WS data
 *   TopologyCanvas.loadTopology(data)        — (re)loads topology graph
 *
 * Rendering pipeline (each frame):
 *   1. Clear canvas
 *   2. Draw grid background
 *   3. Draw link lines (with congestion colouring)
 *   4. Draw node shapes (host/switch/controller/server)
 *   5. Draw packets (circles with glow)
 *   6. Draw node labels
 *   7. requestAnimationFrame → repeat
 */

const TopologyCanvas = (() => {

  // ── State ──────────────────────────────────────────────────────────────────
  let _canvas  = null;
  let _ctx     = null;
  let _nodes   = {};         // node_id → node object (with pixel x,y)
  let _links   = [];         // [{node_a, node_b, is_congested}]
  let _packets = new Map();  // packet_id → packet object (from WS frame)
  let _width   = 0;
  let _height  = 0;
  let _animId  = null;
  let _running = false;
  let _flashRed = 0;         // attack flash intensity (0–1, fades over time)

  // Node icon text map (drawn as Unicode chars in canvas)
  const NODE_ICONS = {
    HOST:       '💻',
    SWITCH:     '⬡',
    CONTROLLER: '◆',
    SERVER:     '🖥',
    ATTACKER:   '☠',
  };

  // Node shape sizes
  const NODE_RADIUS = {
    HOST:       22,
    SWITCH:     26,
    CONTROLLER: 28,
    SERVER:     24,
    ATTACKER:   22,
  };

  // ── Init ───────────────────────────────────────────────────────────────────

  function init(canvasId, topology) {
    _canvas = document.getElementById(canvasId);
    if (!_canvas) { console.error('TopologyCanvas: canvas not found:', canvasId); return; }
    _ctx = _canvas.getContext('2d');
    _setSize();
    window.addEventListener('resize', Utils.debounce(_setSize, 150));
    if (topology) loadTopology(topology);
    _startLoop();
  }

  function _setSize() {
    if (!_canvas) return;
    const rect = _canvas.parentElement.getBoundingClientRect();
    _canvas.width  = rect.width  || 800;
    _canvas.height = _canvas.offsetHeight || 340;
    _width  = _canvas.width;
    _height = _canvas.height;
    // Recalculate pixel positions for all nodes
    Object.values(_nodes).forEach(n => _assignPixelPos(n));
  }

  // ── Topology Loading ───────────────────────────────────────────────────────

  function loadTopology(data) {
    if (!data) return;
    _nodes = {};
    _links = data.links || [];

    (data.nodes || []).forEach(n => {
      _nodes[n.node_id] = { ...n };
      _assignPixelPos(_nodes[n.node_id]);
    });
    console.log('[Topology] Loaded:', Object.keys(_nodes).length, 'nodes,', _links.length, 'links');
  }

  function _assignPixelPos(node) {
    // x,y are normalised 0.0–1.0 from the server
    const padding = 60;
    node.px = padding + node.x * (_width  - padding * 2);
    node.py = padding + node.y * (_height - padding * 2);
  }

  // ── Frame Application ──────────────────────────────────────────────────────

  /** Called by WS.on('animation_frame') every 100ms */
  function applyFrame(frame) {
    if (!frame || !frame.packets) return;

    // Update packet map (O(n) where n = active packets)
    const incoming = new Set();
    frame.packets.forEach(p => {
      incoming.add(p.packet_id);
      _packets.set(p.packet_id, p);
    });

    // Remove packets no longer in frame (completed + evicted)
    _packets.forEach((_, id) => {
      if (!incoming.has(id)) _packets.delete(id);
    });

    // Update link congestion from frame
    if (frame.link_states) {
      frame.link_states.forEach(ls => {
        const link = _links.find(l => l.link_id === ls.id);
        if (link) {
          link.is_congested = ls.congested;
          link.pps = ls.pps || 0;
        }
      });
    }
  }

  /** Flash topology red on attack detection */
  function flashAttack() {
    _flashRed = 1.0;
  }

  // ── Render Loop ────────────────────────────────────────────────────────────

  function _startLoop() {
    if (_running) return;
    _running = true;
    _loop();
  }

  function _stopLoop() {
    _running = false;
    if (_animId) cancelAnimationFrame(_animId);
  }

  function _loop() {
    if (!_running) return;
    _render();
    _animId = requestAnimationFrame(_loop);
  }

  // ── Rendering ──────────────────────────────────────────────────────────────

  function _render() {
    if (!_ctx || _width === 0) return;

    // 1. Clear
    _ctx.clearRect(0, 0, _width, _height);

    // 2. Background with optional attack flash
    _drawBackground();

    // 3. Links
    _drawLinks();

    // 4. Packets (drawn before nodes so nodes appear on top)
    _drawPackets();

    // 5. Nodes
    _drawNodes();

    // 6. Fade attack flash
    if (_flashRed > 0) _flashRed = Math.max(0, _flashRed - 0.015);
  }

  function _drawBackground() {
    // Dark radial gradient base
    const grad = _ctx.createRadialGradient(
      _width / 2, _height / 2, 0,
      _width / 2, _height / 2, Math.max(_width, _height) * 0.7
    );
    grad.addColorStop(0,   '#0d1528');
    grad.addColorStop(1,   '#080c18');
    _ctx.fillStyle = grad;
    _ctx.fillRect(0, 0, _width, _height);

    // Subtle grid dots
    _ctx.fillStyle = 'rgba(255,255,255,0.025)';
    const step = 28;
    for (let x = step; x < _width; x += step) {
      for (let y = step; y < _height; y += step) {
        _ctx.beginPath();
        _ctx.arc(x, y, 1, 0, Math.PI * 2);
        _ctx.fill();
      }
    }

    // Attack flash overlay
    if (_flashRed > 0) {
      _ctx.fillStyle = `rgba(255,23,68,${_flashRed * 0.12})`;
      _ctx.fillRect(0, 0, _width, _height);
    }
  }

  function _drawLinks() {
    _links.forEach(link => {
      const a = _nodes[link.node_a];
      const b = _nodes[link.node_b];
      if (!a || !b) return;

      const isCongested = link.is_congested;

      _ctx.beginPath();
      _ctx.moveTo(a.px, a.py);
      _ctx.lineTo(b.px, b.py);

      if (isCongested) {
        _ctx.strokeStyle = 'rgba(255,145,0,0.55)';
        _ctx.lineWidth   = 2.5;
        _ctx.shadowBlur  = 8;
        _ctx.shadowColor = 'rgba(255,145,0,0.4)';
      } else {
        _ctx.strokeStyle = 'rgba(255,255,255,0.10)';
        _ctx.lineWidth   = 1.5;
        _ctx.shadowBlur  = 0;
      }

      _ctx.setLineDash(isCongested ? [] : [6, 4]);
      _ctx.stroke();
      _ctx.setLineDash([]);
      _ctx.shadowBlur = 0;

      // Draw packet flow direction chevron at midpoint
      if (link.pps && link.pps > 0) {
        const mx = (a.px + b.px) / 2;
        const my = (a.py + b.py) / 2;
        _ctx.fillStyle = isCongested ? 'rgba(255,145,0,0.7)' : 'rgba(25,118,210,0.5)';
        _ctx.beginPath();
        _ctx.arc(mx, my, 3, 0, Math.PI * 2);
        _ctx.fill();
      }
    });
  }

  function _drawNodes() {
    Object.values(_nodes).forEach(node => {
      if (!node.px) return;
      const r      = NODE_RADIUS[node.node_type] || 22;
      const color  = node.color || '#1976D2';
      const isBlocked   = node.is_blocked;
      const isCongested = node.is_congested;

      // Glow
      _ctx.shadowBlur  = isBlocked ? 20 : (isCongested ? 14 : 8);
      _ctx.shadowColor = isBlocked ? 'rgba(255,23,68,0.7)' : Utils.hexToRgba(color, 0.5);

      // Node shape
      _ctx.beginPath();
      if (node.node_type === 'SWITCH') {
        _drawRoundedRect(_ctx, node.px - r, node.py - r, r * 2, r * 2, 8);
      } else if (node.node_type === 'CONTROLLER') {
        _drawHexagon(_ctx, node.px, node.py, r);
      } else {
        _ctx.arc(node.px, node.py, r, 0, Math.PI * 2);
      }

      // Fill: glass effect
      const fill = _ctx.createRadialGradient(node.px - 4, node.py - 4, 0, node.px, node.py, r);
      fill.addColorStop(0, Utils.hexToRgba(color, 0.35));
      fill.addColorStop(1, Utils.hexToRgba(color, 0.12));
      _ctx.fillStyle = fill;
      _ctx.fill();

      // Border
      _ctx.strokeStyle = isBlocked ? 'rgba(255,23,68,0.9)' : Utils.hexToRgba(color, 0.7);
      _ctx.lineWidth   = isBlocked ? 2.5 : 1.5;
      _ctx.stroke();

      _ctx.shadowBlur = 0;

      // Icon
      _ctx.font        = `${Math.floor(r * 0.7)}px Arial`;
      _ctx.textAlign   = 'center';
      _ctx.textBaseline = 'middle';
      _ctx.fillStyle   = 'rgba(255,255,255,0.9)';
      _ctx.fillText(NODE_ICONS[node.node_type] || '●', node.px, node.py);

      // Label below node
      _ctx.font        = 'bold 11px Inter, sans-serif';
      _ctx.fillStyle   = 'rgba(255,255,255,0.75)';
      _ctx.textBaseline = 'top';
      _ctx.fillText(node.label || node.node_id, node.px, node.py + r + 5);

      // IP below label (if present)
      if (node.ip_address) {
        _ctx.font      = '9px JetBrains Mono, monospace';
        _ctx.fillStyle = 'rgba(156,160,178,0.6)';
        _ctx.fillText(node.ip_address, node.px, node.py + r + 18);
      }

      // Congestion indicator
      if (isCongested && !isBlocked) {
        _ctx.font      = '10px Arial';
        _ctx.fillStyle = 'rgba(255,145,0,0.85)';
        _ctx.fillText('⚡', node.px + r - 4, node.py - r + 4);
      }
    });

    _ctx.textAlign   = 'left';
    _ctx.textBaseline = 'alphabetic';
  }

  function _drawPackets() {
    _packets.forEach(packet => {
      if (!packet.x && !packet.y) return;
      if (packet.status === 'COMPLETED') return;

      // Convert normalised coords to pixel coords
      const px = packet.x * _width;
      const py = packet.y * _height;

      const color  = packet.color || Animation.getPacketColor(packet);
      const radius = Animation.getPacketRadius(packet.status, packet.packet_type);
      const glow   = Animation.getPacketGlow(packet.status, packet.packet_type);
      const alpha  = Animation.getPacketAlpha(packet.status);

      if (radius <= 0 || alpha <= 0) return;

      _ctx.globalAlpha = alpha;
      _ctx.shadowBlur  = glow;
      _ctx.shadowColor = color;

      _ctx.beginPath();
      _ctx.arc(px, py, radius, 0, Math.PI * 2);

      // Fill
      const grad = _ctx.createRadialGradient(px - 1, py - 1, 0, px, py, radius);
      grad.addColorStop(0, Utils.hexToRgba(color, 0.95));
      grad.addColorStop(1, Utils.hexToRgba(color, 0.6));
      _ctx.fillStyle = grad;
      _ctx.fill();

      // Bright center dot for attack packets
      if (packet.is_attack) {
        _ctx.beginPath();
        _ctx.arc(px, py, radius * 0.35, 0, Math.PI * 2);
        _ctx.fillStyle = 'rgba(255,255,255,0.6)';
        _ctx.fill();
      }

      _ctx.shadowBlur  = 0;
      _ctx.globalAlpha = 1;
    });
  }

  // ── Shape Helpers ──────────────────────────────────────────────────────────

  function _drawRoundedRect(ctx, x, y, w, h, r) {
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function _drawHexagon(ctx, cx, cy, r) {
    ctx.moveTo(cx + r, cy);
    for (let i = 1; i <= 6; i++) {
      const angle = (Math.PI / 3) * i;
      ctx.lineTo(cx + r * Math.cos(angle), cy + r * Math.sin(angle));
    }
    ctx.closePath();
  }

  // ── Public API ─────────────────────────────────────────────────────────────

  return {
    init,
    loadTopology,
    applyFrame,
    flashAttack,
    stopLoop: _stopLoop,
  };

})();

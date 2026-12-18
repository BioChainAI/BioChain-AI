/* Saturn code-key background.
 *
 * A fixed, decorative canvas behind the page: a ringed Saturn whose three rings
 * are split into 3, 6 and 9 key slices (the tiers of the Saturn Parity Protocol
 * sieve), with 64-bit SHD-CCP style code-keys riding the rings. Every few
 * seconds one key flips a nibble and its ring slice glows, like a parity check.
 *
 * Usage: <script src="assets/saturn-codekeys.js" defer data-accent="#00d4ff"></script>
 * Optional data attributes: data-accent, data-gold, data-opacity (0..1).
 * Draws a single still frame when the visitor prefers reduced motion, and
 * pauses while the tab is hidden.
 */
(function () {
  'use strict';
  var script = document.currentScript || {};
  var ds = script.dataset || {};
  var ACCENT = ds.accent || '#00d4ff';
  var GOLD = ds.gold || '#d4af37';
  var OPACITY = ds.opacity ? parseFloat(ds.opacity) : 0.55;

  function start() {
    if (document.getElementById('saturn-codekeys')) return;
    var canvas = document.createElement('canvas');
    canvas.id = 'saturn-codekeys';
    canvas.setAttribute('aria-hidden', 'true');
    canvas.style.cssText = 'position:fixed;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none;opacity:' + OPACITY;
    document.body.insertBefore(canvas, document.body.firstChild);
    var ctx = canvas.getContext('2d');
    if (!ctx) return;

    var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var W = 0, H = 0, DPR = 1, cx = 0, cy = 0, R = 0;
    var TILT = -0.36, FLAT = 0.3;

    // Deterministic pseudo-random keys, so the page looks the same on every visit.
    var seed = 2654435761 >>> 0;
    function rnd() { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; }
    function hex4() { return ('000' + Math.floor(rnd() * 65536).toString(16).toUpperCase()).slice(-4); }

    // Inner, mid and outer rings: 3, 6 and 9 slices.
    var rings = [
      { r: 1.45, slices: 3, gap: 0.16, speed: 0.022, width: 2.2, keys: [] },
      { r: 1.85, slices: 6, gap: 0.12, speed: -0.015, width: 1.6, keys: [] },
      { r: 2.3, slices: 9, gap: 0.09, speed: 0.01, width: 1.2, keys: [] }
    ];
    rings.forEach(function (ring) {
      ring.rot = rnd() * Math.PI * 2;
      for (var i = 0; i < ring.slices; i++) {
        ring.keys.push({ text: '0x' + hex4() + '_' + hex4() + '_' + hex4() + '_' + hex4(), slice: i, glow: 0 });
      }
    });

    function resize() {
      DPR = Math.min(window.devicePixelRatio || 1, 1.5);
      W = window.innerWidth; H = window.innerHeight;
      canvas.width = Math.round(W * DPR); canvas.height = Math.round(H * DPR);
      ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
      var narrow = W < 760;
      cx = narrow ? W * 0.62 : W * 0.74;
      cy = narrow ? H * 0.26 : H * 0.36;
      R = Math.min(W * (narrow ? 0.15 : 0.1), H * 0.15);
    }

    // A point on ring radius rr at angle t, in screen space.
    function ringPoint(rr, t) {
      var x = Math.cos(t) * rr * R, y = Math.sin(t) * rr * R * FLAT;
      var c = Math.cos(TILT), s = Math.sin(TILT);
      return [cx + x * c - y * s, cy + x * s + y * c];
    }

    function rgba(hexColor, a) {
      var h = hexColor.replace('#', '');
      if (h.length === 3) h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];
      var n = parseInt(h, 16);
      return 'rgba(' + (n >> 16 & 255) + ',' + (n >> 8 & 255) + ',' + (n & 255) + ',' + a + ')';
    }

    // Draws the part of every ring that lies behind (back = true) or in front of the planet.
    function drawRings(back) {
      rings.forEach(function (ring, ri) {
        var span = Math.PI * 2 / ring.slices;
        for (var i = 0; i < ring.slices; i++) {
          var key = ring.keys[i];
          var a0 = ring.rot + i * span + ring.gap / 2, a1 = a0 + span - ring.gap;
          ctx.beginPath();
          var drawing = false;
          for (var t = a0; t <= a1 + 1e-6; t += 0.03) {
            var isBack = Math.sin(t) < 0;
            if (isBack !== back) { drawing = false; continue; }
            var p = ringPoint(ring.r, t);
            if (!drawing) { ctx.moveTo(p[0], p[1]); drawing = true; } else ctx.lineTo(p[0], p[1]);
          }
          var g = key.glow;
          ctx.strokeStyle = g > 0.02 ? rgba(ACCENT, 0.35 + 0.6 * g) : rgba(ri === 1 ? ACCENT : GOLD, back ? 0.3 : 0.6);
          ctx.lineWidth = ring.width + g * 2;
          ctx.stroke();

          // The code-key rides the middle of its slice.
          var tm = (a0 + a1) / 2;
          if (back || Math.sin(tm) < 0.12) continue; // keys are read on the near side only
          var p2 = ringPoint(ring.r + 0.09, tm);
          var depth = (Math.sin(tm) + 1) / 2; // 0 at the back, 1 at the front
          ctx.font = (9 + depth * 3) + 'px "JetBrains Mono", ui-monospace, monospace';
          ctx.fillStyle = g > 0.02 ? rgba(ACCENT, 0.5 + 0.5 * g) : rgba('#e2e8f0', 0.12 + depth * 0.3);
          ctx.textAlign = 'center';
          ctx.fillText(key.text, p2[0], p2[1]);
        }
      });
    }

    function drawPlanet(time) {
      // Body with soft bands.
      var grad = ctx.createRadialGradient(cx - R * 0.35, cy - R * 0.4, R * 0.1, cx, cy, R);
      grad.addColorStop(0, rgba('#f8e7b0', 0.55));
      grad.addColorStop(0.55, rgba(GOLD, 0.35));
      grad.addColorStop(1, rgba('#3a2a08', 0.55));
      ctx.save();
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2); ctx.fillStyle = grad; ctx.fill();
      ctx.clip();
      ctx.translate(cx, cy); ctx.rotate(TILT);
      for (var b = -4; b <= 4; b++) {
        ctx.fillStyle = rgba(b % 2 ? '#000000' : '#fff3cf', b % 2 ? 0.08 : 0.05);
        ctx.fillRect(-R, b * R * 0.22 - R * 0.05, R * 2, R * 0.1);
      }
      // Saturn's north-polar hexagon, drawn as a turning code-key glyph.
      ctx.strokeStyle = rgba(ACCENT, 0.35); ctx.lineWidth = 1;
      ctx.beginPath();
      for (var k = 0; k <= 6; k++) {
        var ang = k * Math.PI / 3 + time * 0.00005;
        var hx = Math.cos(ang) * R * 0.32, hy = -R * 0.72 + Math.sin(ang) * R * 0.1;
        if (k) ctx.lineTo(hx, hy); else ctx.moveTo(hx, hy);
      }
      ctx.stroke();
      ctx.restore();
      // Rim light.
      ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2);
      ctx.strokeStyle = rgba(ACCENT, 0.18); ctx.lineWidth = 1; ctx.stroke();
    }

    function drawStars() {
      var s = 7;
      for (var i = 0; i < 70; i++) {
        s = (s * 1103515245 + 12345) >>> 0; var x = (s % 10000) / 10000 * W;
        s = (s * 1103515245 + 12345) >>> 0; var y = (s % 10000) / 10000 * H;
        s = (s * 1103515245 + 12345) >>> 0;
        ctx.fillStyle = 'rgba(226,232,240,' + (0.08 + (s % 100) / 600) + ')';
        ctx.fillRect(x, y, 1.2, 1.2);
      }
    }

    function frame(time, dt) {
      ctx.clearRect(0, 0, W, H);
      drawStars();
      rings.forEach(function (ring) {
        ring.rot += ring.speed * dt;
        ring.keys.forEach(function (k) { k.glow *= Math.pow(0.25, dt); });
      });
      drawRings(true);
      drawPlanet(time);
      drawRings(false);
    }

    // Parity check: one key flips a nibble and glows.
    function flip() {
      var ring = rings[Math.floor(Math.random() * rings.length)];
      var key = ring.keys[Math.floor(Math.random() * ring.keys.length)];
      var chars = key.text.split('');
      var idx = [];
      for (var i = 2; i < chars.length; i++) if (chars[i] !== '_') idx.push(i);
      var pos = idx[Math.floor(Math.random() * idx.length)];
      chars[pos] = Math.floor(Math.random() * 16).toString(16).toUpperCase();
      key.text = chars.join('');
      key.glow = 1;
    }

    resize();
    window.addEventListener('resize', function () { resize(); if (reduce) frame(0, 0); });
    if (reduce) { frame(0, 0); return; }

    var last = 0, acc = 0, nextFlip = 1.5;
    function loop(now) {
      requestAnimationFrame(loop);
      if (document.hidden) { last = now; return; }
      var dt = last ? Math.min((now - last) / 1000, 0.1) : 0;
      last = now; acc += dt;
      if (acc < 1 / 30) return; // about 30 frames a second is plenty for a backdrop
      nextFlip -= acc;
      if (nextFlip <= 0) { flip(); nextFlip = 1.2 + Math.random() * 2; }
      frame(now, acc); acc = 0;
    }
    requestAnimationFrame(loop);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();
})();

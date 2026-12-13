/* ce shared viewer: one file for every project. Data comes from data.js (window.PARTS).
   Orthographic software renderer on a 2D canvas: no external libraries, works from file:// and from any static host. */
(function () {
  "use strict";
  var D = window.PARTS, F = (window.VIEW_FEATURES || []);
  var has = function (f) { return F.indexOf(f) >= 0; };
  var cv = document.getElementById("stage"), cx = cv.getContext("2d");
  var ui = document.getElementById("ui");
  var yaw = 35 * Math.PI / 180, pitch = 25 * Math.PI / 180, zoom = 1, explode = 0;
  var hidden = {}, picks = [], vertsCache = null;
  var lo = D.bbox_min, hi = D.bbox_max;
  var ctr = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2];
  var span = Math.max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) || 1;

  function shade(hex, k) {
    var n = parseInt(hex.replace("#", ""), 16);
    var r = (n >> 16) & 255, g = (n >> 8) & 255, b = n & 255;
    return "rgb(" + Math.round(r * k) + "," + Math.round(g * k) + "," + Math.round(b * k) + ")";
  }
  function offset(p) {
    var c = [p.min[0] + p.size[0] / 2 - ctr[0], p.min[1] + p.size[1] / 2 - ctr[1], p.min[2] + p.size[2] / 2 - ctr[2]];
    return [c[0] * explode, c[1] * explode, c[2] * explode];
  }
  function rot(v) {
    var cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    var x1 = v[0] * cy - v[1] * sy, y1 = v[0] * sy + v[1] * cy;
    return [x1, y1 * cp - v[2] * sp, y1 * sp + v[2] * cp];
  }
  function scale() { return Math.min(cv.width, cv.height) / (span * 1.9) * zoom; }
  function toScreen(w) {
    var r = rot([w[0] - ctr[0], w[1] - ctr[1], w[2] - ctr[2]]), s = scale();
    return [cv.width / 2 + r[0] * s, cv.height / 2 - r[2] * s, r[1]];
  }
  var FACES = [
    [[0, 0, 1], [[0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], 1.0],
    [[0, 0, -1], [[0, 1, 0], [1, 1, 0], [1, 0, 0], [0, 0, 0]], 0.5],
    [[0, -1, 0], [[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], 0.85],
    [[0, 1, 0], [[1, 1, 0], [0, 1, 0], [0, 1, 1], [1, 1, 1]], 0.6],
    [[-1, 0, 0], [[0, 1, 0], [0, 0, 0], [0, 0, 1], [0, 1, 1]], 0.7],
    [[1, 0, 0], [[1, 0, 0], [1, 1, 0], [1, 1, 1], [1, 0, 1]], 0.78]
  ];
  function draw() {
    cx.clearRect(0, 0, cv.width, cv.height);
    var faces = [], verts = [];
    D.pieces.forEach(function (p, pi) {
      if (hidden[p.material]) return;
      var o = offset(p);
      FACES.forEach(function (f) {
        var n = rot(f[0]);
        if (n[1] >= 0) return; // back face
        var pts = f[1].map(function (c) {
          return toScreen([p.min[0] + c[0] * p.size[0] + o[0], p.min[1] + c[1] * p.size[1] + o[1], p.min[2] + c[2] * p.size[2] + o[2]]);
        });
        var d = (pts[0][2] + pts[1][2] + pts[2][2] + pts[3][2]) / 4;
        faces.push({ pts: pts, d: d, c: p.color, k: f[2] });
      });
      for (var i = 0; i < 8; i++) {
        var w = [p.min[0] + (i & 1) * p.size[0], p.min[1] + ((i >> 1) & 1) * p.size[1], p.min[2] + ((i >> 2) & 1) * p.size[2]];
        var s = toScreen([w[0] + o[0], w[1] + o[1], w[2] + o[2]]);
        verts.push({ s: s, w: w });
      }
    });
    faces.sort(function (a, b) { return b.d - a.d; });
    faces.forEach(function (f) {
      cx.beginPath();
      cx.moveTo(f.pts[0][0], f.pts[0][1]);
      for (var i = 1; i < 4; i++) cx.lineTo(f.pts[i][0], f.pts[i][1]);
      cx.closePath();
      cx.fillStyle = shade(f.c, f.k);
      cx.fill();
      cx.strokeStyle = "rgba(0,0,0,.45)";
      cx.lineWidth = 1;
      cx.stroke();
    });
    if (has("labels")) {
      cx.fillStyle = "#111"; cx.font = "11px sans-serif"; cx.textAlign = "center";
      D.pieces.forEach(function (p) {
        if (hidden[p.material]) return;
        var o = offset(p);
        var s = toScreen([p.min[0] + p.size[0] / 2 + o[0], p.min[1] + p.size[1] / 2 + o[1], p.min[2] + p.size[2] / 2 + o[2]]);
        cx.fillText(p.id, s[0], s[1]);
      });
    }
    vertsCache = verts;
    if (picks.length) {
      cx.strokeStyle = "#d00"; cx.fillStyle = "#d00"; cx.lineWidth = 2; cx.font = "13px sans-serif";
      picks.forEach(function (pk) {
        var s = toScreen(pk);
        cx.beginPath(); cx.arc(s[0], s[1], 5, 0, 7); cx.fill();
      });
      if (picks.length === 2) {
        var a = toScreen(picks[0]), b = toScreen(picks[1]);
        cx.beginPath(); cx.moveTo(a[0], a[1]); cx.lineTo(b[0], b[1]); cx.stroke();
        var dx = picks[0][0] - picks[1][0], dy = picks[0][1] - picks[1][1], dz = picks[0][2] - picks[1][2];
        var dist = Math.sqrt(dx * dx + dy * dy + dz * dz);
        cx.textAlign = "left";
        cx.fillText(dist.toFixed(1) + " mm  (dx " + Math.abs(dx).toFixed(0) + ", dy " + Math.abs(dy).toFixed(0) + ", dz " + Math.abs(dz).toFixed(0) + ")", (a[0] + b[0]) / 2 + 8, (a[1] + b[1]) / 2 - 8);
        document.getElementById("measure-out") && (document.getElementById("measure-out").textContent = dist.toFixed(1) + " mm");
      }
    }
  }
  function resize() {
    cv.width = cv.clientWidth * (window.devicePixelRatio || 1);
    cv.height = cv.clientHeight * (window.devicePixelRatio || 1);
    draw();
  }
  var drag = null;
  cv.addEventListener("mousedown", function (e) { drag = { x: e.clientX, y: e.clientY, moved: false }; });
  window.addEventListener("mouseup", function (e) {
    if (drag && !drag.moved && has("measure") && vertsCache) {
      var r = cv.getBoundingClientRect(), k = cv.width / r.width;
      var mx = (e.clientX - r.left) * k, my = (e.clientY - r.top) * k, best = null, bd = 18 * k;
      vertsCache.forEach(function (v) {
        var d = Math.hypot(v.s[0] - mx, v.s[1] - my);
        if (d < bd) { bd = d; best = v.w; }
      });
      if (best) { if (picks.length >= 2) picks = []; picks.push(best); draw(); }
    }
    drag = null;
  });
  window.addEventListener("mousemove", function (e) {
    if (!drag) return;
    var dx = e.clientX - drag.x, dy = e.clientY - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    if (drag.moved) {
      yaw += dx * 0.01; pitch = Math.max(-1.5, Math.min(1.5, pitch + dy * 0.01));
      drag.x = e.clientX; drag.y = e.clientY; draw();
    }
  });
  cv.addEventListener("wheel", function (e) { e.preventDefault(); zoom = Math.max(0.3, Math.min(8, zoom * (e.deltaY < 0 ? 1.1 : 0.9))); draw(); }, { passive: false });

  var html = "<b>" + D.name + "</b> <span class='dim'>rev " + D.rev + ", " + D.pieces.length + " pieces</span>";
  if (has("explode")) html += "<div><label>explode <input id='ex' type='range' min='0' max='1.2' step='0.02' value='0'></label></div>";
  if (has("measure")) html += "<div>measure: click two corners <span id='measure-out'></span> <button id='mclear'>clear</button></div>";
  if (has("materials")) {
    var seen = {};
    html += "<div>";
    D.pieces.forEach(function (p) {
      if (seen[p.material]) return; seen[p.material] = 1;
      html += "<label class='sw'><input type='checkbox' data-m='" + p.material + "' checked><i style='background:" + p.color + "'></i>" + p.material + "</label> ";
    });
    html += "</div>";
  }
  ui.innerHTML = html;
  var ex = document.getElementById("ex");
  if (ex) ex.addEventListener("input", function () { explode = parseFloat(ex.value); draw(); });
  var mc = document.getElementById("mclear");
  if (mc) mc.addEventListener("click", function () { picks = []; var o = document.getElementById("measure-out"); if (o) o.textContent = ""; draw(); });
  Array.prototype.forEach.call(ui.querySelectorAll("input[data-m]"), function (el) {
    el.addEventListener("change", function () { hidden[el.getAttribute("data-m")] = !el.checked; draw(); });
  });
  window.addEventListener("resize", resize);
  resize();
  document.body.setAttribute("data-ready", "1");
})();

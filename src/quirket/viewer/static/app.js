// Quirket viewer: waveforms on the left, the board on the right, linked by net.
"use strict";

const PALETTE = ["#5aa9ff", "#ff7a59", "#5fd18b", "#f2c94c", "#c77dff", "#3fd0d4",
  "#ff6fae", "#b5d45a", "#ffa94d", "#8fa3ff"];
const ROW_H = 64, DIG_H = 30, LABEL_W = 170, AXIS_H = 26;

const S = {
  info: null, t0: 0, t1: 1, full: [0, 1], rows: [], sel: -1, cursorA: null, cursorB: null,
  colorIdx: 0, board: null, values: null, vcolor: false, layersOn: {}, flip: false,
  view: null, sim2board: {}, hover: null, showRefs: true,
};

const $ = (id) => document.getElementById(id);
const api = (path) => (window.__QUIRKET_STATIC ? staticApi(path)
  : fetch(path).then((r) => r.json()));

// ------------------------------------------------- self-contained page (quirket view --html)
// Answers the server's four requests from data embedded in the page; mirrors viewer/data.py.
let STATIC_DATA = null;
async function unpackF64(b64) {
  const bin = Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
  const stream = new Blob([bin]).stream().pipeThrough(new DecompressionStream("gzip"));
  return new Float64Array(await new Response(stream).arrayBuffer());
}
async function staticData() {
  if (STATIC_DATA) return STATIC_DATA;
  const P = window.__QUIRKET_STATIC;
  const t = await unpackF64(P.t), y = await unpackF64(P.y);
  const col = {};
  P.cols.forEach((n, k) => { col[n] = y.subarray(k * P.n, (k + 1) * P.n); });
  STATIC_DATA = { P, t, col, zero: new Float64Array(P.n) };
  return STATIC_DATA;
}
function bisect(a, x, right) {  // numpy searchsorted, side "left" or "right"
  let lo = 0, hi = a.length;
  while (lo < hi) { const m = (lo + hi) >> 1; if (right ? a[m] <= x : a[m] < x) lo = m + 1; else hi = m; }
  return lo;
}
function digitalAt(ev, t) { let lv = "Z"; for (const e of ev) { if (e[0] <= t) lv = e[1]; else break; } return lv; }
async function staticApi(path) {
  const D = await staticData(), P = D.P;
  const u = new URL(path, "http://x"), q = Object.fromEntries(u.searchParams);
  if (u.pathname === "/api/info") return P.info;
  if (u.pathname === "/api/board") return P.board;
  if (u.pathname === "/api/values") {
    const t = parseFloat(q.t), T = D.t;
    const k = Math.min(Math.max(bisect(T, t, false), 1), T.length - 1);
    const ta = T[k - 1], tb = T[k], f = tb === ta ? 0 : (t - ta) / (tb - ta);
    const v = { GND: 0 };
    for (const n of P.cols) if (!n.startsWith("#")) { const c = D.col[n]; v[n] = c[k - 1] + f * (c[k] - c[k - 1]); }
    for (const [n, ev] of Object.entries(P.digital)) v[n] = digitalAt(ev, t);
    return { t, v };
  }
  if (u.pathname === "/api/wave") {
    const net = q.net, t0 = parseFloat(q.t0), t1 = parseFloat(q.t1);
    const px = Math.max(16, Math.min(parseInt(q.px || "1000", 10), 8000));
    if (P.digital[net]) {
      const ev = P.digital[net];
      const before = ev.filter((e) => e[0] <= t0);
      return { net, kind: "digital", start: String(before.length ? before[before.length - 1][1] : "Z"),
        events: ev.filter((e) => t0 < e[0] && e[0] <= t1).map((e) => [e[0], String(e[1])]) };
    }
    const key = net.startsWith("i:") ? "#i:" + net.slice(2) : net;
    const y = key === "GND" ? D.zero : D.col[key];
    if (!y) return { error: `net '${net}' was not recorded` };
    const T = D.t;
    const i0 = Math.max(0, bisect(T, t0, true) - 1), i1 = Math.min(T.length, bisect(T, t1, false) + 1);
    const tt = T.subarray(i0, i1), yy = y.subarray(i0, i1);
    if (tt.length <= 3 * px) return { net, kind: "analog", t: Array.from(tt), y: Array.from(yy) };
    const starts = [];
    for (let j = 0; j < px; j++) {
      const s = bisect(tt, tt[0] + (tt[tt.length - 1] - tt[0]) * j / px, false);
      if (s < tt.length && (!starts.length || s !== starts[starts.length - 1])) starts.push(s);
    }
    const tc = [], lo = [], hi = [];
    starts.forEach((s, j) => {
      const e = j + 1 < starts.length ? starts[j + 1] : tt.length;
      let a = yy[s], b = yy[s];
      for (let m = s + 1; m < e; m++) { if (yy[m] < a) a = yy[m]; if (yy[m] > b) b = yy[m]; }
      tc.push(tt[s]); lo.push(a); hi.push(b);
    });
    return { net, kind: "minmax", t: tc, lo, hi };
  }
  return { error: "not found" };
}

// ---------------------------------------------------------------------------------- units
function fmtT(t) {
  const a = Math.abs(t);
  if (a === 0) return "0 s";
  if (a < 1e-9) return (t * 1e12).toFixed(1) + " ps";
  if (a < 1e-6) return (t * 1e9).toFixed(a < 1e-8 ? 2 : 1) + " ns";
  if (a < 1e-3) return (t * 1e6).toFixed(a < 1e-5 ? 3 : 2) + " µs";
  if (a < 1) return (t * 1e3).toFixed(3) + " ms";
  return t.toFixed(4) + " s";
}
function fmtV(v, unit) {
  if (typeof v !== "number") return String(v);
  const a = Math.abs(v);
  if (a !== 0 && a < 1e-3) return (v * 1e6).toFixed(1) + " µ" + unit;
  if (a !== 0 && a < 1) return (v * 1e3).toFixed(1) + " m" + unit;
  return v.toFixed(3) + " " + unit;
}
function niceStep(span, target) {
  const raw = span / Math.max(1, target), mag = Math.pow(10, Math.floor(Math.log10(raw)));
  for (const m of [1, 2, 5, 10]) if (raw <= m * mag) return m * mag;
  return 10 * mag;
}

// ---------------------------------------------------------------------------------- nets
function netEntry(name) { return S.info.nets.find((n) => n.name === name); }

function renderNetList() {
  const q = $("search").value.trim().toLowerCase();
  const ul = $("nets");
  ul.textContent = "";
  const added = new Set(S.rows.map((r) => r.net));
  let shown = 0;
  const items = S.info.nets.concat(S.info.currents.map((c) => ({ name: "i:" + c, kind: "current", pins: [] })));
  for (const n of items) {
    if (q && !n.name.toLowerCase().includes(q)) continue;
    if (++shown > 600) break;
    const li = document.createElement("li");
    if (added.has(n.name)) li.className = "added";
    const k = document.createElement("span");
    k.className = "k";
    k.textContent = n.kind === "digital" ? "D" : n.kind === "current" ? "I" : "V";
    const nm = document.createElement("span");
    nm.textContent = n.name;
    li.append(k, nm);
    if (n.board) {
      const b = document.createElement("span");
      b.className = "b";
      b.textContent = "board";
      li.append(b);
    }
    li.title = n.pins && n.pins.length ? n.name + "\n" + n.pins.join(", ") : n.name;
    li.onclick = () => addRow(n.name);
    ul.append(li);
  }
  $("netcount").textContent = `${S.info.nets.length} nets` + (q ? `, ${shown} shown` : "");
}

async function addRow(net) {
  const existing = S.rows.findIndex((r) => r.net === net);
  if (existing >= 0) { S.sel = existing; drawWaves(); return; }
  const e = netEntry(net);
  const kind = net.startsWith("i:") ? "analog" : e ? e.kind : "analog";
  const row = { net, kind, color: PALETTE[S.colorIdx++ % PALETTE.length], data: null,
    lo: null, hi: null, unit: net.startsWith("i:") ? "A" : "V" };
  S.rows.push(row);
  S.sel = S.rows.length - 1;
  if (kind !== "digital") {  // fixed vertical scale from the whole run
    const full = await api(`/api/wave?net=${encodeURIComponent(net)}&t0=${S.full[0]}&t1=${S.full[1]}&px=2000`);
    if (full.error || !(full.y || full.lo)) {
      console.error(`wave ${net}: ${full.error || "kind " + full.kind}`);
      S.rows.pop(); renderNetList(); return;
    }
    const ys = full.kind === "minmax" ? full.lo.concat(full.hi) : full.y;
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (hi - lo < 1e-9) { lo -= 0.5; hi += 0.5; }
    const pad = (hi - lo) * 0.08;
    row.lo = lo - pad; row.hi = hi + pad;
  }
  renderNetList();
  await fetchRow(row);
  drawWaves();
  drawBoard();
}

function removeRow(i) {
  S.rows.splice(i, 1);
  S.sel = Math.min(S.sel, S.rows.length - 1);
  renderNetList(); drawWaves(); drawBoard();
}

async function fetchRow(row) {
  const px = Math.max(200, $("wavecanvas").clientWidth - LABEL_W);
  row.data = await api(`/api/wave?net=${encodeURIComponent(row.net)}&t0=${S.t0}&t1=${S.t1}&px=${px}`);
}

let fetchTimer = null;
function refetch() {
  clearTimeout(fetchTimer);
  fetchTimer = setTimeout(async () => {
    await Promise.all(S.rows.map(fetchRow));
    drawWaves();
  }, 60);
}

// ---------------------------------------------------------------------------------- waves
function rowHeight(r) { return r.kind === "digital" ? DIG_H : ROW_H; }

function layoutCanvas(cv, h) {
  const dpr = window.devicePixelRatio || 1, w = cv.clientWidth;
  if (h !== undefined) cv.style.height = h + "px";
  const hh = cv.clientHeight;
  if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(hh * dpr)) {
    cv.width = Math.round(w * dpr); cv.height = Math.round(hh * dpr);
  }
  const ctx = cv.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return [ctx, w, hh];
}

const tx = (t, w) => LABEL_W + ((t - S.t0) / (S.t1 - S.t0)) * (w - LABEL_W - 8);
const xt = (x, w) => S.t0 + ((x - LABEL_W) / (w - LABEL_W - 8)) * (S.t1 - S.t0);

function drawWaves() {
  const cv = $("wavecanvas");
  const total = S.rows.reduce((a, r) => a + rowHeight(r), 0) + AXIS_H + 4;
  const wrapH = $("wavewrap").clientHeight;
  const [ctx, w, h] = layoutCanvas(cv, Math.max(total, wrapH));
  ctx.fillStyle = "#15171a"; ctx.fillRect(0, 0, w, h);
  // grid + axis
  const step = niceStep(S.t1 - S.t0, Math.max(2, Math.floor((w - LABEL_W) / 110)));
  ctx.font = "11px system-ui"; ctx.textAlign = "center";
  for (let t = Math.ceil(S.t0 / step) * step; t <= S.t1; t += step) {
    const x = tx(t, w);
    ctx.strokeStyle = "#262a30"; ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h - AXIS_H); ctx.stroke();
    ctx.fillStyle = "#8a919b"; ctx.fillText(fmtT(t), x, h - 9);
  }
  let y = 0;
  S.rows.forEach((r, i) => {
    const rh = rowHeight(r);
    if (i === S.sel) { ctx.fillStyle = "#1f242b"; ctx.fillRect(0, y, w, rh); }
    ctx.strokeStyle = "#2c3036"; ctx.beginPath(); ctx.moveTo(0, y + rh + 0.5); ctx.lineTo(w, y + rh + 0.5); ctx.stroke();
    // label
    ctx.fillStyle = r.color; ctx.fillRect(8, y + rh / 2 - 5, 10, 10);
    ctx.fillStyle = "#d9dde3"; ctx.textAlign = "left"; ctx.font = "12px system-ui";
    ctx.fillText(clip(ctx, r.net, LABEL_W - 44), 24, y + rh / 2 + 4);
    ctx.fillStyle = "#8a919b"; ctx.fillText("×", LABEL_W - 16, y + rh / 2 + 4);
    if (r.kind !== "digital" && r.lo !== null) {
      ctx.font = "10px system-ui";
      ctx.fillText(fmtV(r.hi, r.unit), 24, y + 11);
      ctx.fillText(fmtV(r.lo, r.unit), 24, y + rh - 4);
    }
    ctx.save(); ctx.beginPath(); ctx.rect(LABEL_W, y, w - LABEL_W, rh); ctx.clip();
    if (r.data) drawTrace(ctx, r, y, rh, w);
    ctx.restore();
    y += rh;
  });
  for (const [c, col] of [[S.cursorA, "#f2c94c"], [S.cursorB, "#9b8cff"]]) {
    if (c === null || c < S.t0 || c > S.t1) continue;
    const x = tx(c, w);
    ctx.strokeStyle = col; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h - AXIS_H); ctx.stroke(); ctx.setLineDash([]);
  }
  updateReadout();
}

function clip(ctx, s, maxw) {
  if (ctx.measureText(s).width <= maxw) return s;
  while (s.length > 3 && ctx.measureText("…" + s).width > maxw) s = s.slice(1);
  return "…" + s;
}

function drawTrace(ctx, r, y, rh, w) {
  const d = r.data;
  ctx.strokeStyle = r.color; ctx.fillStyle = r.color; ctx.lineWidth = 1.25;
  if (d.kind === "digital") {
    const yHi = y + 6, yLo = y + rh - 6, yMid = y + rh / 2;
    const lvY = (v) => (v === "1" || v === "H" ? yHi : v === "0" || v === "L" ? yLo : yMid);
    let lv = d.start, x0 = LABEL_W;
    const seg = (xa, xb, v) => {
      if (v === "X" || v === "Z") {
        ctx.save(); ctx.globalAlpha = v === "X" ? 0.35 : 0.15; ctx.fillRect(xa, yHi, xb - xa, yLo - yHi); ctx.restore();
      }
      ctx.beginPath(); ctx.moveTo(xa, lvY(v)); ctx.lineTo(xb, lvY(v)); ctx.stroke();
    };
    for (const [t, v] of d.events) {
      const x = tx(t, w);
      seg(x0, x, lv);
      ctx.beginPath(); ctx.moveTo(x, lvY(lv)); ctx.lineTo(x, lvY(v)); ctx.stroke();
      lv = v; x0 = x;
    }
    seg(x0, w, lv);
    return;
  }
  const yv = (v) => y + 4 + (1 - (v - r.lo) / (r.hi - r.lo)) * (rh - 8);
  if (d.kind === "minmax") {
    ctx.beginPath();
    for (let i = 0; i < d.t.length; i++) {
      const x = tx(d.t[i], w);
      ctx.moveTo(x, yv(d.hi[i])); ctx.lineTo(x, yv(d.lo[i]) + 0.5);
      if (i + 1 < d.t.length) { ctx.moveTo(x, yv(d.lo[i])); ctx.lineTo(tx(d.t[i + 1], w), yv(d.lo[i + 1])); }
    }
    ctx.stroke();
  } else {
    ctx.beginPath();
    d.t.forEach((t, i) => { const x = tx(t, w), yy = yv(d.y[i]); i ? ctx.lineTo(x, yy) : ctx.moveTo(x, yy); });
    ctx.stroke();
  }
}

function valueAt(r, t) {
  const d = r.data;
  if (!d) return null;
  if (d.kind === "digital") {
    let v = d.start;
    for (const [te, lv] of d.events) { if (te <= t) v = lv; else break; }
    return v;
  }
  const ys = d.kind === "minmax" ? d.hi : d.y;
  const ts = d.t;
  if (!ts.length) return null;
  let k = ts.findIndex((x) => x >= t);
  if (k <= 0) return ys[Math.max(0, k)];
  const f = (t - ts[k - 1]) / (ts[k] - ts[k - 1] || 1);
  return ys[k - 1] + f * (ys[k] - ys[k - 1]);
}

function updateReadout() {
  const el = $("readout");
  const parts = [];
  if (S.cursorA !== null) parts.push(`A <b>${fmtT(S.cursorA)}</b>`);
  if (S.cursorB !== null) parts.push(`B <b>${fmtT(S.cursorB)}</b>`);
  if (S.cursorA !== null && S.cursorB !== null) {
    const dt = S.cursorB - S.cursorA;
    parts.push(`Δt <b>${fmtT(dt)}</b> (${dt ? (1 / Math.abs(dt)).toExponential(3) : "∞"} Hz)`);
  }
  const r = S.rows[S.sel];
  if (r && S.cursorA !== null) {
    const a = valueAt(r, S.cursorA);
    parts.push(`<span style="color:${r.color}">${r.net}</span> @A <b>${fmtV(a, r.unit)}</b>`);
    if (S.cursorB !== null && r.kind !== "digital") {
      const b = valueAt(r, S.cursorB);
      parts.push(`@B <b>${fmtV(b, r.unit)}</b> Δ <b>${fmtV(b - a, r.unit)}</b>`);
    }
  }
  el.innerHTML = parts.length ? parts.join(" &nbsp; ") : "Click on the waveforms to place cursor A (shift-click for B).";
}

function setupWaveEvents() {
  const cv = $("wavecanvas");
  let drag = null;
  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    const w = cv.clientWidth, t = xt(Math.max(LABEL_W, e.offsetX), w);
    const k = e.deltaY > 0 ? 1.25 : 0.8;
    let t0 = t - (t - S.t0) * k, t1 = t + (S.t1 - t) * k;
    const minSpan = (S.full[1] - S.full[0]) * 1e-7;
    if (t1 - t0 < minSpan) return;
    S.t0 = Math.max(S.full[0], t0); S.t1 = Math.min(S.full[1], t1);
    drawWaves(); refetch(); updateRange();
  }, { passive: false });
  cv.addEventListener("mousedown", (e) => { drag = { x: e.offsetX, y: e.offsetY, t0: S.t0, t1: S.t1, moved: false }; });
  window.addEventListener("mousemove", (e) => {
    if (!drag) return;
    const dx = e.clientX - cv.getBoundingClientRect().left - drag.x;
    if (Math.abs(dx) > 3) drag.moved = true;
    if (!drag.moved) return;
    const w = cv.clientWidth, span = drag.t1 - drag.t0;
    let dt = (-dx / (w - LABEL_W - 8)) * span;
    dt = Math.max(S.full[0] - drag.t0, Math.min(S.full[1] - drag.t1, dt));
    S.t0 = drag.t0 + dt; S.t1 = drag.t1 + dt;
    drawWaves(); refetch(); updateRange();
  });
  window.addEventListener("mouseup", (e) => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved) return;
    const w = cv.clientWidth;
    let y = 0, idx = -1;
    S.rows.forEach((r, i) => { if (d.y >= y && d.y < y + rowHeight(r)) idx = i; y += rowHeight(r); });
    if (d.x < LABEL_W) {
      if (idx >= 0 && d.x > LABEL_W - 26) return removeRow(idx);
      S.sel = idx; drawWaves(); drawBoard(); return;
    }
    if (idx >= 0) S.sel = idx;
    const t = xt(d.x, w);
    if (e.shiftKey) S.cursorB = t; else { S.cursorA = t; if (S.vcolor) loadValues(); }
    drawWaves(); drawBoard();
  });
  window.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT") return;
    if ((e.key === "Delete" || e.key === "Backspace") && S.sel >= 0) removeRow(S.sel);
    if (e.key === "f" || e.key === "F") fitTime();
  });
}

function fitTime() { S.t0 = S.full[0]; S.t1 = S.full[1]; updateRange(); drawWaves(); refetch(); }
function updateRange() { $("range").textContent = `${fmtT(S.t0)} to ${fmtT(S.t1)}`; }

// ---------------------------------------------------------------------------------- board
const LAYER_COLORS = { "F.Cu": "#c8553d", "B.Cu": "#3d7cc8" };
function layerColor(l, i) { return LAYER_COLORS[l] || ["#8fbc5a", "#c8a43d", "#9b6bc8", "#3dc8b4"][i % 4]; }

function simNet(boardNet) { return S.board.board_to_sim[boardNet]; }

function netStyle(boardNet) {
  // colour of a board net: its waveform colour, or voltage colour, or dim
  const sn = simNet(boardNet);
  const row = sn !== undefined ? S.rows.find((r) => r.net === sn) : null;
  if (row) return { color: row.color, alpha: 1, lit: true };
  if (S.vcolor && S.values && sn !== undefined && typeof S.values.v[sn] === "number") {
    return { color: voltColor(S.values.v[sn]), alpha: 0.95, lit: true };
  }
  return { color: null, alpha: S.rows.length ? 0.22 : 0.6, lit: false };
}

function voltColor(v) {
  const [lo, hi] = S.vrange;
  const f = Math.max(0, Math.min(1, (v - lo) / (hi - lo || 1)));
  // blue (low) - grey (mid) - red (high)
  const a = [70, 120, 220], m = [150, 150, 150], b = [235, 80, 60];
  const mix = (p, q, s) => p.map((x, i) => Math.round(x + (q[i] - x) * s));
  const c = f < 0.5 ? mix(a, m, f * 2) : mix(m, b, (f - 0.5) * 2);
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}

async function loadValues() {
  if (S.cursorA === null) S.cursorA = (S.t0 + S.t1) / 2;
  S.values = await api(`/api/values?t=${S.cursorA}`);
  const nums = Object.values(S.values.v).filter((x) => typeof x === "number");
  S.vrange = S.vrangeFixed || [Math.min(0, ...nums), Math.max(...nums)];
  drawBoard();
}

function fitBoard() {
  const cv = $("boardcanvas"), [x0, y0, x1, y1] = S.board.bbox;
  const w = cv.clientWidth, h = cv.clientHeight, pad = 20;
  const s = Math.min((w - 2 * pad) / (x1 - x0 || 1), (h - 2 * pad) / (y1 - y0 || 1));
  S.view = { s, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
  drawBoard();
}

function toScreen(x, y, w, h) {
  const v = S.view, sx = S.flip ? -1 : 1;
  return [w / 2 + sx * (x - v.cx) * v.s, h / 2 + (y - v.cy) * v.s];
}
function toBoard(px, py, w, h) {
  const v = S.view, sx = S.flip ? -1 : 1;
  return [v.cx + (px - w / 2) / (v.s * sx), v.cy + (py - h / 2) / v.s];
}

function layerOrder() {
  const cu = S.board.copper.slice();
  return S.flip ? cu : cu.slice().reverse();  // draw the far side first
}

function padOnLayer(p, layer) {
  return p.layers.some((l) => l === layer || l === "*.Cu" || (l === "F&B.Cu" && (layer === "F.Cu" || layer === "B.Cu")));
}

function drawBoard() {
  if (!S.board || !S.view) return;
  const cv = $("boardcanvas");
  const [ctx, w, h] = layoutCanvas(cv);
  ctx.fillStyle = "#101214"; ctx.fillRect(0, 0, w, h);
  const P = (x, y) => toScreen(x, y, w, h);
  const s = S.view.s;
  // outline
  ctx.strokeStyle = "#d9dde3"; ctx.lineWidth = 1;
  for (const o of S.board.outline) {
    ctx.beginPath(); const [a, b] = P(o.p[0], o.p[1]), [c, d] = P(o.p[2], o.p[3]);
    if (o.mid) { const [mx, my] = P(o.mid[0], o.mid[1]); arcThrough(ctx, a, b, mx, my, c, d); } else { ctx.moveTo(a, b); ctx.lineTo(c, d); }
    ctx.stroke();
  }
  const lit = [];
  layerOrder().forEach((layer, li) => {
    if (S.layersOn[layer] === false) return;
    const base = layerColor(layer, li);
    for (const z of S.board.zones) {
      if (z.layer !== layer) continue;
      const st = netStyle(z.net);
      ctx.globalAlpha = st.lit ? 0.45 : st.alpha * 0.35;
      ctx.fillStyle = st.color || base;
      ctx.beginPath();
      for (const poly of z.polys) poly.forEach(([x, y], i) => { const [a, b] = P(x, y); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
      ctx.fill("evenodd");
    }
    ctx.lineCap = "round";
    for (const t of S.board.tracks) {
      if (t.layer !== layer) continue;
      const st = netStyle(t.net);
      const draw = () => {
        ctx.globalAlpha = st.alpha; ctx.strokeStyle = st.color || base;
        ctx.lineWidth = Math.max(1, t.w * s);
        ctx.beginPath(); const [a, b] = P(t.p[0], t.p[1]), [c, d] = P(t.p[2], t.p[3]);
        if (t.mid) { const [mx, my] = P(t.mid[0], t.mid[1]); arcThrough(ctx, a, b, mx, my, c, d); } else { ctx.moveTo(a, b); ctx.lineTo(c, d); }
        ctx.stroke();
      };
      st.lit ? lit.push(draw) : draw();
    }
  });
  lit.forEach((f) => f());
  // pads and vias on top
  for (const f of S.board.footprints) {
    for (const p of f.pads) {
      const on = S.board.copper.some((l) => S.layersOn[l] !== false && padOnLayer(p, l));
      if (!on) continue;
      const st = netStyle(p.net);
      ctx.globalAlpha = st.lit ? 1 : st.alpha;
      ctx.fillStyle = st.color || "#b8a15a";
      drawPad(ctx, p, P, s);
    }
  }
  for (const v of S.board.vias) {
    const st = netStyle(v.net);
    ctx.globalAlpha = st.lit ? 1 : st.alpha; ctx.fillStyle = st.color || "#9aa3ad";
    const [a, b] = P(v.x, v.y);
    ctx.beginPath(); ctx.arc(a, b, Math.max(1.5, (v.size / 2) * s), 0, 2 * Math.PI); ctx.fill();
    ctx.globalAlpha = 1; ctx.fillStyle = "#101214";
    ctx.beginPath(); ctx.arc(a, b, Math.max(0.6, (v.drill / 2) * s), 0, 2 * Math.PI); ctx.fill();
  }
  ctx.globalAlpha = 1;
  // reference designators when zoomed in
  if (S.showRefs && s > 6) {
    ctx.fillStyle = "#d9dde3"; ctx.font = "11px system-ui"; ctx.textAlign = "center";
    for (const f of S.board.footprints) { const [a, b] = P(f.x, f.y); ctx.fillText(f.ref, a, b); }
  }
  if (S.vcolor && S.values) {
    ctx.fillStyle = "#8a919b"; ctx.textAlign = "left"; ctx.font = "11px system-ui";
    ctx.fillText(`voltage at A = ${fmtT(S.values.t)}: blue ${S.vrange[0].toFixed(2)} V … red ${S.vrange[1].toFixed(2)} V`, 8, h - 8);
  }
}

function arcThrough(ctx, x1, y1, x2, y2, x3, y3) {
  const d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2));
  if (Math.abs(d) < 1e-9) { ctx.moveTo(x1, y1); ctx.lineTo(x3, y3); return; }
  const ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d;
  const uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d;
  const r = Math.hypot(x1 - ux, y1 - uy);
  const a1 = Math.atan2(y1 - uy, x1 - ux), a2 = Math.atan2(y2 - uy, x2 - ux), a3 = Math.atan2(y3 - uy, x3 - ux);
  const norm = (a) => (a % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI);
  const ccw = norm(a2 - a1) > norm(a3 - a1);  // mid not between going clockwise
  ctx.moveTo(x1, y1); ctx.arc(ux, uy, r, a1, a3, ccw);
}

function drawPad(ctx, p, P, s) {
  const [cx, cy] = P(p.x, p.y);
  ctx.save(); ctx.translate(cx, cy);
  ctx.rotate(((S.flip ? 1 : -1) * p.a * Math.PI) / 180);
  const w = Math.max(1.5, p.w * s), h = Math.max(1.5, p.h * s);
  ctx.beginPath();
  if (p.shape === "custom" && p.poly.length) {
    p.poly.forEach(([x, y], i) => { const a = (S.flip ? -x : x) * s, b = y * s; i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
    ctx.closePath();
    ctx.rect(-w / 2, -h / 2, w, h);
  } else if (p.shape === "circle") {
    ctx.arc(0, 0, w / 2, 0, 2 * Math.PI);
  } else if (p.shape === "oval" || p.shape === "roundrect") {
    const r = p.shape === "oval" ? Math.min(w, h) / 2 : Math.min(w, h) * (p.rr || 0.25);
    roundRect(ctx, -w / 2, -h / 2, w, h, r);
  } else {
    ctx.rect(-w / 2, -h / 2, w, h);
  }
  ctx.fill("nonzero");
  if (p.drill > 0) {
    ctx.globalAlpha = 1; ctx.fillStyle = "#101214";
    ctx.beginPath(); ctx.arc(0, 0, Math.max(0.6, (p.drill / 2) * s), 0, 2 * Math.PI); ctx.fill();
  }
  ctx.restore();
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.moveTo(x + r, y); ctx.arcTo(x + w, y, x + w, y + h, r); ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r); ctx.arcTo(x, y, x + w, y, r); ctx.closePath();
}

function hitTest(px, py) {
  // the board item under the mouse: pad, via, then track (nearest within a few pixels)
  const cv = $("boardcanvas"), w = cv.clientWidth, h = cv.clientHeight;
  const [bx, by] = toBoard(px, py, w, h), tol = 4 / S.view.s;
  for (const f of S.board.footprints) {
    for (const p of f.pads) {
      const r = Math.max(p.w, p.h) / 2;
      if (Math.hypot(bx - p.x, by - p.y) <= r) return { kind: "pad", net: p.net, label: `${f.ref} pin ${p.n}`, part: f.value };
    }
  }
  for (const v of S.board.vias) if (Math.hypot(bx - v.x, by - v.y) <= v.size / 2 + tol) return { kind: "via", net: v.net, label: "via" };
  let best = null, bd = Infinity;
  for (const t of S.board.tracks) {
    if (S.layersOn[t.layer] === false) continue;
    const d = segDist(bx, by, t.p[0], t.p[1], t.p[2], t.p[3]) - t.w / 2;
    if (d < bd) { bd = d; best = t; }
  }
  if (best && bd <= tol) return { kind: "track", net: best.net, label: `track on ${best.layer}` };
  return null;
}

function segDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1, L = dx * dx + dy * dy;
  const u = L ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / L)) : 0;
  return Math.hypot(px - (x1 + u * dx), py - (y1 + u * dy));
}

function setupBoardEvents() {
  const cv = $("boardcanvas"), tip = $("tip");
  let drag = null;
  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    const w = cv.clientWidth, h = cv.clientHeight;
    const [bx, by] = toBoard(e.offsetX, e.offsetY, w, h);
    const k = e.deltaY > 0 ? 0.8 : 1.25;
    S.view.s *= k;
    const [nx, ny] = toBoard(e.offsetX, e.offsetY, w, h);
    S.view.cx += bx - nx; S.view.cy += by - ny;
    drawBoard();
  }, { passive: false });
  cv.addEventListener("mousedown", (e) => { drag = { x: e.offsetX, y: e.offsetY, cx: S.view.cx, cy: S.view.cy, moved: false }; });
  cv.addEventListener("mousemove", (e) => {
    if (drag) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.moved) {
        S.view.cx = drag.cx - dx / (S.view.s * (S.flip ? -1 : 1)); S.view.cy = drag.cy - dy / S.view.s;
        drawBoard(); tip.hidden = true; return;
      }
    }
    const hit = hitTest(e.offsetX, e.offsetY);
    if (!hit) { tip.hidden = true; return; }
    const sn = simNet(hit.net);
    let txt = `${hit.label}${hit.part ? " (" + hit.part + ")" : ""}<br>net <b>${hit.net || "(none)"}</b>`;
    if (sn === undefined && hit.net) txt += "<br><i>not in this simulation</i>";
    else if (S.values && sn !== undefined) txt += `<br>${fmtV(S.values.v[sn], "V")} at A`;
    tip.innerHTML = txt; tip.hidden = false;
    tip.style.left = e.offsetX + 14 + "px"; tip.style.top = e.offsetY + 10 + "px";
  });
  cv.addEventListener("mouseleave", () => { tip.hidden = true; });
  window.addEventListener("mouseup", (e) => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.moved || e.target !== cv) return;
    const hit = hitTest(d.x, d.y);
    if (hit && simNet(hit.net) !== undefined) addRow(simNet(hit.net));
  });
}

async function initBoard() {
  S.board = await api("/api/board");
  $("board").hidden = false;
  const box = $("layers");
  const nm = document.createElement("span");
  nm.className = "pcbname"; nm.textContent = S.info.pcb_name; nm.title = "PCB file shown";
  $("boardbar").insertBefore(nm, $("boardbar").firstChild);
  S.board.copper.forEach((l, i) => {
    S.layersOn[l] = true;
    const lab = document.createElement("label");
    lab.className = "tog";
    const cb = document.createElement("input");
    cb.type = "checkbox"; cb.checked = true;
    cb.onchange = () => { S.layersOn[l] = cb.checked; drawBoard(); };
    const sw = document.createElement("span");
    sw.textContent = " ■ "; sw.style.color = layerColor(l, i);
    lab.append(cb, sw, document.createTextNode(l));
    box.append(lab);
  });
  $("flip").onchange = (e) => { S.flip = e.target.checked; drawBoard(); };
  $("refs").onchange = (e) => { S.showRefs = e.target.checked; drawBoard(); };
  $("bfit").onclick = fitBoard;
  setupBoardEvents();
  requestAnimationFrame(fitBoard);
}

// ---------------------------------------------------------------------------------- start
let playing = null;
function togglePlay() {
  if (playing) { cancelAnimationFrame(playing); playing = null; $("play").classList.remove("on"); return; }
  $("play").classList.add("on");
  if (!S.vcolor) { $("vcolor").checked = true; S.vcolor = true; }
  const span = S.t1 - S.t0, t0 = performance.now(), dur = 8000;
  let busy = false;
  const tick = async (now) => {
    const f = ((now - t0) % dur) / dur;
    S.cursorA = S.t0 + f * span;
    drawWaves();
    if (!busy && S.board) { busy = true; await loadValues(); busy = false; }
    if (playing) playing = requestAnimationFrame(tick);
  };
  playing = requestAnimationFrame(tick);
}

async function main() {
  S.info = await api("/api/info");
  S.full = [S.info.t0, S.info.t1];
  S.t0 = S.full[0]; S.t1 = S.full[1];
  document.title = `Quirket: ${S.info.title}`;
  $("title").textContent = S.info.title || "Quirket";
  updateRange();
  renderNetList();
  $("search").oninput = renderNetList;
  $("fit").onclick = fitTime;
  $("vcolor").onchange = (e) => { S.vcolor = e.target.checked; if (S.vcolor) loadValues(); else drawBoard(); };
  $("play").onclick = togglePlay;
  setupWaveEvents();
  window.addEventListener("resize", () => { drawWaves(); drawBoard(); refetch(); });
  if (S.info.has_pcb) await initBoard();
  window.__quirket = { S, addRow, drawWaves, drawBoard, toScreen, fitTime };
  const params = new URLSearchParams(location.search);
  for (const n of (params.get("nets") || "").split(",").filter(Boolean)) await addRow(n);
  if (params.has("a")) S.cursorA = parseFloat(params.get("a"));
  if (params.has("vcolor")) { $("vcolor").checked = true; S.vcolor = true; await loadValues(); }
  drawWaves();
}

main();

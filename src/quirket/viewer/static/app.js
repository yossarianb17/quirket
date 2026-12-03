// Quirket viewer: waveforms on the left, the board on the right, linked by net.
"use strict";

const PALETTE = ["#5aa9ff", "#ff7a59", "#5fd18b", "#f2c94c", "#c77dff", "#3fd0d4",
  "#ff6fae", "#b5d45a", "#ffa94d", "#8fa3ff", "#e8e8e8", "#d4a373", "#4fc3a1", "#ff9e9e",
  "#a0d2ff", "#e0c3fc"];
const ROW_H = 64, DIG_H = 30, LABEL_W = 170, AXIS_H = 26;

const S = {
  info: null, t0: 0, t1: 1, full: [0, 1], rows: [], sel: -1, cursorA: null, cursorB: null,
  colorIdx: 0, board: null, values: null, vcolor: false, vsel: false, onlySel: false, layersOn: {}, flip: false,
  view: null, sim2board: {}, hover: null, showRefs: true, open: new Set(), zsel: null,
  showLabels: true, labelOff: {}, labelRects: [],
  tmode: null, tmap: null, focus: null, routes: null, rmode: null, plane: null,
};
// per-viewer conveniences (pane sizes, open groups); the page works without them
const store = {
  get(k, d) { try { const v = localStorage.getItem("quirket." + k); return v === null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem("quirket." + k, JSON.stringify(v)); } catch { /* private window */ } },
};

const $ = (id) => document.getElementById(id);
// Net, part and file names come from design files; escape them before they go into HTML.
const esc = (x) => String(x).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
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
  if (P.rf) {  // envelope power traces (dBm) on their own time base, and S per RF state
    const R = P.rf, rt = await unpackF64(R.t), ry = await unpackF64(R.y);
    const rcol = {};
    R.nets.forEach((n, k) => { rcol[n] = ry.subarray(k * R.n, (k + 1) * R.n); });
    STATIC_DATA.rf = { t: rt, col: rcol, re: await unpackF64(R.re), im: await unpackF64(R.im) };
  }
  STATIC_DATA.series = {};  // bb: rows, each on its own time base
  if (P.series) for (let k = 0; k < P.series.nets.length; k++)
    STATIC_DATA.series[P.series.nets[k]] = { t: await unpackF64(P.series.t[k]), y: await unpackF64(P.series.y[k]) };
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
    const rf = {};
    if (P.rf) {  // dBm of every RF row, and per RF net the strongest carrier (as data.py)
      const RT = D.rf.t, k = Math.min(Math.max(bisect(RT, t, false), 1), RT.length - 1);
      const ta = RT[k - 1], tb = RT[k], f = tb === ta ? 0 : Math.max(0, Math.min(1, (t - ta) / (tb - ta)));
      P.rf.nets.forEach((name, j) => {
        const c = D.rf.col[name], x = c[k - 1] + f * (c[k] - c[k - 1]), b = P.rf.base[j];
        v[name] = x; rf[b] = Math.max(rf[b] === undefined ? -Infinity : rf[b], x);
      });
    }
    for (const [name, s] of Object.entries(D.series)) {
      const k = Math.min(Math.max(bisect(s.t, t, false), 1), s.t.length - 1);
      const ta = s.t[k - 1], tb = s.t[k], f = tb === ta ? 0 : Math.max(0, Math.min(1, (t - ta) / (tb - ta)));
      v[name] = s.y[k - 1] + f * (s.y[k] - s.y[k - 1]);
    }
    return { t, v, rf };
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
    if (net.startsWith("rf:")) {
      const y = D.rf && D.rf.col[net];
      if (!y) return { error: `RF net '${net}' was not recorded` };
      return windowed(D.rf.t, y, t0, t1, px, net);
    }
    if (D.series[net]) return windowed(D.series[net].t, D.series[net].y, t0, t1, px, net);
    const key = net.startsWith("i:") ? "#i:" + net.slice(2) : net;
    const y = key === "GND" ? D.zero : D.col[key];
    if (!y) return { error: `net '${net}' was not recorded` };
    return windowed(D.t, y, t0, t1, px, net);
  }
  if (u.pathname === "/api/snap") return staticSnap(D, parseFloat(q.t));
  return { error: "not found" };
}
function staticSnap(D, t) {
  const R = D.P.rf;
  if (!R) return { error: "no RF in this run" };
  const k = Math.min(Math.max(bisect(D.rf.t, t, true) - 1, 0), D.rf.t.length - 1);
  const st = R.state[k], [, nf, n] = R.shape, db = [], deg = [];
  for (let i = 0; i < n; i++) {
    db.push([]); deg.push([]);
    for (let j = 0; j < n; j++) {
      const a = [], b = [];
      for (let f = 0; f < nf; f++) {
        const x = ((st * nf + f) * n + i) * n + j, re = D.rf.re[x], im = D.rf.im[x];
        a.push(20 * Math.log10(Math.max(Math.hypot(re, im), 1e-15)));
        b.push(Math.atan2(im, re) * 180 / Math.PI);
      }
      db[i].push(a); deg[i].push(b);
    }
  }
  return { t, state: st, f: R.f, ports: R.ports, fc: R.fc, carriers: R.carriers || [R.fc], db, deg };
}
function windowed(T, y, t0, t1, px, net) {
  {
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
  if (unit === "dBm" || unit === "dB") return v.toFixed(2) + " " + unit;
  if (unit !== "V" && unit !== "A") return (Math.abs(v) >= 1e4 || (v !== 0 && Math.abs(v) < 1e-3) ? v.toExponential(2) : +v.toPrecision(4)) + (unit ? " " + unit : "");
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

// Nets are grouped generically: category (on the board, off the board, currents), then the
// name stem (the first "_"-separated word without trailing digits: RX1_P -> RX, TXD3 -> TXD).
function netCategory(n) {
  if (n.kind === "current") return "Supply currents";
  if (n.kind === "rf") return "RF power";
  if (n.kind === "series") return n.unit === "Hz" ? "Frequency" : "Baseband";
  return n.board ? "On the board" : "Off the board";
}
function netStem(name) {
  name = name.replace(/^(i|rf):/, "");
  if (/^[+-]?\d|^(GND|VCC|VDD|VSS|VBUS|VIN)/i.test(name)) return "Power and ground";
  const w = name.replace(/^[/~]+/, "").split(/[_.\/]/)[0].replace(/\d+$/, "");
  return w || name;
}
function netGroups(items) {
  const cats = new Map();
  for (const n of items) {
    const c = netCategory(n), g = netStem(n.name);
    if (!cats.has(c)) cats.set(c, new Map());
    const gm = cats.get(c);
    if (!gm.has(g)) gm.set(g, []);
    gm.get(g).push(n);
  }
  for (const gm of cats.values()) {  // fold single-net groups into "Other"
    const other = [];
    for (const [g, ns] of [...gm]) if (ns.length === 1 && gm.size > 1) { other.push(...ns); gm.delete(g); }
    if (other.length) gm.set("Other", other);
  }
  return cats;
}

function netLi(n, added) {
  const li = document.createElement("li");
  li.className = "net" + (added ? " added" : "");
  const k = document.createElement("span");
  k.className = "k";
  k.textContent = n.kind === "digital" ? "D" : n.kind === "current" ? "I" : n.kind === "rf" ? "P" : n.kind === "series" ? "B" : "V";
  const nm = document.createElement("span");
  nm.textContent = n.name;
  li.append(k, nm);
  const row = S.rows.find((r) => r.net === n.name);
  if (row) {
    const sw = document.createElement("span");
    sw.className = "sw"; sw.style.background = row.color; sw.title = "Change colour";
    sw.onclick = (e) => { e.stopPropagation(); pickColor(row); };
    li.insertBefore(sw, nm);
  }
  if (n.board) {
    const b = document.createElement("span");
    b.className = "b";
    b.textContent = "board";
    li.append(b);
  }
  li.title = n.pins && n.pins.length ? n.name + "\n" + n.pins.join(", ") : n.name;
  li.onclick = () => addRow(n.name);
  return li;
}

function headLi(cls, key, label, members, open) {
  const li = document.createElement("li");
  li.className = cls;
  const tw = document.createElement("span");
  tw.className = "tw"; tw.textContent = open ? "▾" : "▸";
  const nm = document.createElement("span");
  nm.textContent = label;
  const cnt = document.createElement("span");
  cnt.className = "n"; cnt.textContent = members.length;
  const add = document.createElement("button");
  add.className = "add"; add.textContent = "+ all"; add.title = `Add all ${members.length} to the waveforms`;
  add.onclick = async (e) => {
    e.stopPropagation();
    for (const n of members.slice(0, 32)) await addRow(n.name);
  };
  li.append(tw, nm, cnt, add);
  li.onclick = () => {
    if (S.open.has(key)) S.open.delete(key); else S.open.add(key);
    store.set("open", [...S.open]); renderNetList();
  };
  return li;
}

function renderNetList() {
  const q = $("search").value.trim().toLowerCase();
  const ul = $("nets");
  ul.textContent = "";
  const added = new Set(S.rows.map((r) => r.net));
  const items = S.info.nets.concat(S.info.currents.map((c) => ({ name: "i:" + c, kind: "current", pins: [] })))
    // the cell nodes inside a routed trace (NET~...) are listed only when searched for; each
    // pin's own node (NET@REF.PIN) stays, beside its net
    .filter((n) => (!q && !n.name.includes("~") && !/^i:(trace|plane):/.test(n.name)) || (q && n.name.toLowerCase().includes(q)));
  let shown = 0;
  for (const [cat, gm] of netGroups(items)) {
    const all = [...gm.values()].flat();
    const ck = "c:" + cat, copen = q || !S.open.has("x" + ck);  // categories start open
    const ch = headLi("cat", "x" + ck, cat, all, copen);
    ch.onclick = () => {
      if (S.open.has("x" + ck)) S.open.delete("x" + ck); else S.open.add("x" + ck);
      store.set("open", [...S.open]); renderNetList();
    };
    ul.append(ch);
    if (!copen) continue;
    const flat = gm.size === 1;
    for (const [g, ns] of gm) {
      const gk = "g:" + cat + "/" + g, gopen = q || flat || S.open.has(gk);
      if (!flat) ul.append(headLi("grp", gk, g, ns, gopen));
      if (!gopen) continue;
      for (const n of ns) {
        if (++shown > 600) break;
        const li = netLi(n, added.has(n.name));
        if (flat) li.style.paddingLeft = "18px";
        ul.append(li);
      }
    }
  }
  const total = S.info.nets.length + S.info.currents.length;
  $("netcount").textContent = `${total} signals` + (q ? `, ${items.length} match` : "");
  if (S.layoutShown && S.layoutShown()) drawLayout();
}

async function addRow(net) {
  if (S.info.rf && S.info.rf.base[net]) {  // an RF net from the board: its row at each carrier
    for (const n of S.info.rf.base[net]) await addRow(n);
    return;
  }
  const existing = S.rows.findIndex((r) => r.net === net);
  if (existing >= 0) { S.sel = existing; drawWaves(); return; }
  const e = netEntry(net);
  const kind = net.startsWith("i:") ? "analog" : e ? e.kind : "analog";
  const row = { net, kind, color: PALETTE[S.colorIdx++ % PALETTE.length], data: null,
    lo: null, hi: null, unit: net.startsWith("i:") ? "A" : kind === "rf" ? "dBm" : kind === "series" ? (e.unit || "") : "V", full: null,
    h: kind === "digital" ? DIG_H : ROW_H };
  S.rows.push(row);
  S.sel = S.rows.length - 1;
  if (kind !== "digital") {  // fixed vertical scale from the whole run
    const full = await api(`/api/wave?net=${encodeURIComponent(net)}&t0=${S.full[0]}&t1=${S.full[1]}&px=2000`);
    if (full.error || !(full.y || full.lo)) {
      console.error(`wave ${net}: ${full.error || "kind " + full.kind}`);
      S.rows.pop(); renderNetList(); return;
    }
    row.full = full;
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
function rowHeight(r) { return r.h || (r.kind === "digital" ? DIG_H : ROW_H); }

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
    ctx.fillStyle = r.color; ctx.fillRect(8, y + rh / 2 - 6, 12, 12);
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
  if (S.zsel) {
    const xa = tx(Math.min(...S.zsel), w), xb = tx(Math.max(...S.zsel), w);
    ctx.fillStyle = "rgba(90,169,255,0.16)"; ctx.fillRect(xa, 0, xb - xa, h);
    ctx.strokeStyle = "#5aa9ff"; ctx.strokeRect(xa + 0.5, 0.5, xb - xa - 1, h - 1);
  }
  ctx.fillStyle = "#1b1e22"; ctx.fillRect(LABEL_W, h - AXIS_H + 2, w - LABEL_W, AXIS_H - 2);  // time ruler
  ctx.fillStyle = "#8a919b"; ctx.textAlign = "center"; ctx.font = "11px system-ui";
  for (let t = Math.ceil(S.t0 / step) * step; t <= S.t1; t += step) ctx.fillText(fmtT(t), tx(t, w), h - 9);
  for (const [c, col] of [[S.cursorA, "#f2c94c"], [S.cursorB, "#9b8cff"]]) {
    if (c === null || c < S.t0 || c > S.t1) continue;
    const x = tx(c, w);
    ctx.strokeStyle = col; ctx.setLineDash([4, 3]); ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, h - AXIS_H); ctx.stroke(); ctx.setLineDash([]);
  }
  updateReadout();
  drawOverview();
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
    parts.push(`<span style="color:${esc(r.color)}">${esc(r.net)}</span> @A <b>${esc(fmtV(a, r.unit))}</b>`);
    if (S.cursorB !== null && r.kind !== "digital") {
      const b = valueAt(r, S.cursorB);
      parts.push(`@B <b>${esc(fmtV(b, r.unit))}</b> Δ <b>${esc(fmtV(b - a, r.unit))}</b>`);
    }
  }
  // inside the app (Results): mark the board state at cursor A for a frequency-domain test
  if (S.cursorA !== null && window.parent !== window)
    parts.push(`<button class="btn" id="rfhere" title="Add a frequency-domain test (S-parameters, Verify S-parameters, BER) on the board state at cursor A, under this run's test bench">Frequency-domain test at A</button>`);
  el.innerHTML = parts.length ? parts.join(" &nbsp; ") : "Click on the waveforms to place cursor A (shift-click for B).";
  const rf = document.getElementById("rfhere");
  if (rf) rf.onclick = () => window.parent.postMessage({type: "quirket-rf-test-at", t: S.cursorA,
    run: new URLSearchParams(location.search).get("run")}, location.origin);
}

function setTime(t0, t1) {
  const minSpan = (S.full[1] - S.full[0]) * 1e-7;
  if (t1 - t0 < minSpan) { const m = (t0 + t1) / 2; t0 = m - minSpan / 2; t1 = m + minSpan / 2; }
  const span = Math.min(t1 - t0, S.full[1] - S.full[0]);
  if (t0 < S.full[0]) { t0 = S.full[0]; t1 = t0 + span; }
  if (t1 > S.full[1]) { t1 = S.full[1]; t0 = t1 - span; }
  S.t0 = t0; S.t1 = t1;
  drawWaves(); refetch(); updateRange();
}

function rowAt(y) {
  let top = 0;
  for (let i = 0; i < S.rows.length; i++) {
    const rh = rowHeight(S.rows[i]);
    if (y >= top && y < top + rh) return { i, top, rh };
    top += rh;
  }
  return null;
}
function rowEdgeAt(y) {  // index of the row whose bottom edge is within 4 px of y
  let top = 0;
  for (let i = 0; i < S.rows.length; i++) {
    top += rowHeight(S.rows[i]);
    if (Math.abs(y - top) <= 4) return i;
  }
  return -1;
}

function waveHitMode(x, y, e) {
  const cv = $("wavecanvas"), w = cv.clientWidth, h = cv.clientHeight;
  if (rowEdgeAt(y) >= 0) return "rowh";
  if (x < LABEL_W) return "label";
  if (y > h - AXIS_H || e.ctrlKey || e.metaKey) return "zoomsel";
  for (const [k, c] of [["cursorA", S.cursorA], ["cursorB", S.cursorB]]) {
    if (c !== null && c >= S.t0 && c <= S.t1 && Math.abs(x - tx(c, w)) <= 4) return k;
  }
  return "pan";
}
const MODE_CURSOR = { rowh: "ns-resize", zoomsel: "zoom-in", cursorA: "ew-resize", cursorB: "ew-resize",
  pan: "grab", label: "pointer" };

function setupWaveEvents() {
  const cv = $("wavecanvas");
  let drag = null;
  const pos = (e) => { const r = cv.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  cv.addEventListener("wheel", (e) => {
    e.preventDefault();
    const w = cv.clientWidth, t = xt(Math.max(LABEL_W, pos(e)[0]), w);
    if (e.shiftKey || Math.abs(e.deltaX) > Math.abs(e.deltaY)) {  // horizontal scroll pans
      const d = (e.deltaX || e.deltaY) / (w - LABEL_W) * (S.t1 - S.t0);
      return setTime(S.t0 + d, S.t1 + d);
    }
    const k = e.deltaY > 0 ? 1.25 : 0.8;
    setTime(t - (t - S.t0) * k, t + (S.t1 - t) * k);
  }, { passive: false });
  cv.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    const [x, y] = pos(e);
    drag = { x, y, t0: S.t0, t1: S.t1, moved: false, mode: waveHitMode(x, y, e), shift: e.shiftKey };
    if (drag.mode === "rowh") { drag.row = rowEdgeAt(y); drag.h0 = rowHeight(S.rows[drag.row]); }
    cv.setPointerCapture(e.pointerId);
    if (drag.mode === "pan") cv.style.cursor = "grabbing";
    e.preventDefault();
  });
  cv.addEventListener("pointermove", (e) => {
    const [x, y] = pos(e), w = cv.clientWidth;
    if (!drag) { cv.style.cursor = MODE_CURSOR[waveHitMode(x, y, e)]; return; }
    const dx = x - drag.x, dy = y - drag.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
    if (!drag.moved) return;
    const span = drag.t1 - drag.t0, pxw = w - LABEL_W - 8;
    if (drag.mode === "pan") {
      const dt = (-dx / pxw) * span;
      setTime(drag.t0 + dt, drag.t1 + dt);
    } else if (drag.mode === "zoomsel") {
      S.zsel = [xt(Math.max(LABEL_W, drag.x), w), xt(Math.max(LABEL_W, x), w)];
      drawWaves();
    } else if (drag.mode === "cursorA" || drag.mode === "cursorB") {
      const t = Math.max(S.t0, Math.min(S.t1, xt(x, w)));
      S[drag.mode] = t;
      drawWaves();
      if (drag.mode === "cursorA") boardFollow();
      if (drag.mode === "cursorA") drawSnap();
    } else if (drag.mode === "rowh") {
      const r = S.rows[drag.row];
      r.h = Math.max(r.kind === "digital" ? 18 : 28, Math.min(600, drag.h0 + dy));
      drawWaves();
    }
  });
  const end = (e) => {
    if (!drag) return;
    const d = drag; drag = null;
    cv.style.cursor = "";
    if (d.mode === "zoomsel") {
      const z = S.zsel; S.zsel = null;
      if (z && Math.abs(tx(z[1], cv.clientWidth) - tx(z[0], cv.clientWidth)) > 4) return setTime(Math.min(...z), Math.max(...z));
      return drawWaves();
    }
    if (d.moved || e.type === "pointercancel") return;
    clickWaves(d.x, d.y, d.shift);
  };
  cv.addEventListener("pointerup", end);
  cv.addEventListener("pointercancel", end);
  cv.addEventListener("dblclick", (e) => { if (pos(e)[0] > LABEL_W) fitTime(); });
  window.addEventListener("keydown", (e) => {
    if (["INPUT", "SELECT", "TEXTAREA"].includes(e.target.tagName)) return;
    if ((e.key === "Delete" || e.key === "Backspace") && S.sel >= 0) removeRow(S.sel);
    if (e.key === "f" || e.key === "F") fitTime();
    const span = S.t1 - S.t0;
    if (e.key === "ArrowLeft") setTime(S.t0 - span * 0.2, S.t1 - span * 0.2);
    if (e.key === "ArrowRight") setTime(S.t0 + span * 0.2, S.t1 + span * 0.2);
    if (e.key === "+" || e.key === "=") setTime(S.t0 + span * 0.2, S.t1 - span * 0.2);
    if (e.key === "-") setTime(S.t0 - span * 0.25, S.t1 + span * 0.25);
  });
}

function clickWaves(x, y, shift) {
  const w = $("wavecanvas").clientWidth, hit = rowAt(y), idx = hit ? hit.i : -1;
  if (x < LABEL_W) {
    if (idx < 0) return;
    if (x > LABEL_W - 26) return removeRow(idx);
    if (x >= 4 && x <= 24 && Math.abs(y - (hit.top + hit.rh / 2)) <= 9) { S.sel = idx; drawWaves(); return pickColor(S.rows[idx]); }
    S.sel = idx; drawWaves(); drawBoard(); return;
  }
  if (idx >= 0) S.sel = idx;
  const t = xt(x, w);
  if (shift) S.cursorB = t; else { S.cursorA = t; boardFollow(); drawSnap(); }
  drawWaves(); drawBoard();
}

// ------------------------------------------------------------------------- colour picker
function pickColor(row) {
  const cp = $("colorpick");
  cp.value = row.color;
  cp.oninput = () => { row.color = cp.value; drawWaves(); drawBoard(); renderNetList(); if (AN.on) drawAnalysis(); };
  cp.onchange = cp.oninput;
  cp.click();
}

// ------------------------------------------------------------------------- overview strip
// The whole run, with the visible window as a box: drag the box to move it, its edges to
// resize it, or anywhere else to choose a new window. Double-click fits.
function drawOverview() {
  const cv = $("ovcanvas");
  if (!cv || cv.offsetParent === null) return;
  const [ctx, w, h] = layoutCanvas(cv);
  const X = (t) => ((t - S.full[0]) / (S.full[1] - S.full[0] || 1)) * (w - 2) + 1;
  ctx.fillStyle = "#121417"; ctx.fillRect(0, 0, w, h);
  const r = S.rows[S.sel] && S.rows[S.sel].full ? S.rows[S.sel] : S.rows.find((q) => q.full);
  if (r) {  // the selected row's whole run, faint
    const f = r.full, ys = f.kind === "minmax" ? f.hi : f.y, lo = f.kind === "minmax" ? f.lo : f.y;
    const Y = (v) => h - 3 - ((v - r.lo) / (r.hi - r.lo || 1)) * (h - 6);
    ctx.strokeStyle = r.color; ctx.globalAlpha = 0.55; ctx.lineWidth = 1; ctx.beginPath();
    for (let i = 0; i < f.t.length; i++) { const x = X(f.t[i]); ctx.moveTo(x, Y(ys[i])); ctx.lineTo(x, Y(lo[i]) + 0.5); }
    ctx.stroke(); ctx.globalAlpha = 1;
  }
  const xa = X(S.t0), xb = X(S.t1);
  ctx.fillStyle = "rgba(0,0,0,0.45)"; ctx.fillRect(0, 0, xa, h); ctx.fillRect(xb, 0, w - xb, h);
  ctx.strokeStyle = "#5aa9ff"; ctx.lineWidth = 1.5; ctx.strokeRect(xa, 1, Math.max(2, xb - xa), h - 2);
  ctx.fillStyle = "#5aa9ff"; ctx.fillRect(xa - 1, h / 2 - 6, 3, 12); ctx.fillRect(xb - 2, h / 2 - 6, 3, 12);
  for (const [c, col] of [[S.cursorA, "#f2c94c"], [S.cursorB, "#9b8cff"]]) {
    if (c === null) continue;
    ctx.fillStyle = col; ctx.fillRect(X(c) - 0.5, 0, 1, h);
  }
}

function setupOverviewEvents() {
  const cv = $("ovcanvas");
  let drag = null;
  const T = (x) => S.full[0] + ((x - 1) / (cv.clientWidth - 2)) * (S.full[1] - S.full[0]);
  const X = (t) => ((t - S.full[0]) / (S.full[1] - S.full[0] || 1)) * (cv.clientWidth - 2) + 1;
  const mode = (x) => {
    const xa = X(S.t0), xb = X(S.t1);
    if (Math.abs(x - xa) <= 5) return "left";
    if (Math.abs(x - xb) <= 5) return "right";
    if (x > xa && x < xb && xb - xa < cv.clientWidth * 0.95) return "move";
    return "new";
  };
  const px = (e) => e.clientX - cv.getBoundingClientRect().left;
  cv.addEventListener("pointermove", (e) => {
    const x = px(e);
    if (!drag) { cv.style.cursor = { left: "ew-resize", right: "ew-resize", move: "grab", new: "crosshair" }[mode(x)]; return; }
    const t = T(x), dt = t - drag.t;
    if (Math.abs(x - drag.x) > 2) drag.moved = true;
    if (drag.mode === "move") setTime(drag.t0 + dt, drag.t1 + dt);
    else if (drag.mode === "left") setTime(Math.min(t, drag.t1 - (S.full[1] - S.full[0]) * 1e-6), drag.t1);
    else if (drag.mode === "right") setTime(drag.t0, Math.max(t, drag.t0 + (S.full[1] - S.full[0]) * 1e-6));
    else if (drag.moved) setTime(Math.min(drag.t, t), Math.max(drag.t, t));
  });
  cv.addEventListener("pointerdown", (e) => {
    const x = px(e);
    drag = { x, t: T(x), t0: S.t0, t1: S.t1, mode: mode(x), moved: false };
    cv.setPointerCapture(e.pointerId); e.preventDefault();
  });
  const end = () => {
    if (!drag) return;
    const d = drag; drag = null;
    if (d.mode === "new" && !d.moved) {  // click: centre the window there
      const half = (S.t1 - S.t0) / 2; setTime(d.t - half, d.t + half);
    }
  };
  cv.addEventListener("pointerup", end);
  cv.addEventListener("pointercancel", end);
  cv.addEventListener("dblclick", fitTime);
}

// ------------------------------------------------------------------------- pane splitters
function setupSplitters() {
  const side = $("side"), board = $("board"), rfp = $("rfsnap");
  const sw = store.get("sideW", null), bw = store.get("boardW", null), rw = store.get("rfW", null);
  if (sw) side.style.width = sw + "px";
  if (bw && !board.hidden) board.style.flex = `0 0 ${bw}px`;
  if (rw && !rfp.hidden) rfp.style.flex = `0 0 ${rw}px`;
  $("split-board").classList.toggle("off", board.hidden);
  $("split-rf").classList.toggle("off", rfp.hidden);
  const pane = { "split-side": side, "split-board": board, "split-rf": rfp };
  const key = { "split-side": "sideW", "split-board": "boardW", "split-rf": "rfW" };
  for (const [id, apply] of [
    ["split-side", (x0, w0, dx) => { const v = Math.max(140, Math.min(innerWidth * 0.5, w0 + dx)); side.style.width = v + "px"; return v; }],
    ["split-board", (x0, w0, dx) => { const v = Math.max(220, Math.min(innerWidth * 0.75, w0 - dx)); board.style.flex = `0 0 ${v}px`; return v; }],
    ["split-rf", (x0, w0, dx) => { const v = Math.max(260, Math.min(innerWidth * 0.75, w0 - dx)); rfp.style.flex = `0 0 ${v}px`; return v; }],
  ]) {
    const el = $(id);
    let drag = null;
    el.addEventListener("pointerdown", (e) => {
      drag = { x: e.clientX, w0: pane[id].getBoundingClientRect().width };
      el.setPointerCapture(e.pointerId); el.classList.add("drag"); document.body.classList.add("dragging");
      e.preventDefault();
    });
    el.addEventListener("pointermove", (e) => {
      if (!drag) return;
      drag.v = apply(drag.x, drag.w0, e.clientX - drag.x);
      relayout();
    });
    const end = () => {
      if (!drag) return;
      if (drag.v) store.set(key[id], Math.round(drag.v));
      drag = null; el.classList.remove("drag"); document.body.classList.remove("dragging");
      refetch(); if (S.board) fitBoard();
    };
    el.addEventListener("pointerup", end);
    el.addEventListener("pointercancel", end);
  }
}
let relayoutQueued = false;
function relayout() {
  if (relayoutQueued) return;
  relayoutQueued = true;
  requestAnimationFrame(() => {
    relayoutQueued = false;
    drawWaves(); drawBoard(); if (AN.on) drawAnalysis(); drawSnap();
  });
}

function fitTime() { S.t0 = S.full[0]; S.t1 = S.full[1]; updateRange(); drawWaves(); refetch(); }
function updateRange() { $("range").textContent = `${fmtT(S.t0)} to ${fmtT(S.t1)}`; }

// ---------------------------------------------------------------------------------- board
const LAYER_COLORS = { "F.Cu": "#c8553d", "B.Cu": "#3d7cc8" };
function layerColor(l, i) { return LAYER_COLORS[l] || ["#8fbc5a", "#c8a43d", "#9b6bc8", "#3dc8b4"][i % 4]; }

function simNet(boardNet) { return S.board.board_to_sim[boardNet]; }

// Board colouring. Signal colours: nets in the waveforms in their row colour, the rest dim.
// Voltage modes: colour by the voltage at cursor A on all nets (S.vcolor) or only on the nets
// in the waveforms (S.vcolor && S.vsel). "Only selected nets" hides every other net's copper.
function baseNet(n) { const e = netEntry(n); return e && e.kind === "rf" ? e.base : n; }
function netStyle(boardNet) {
  const sn = simNet(boardNet);
  const row = sn !== undefined ? S.rows.find((r) => baseNet(r.net) === sn) : null;
  if (S.onlySel && !row) return { color: null, alpha: 0, lit: false, hidden: true };
  if (S.tmode) return { color: null, alpha: 0.2, lit: false };  // tracks get their own colours
  if (S.rmode === "plane") return { color: null, alpha: 0.2, lit: false };
  if (S.rmode === "route" && sn !== undefined && S.routes.nets[sn]) return { color: null, alpha: 0.12, lit: false, routed: true };
  if (S.rfmode) {  // RF power at cursor A, strongest carrier; shown control signals in their own colours
    const p = S.values && S.values.rf && sn !== undefined ? S.values.rf[sn] : undefined;
    if (p !== undefined) return { color: rfColor(p), alpha: 0.95, lit: p > S.rfrange[0] };
    if (row) return { color: row.color, alpha: 0.35 + 0.65 * rowLevel(row, S.values ? S.values.v[sn] : undefined), lit: true, line: 2 };
    return { color: null, alpha: 0.15, lit: false };
  }
  const v = S.values && sn !== undefined ? S.values.v[sn] : undefined;
  if (S.vcolor && (row || !S.vsel) && v !== undefined) {
    // digital nets have their own colours: their levels are logic states, not volts
    if (isDigitalNet(sn)) return { color: digitalColor(v), alpha: 0.95, lit: true };
    if (typeof v === "number") return { color: voltColor(v), alpha: 0.95, lit: true };
  }
  if (row && !S.vcolor) return { color: row.color, alpha: 1, lit: true };
  return { color: null, alpha: S.rows.length || S.vcolor ? 0.22 : 0.6, lit: false };
}
/* how high a signal is at cursor A, 0 to 1, in its own range over the run */
function rowLevel(row, v) {
  const e = netEntry(row.net);
  if (e && e.kind === "digital") return { 0: 0, 1: 1 }[digitalLevel(v)] ?? 0.5;
  if (typeof v !== "number" || !e || e.vmin === undefined) return 1;
  return e.vmax - e.vmin < 1e-6 ? 1 : Math.max(0, Math.min(1, (v - e.vmin) / (e.vmax - e.vmin)));
}
const DIGITAL_COLORS = { "0": "#1d6b5a", "1": "#8ef0a0", Z: "#a58bff", X: "#ff5c8a" };
const DIGITAL_NAMES = { "0": "low", "1": "high", Z: "Z (floating)", X: "X (unknown)" };
function isDigitalNet(sn) { const e = netEntry(sn); return !!e && e.kind === "digital"; }
function digitalLevel(v) {
  return v === 1 || v === "1" || v === "H" ? "1" : v === 0 || v === "0" || v === "L" ? "0" : v === "Z" ? "Z" : "X";
}
function digitalColor(v) { return DIGITAL_COLORS[digitalLevel(v)]; }

function rfColor(p) {
  const [lo, hi] = S.rfrange || [-60, 0];
  const f = Math.max(0, Math.min(1, (p - lo) / (hi - lo || 1)));
  const c = voltRGB(f);
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function voltColor(v) {
  const [lo, hi] = (S.rmode === "route" ? S.vrangeRoute : S.vrange) || [0, 1];
  const f = Math.max(0, Math.min(1, (v - lo) / (hi - lo || 1)));
  const c = voltRGB(f);
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function voltRGB(f) {  // blue (low) - grey (mid) - red (high)
  const a = [70, 120, 220], m = [150, 150, 150], b = [235, 80, 60];
  const mix = (p, q, s) => p.map((x, i) => Math.round(x + (q[i] - x) * s));
  return f < 0.5 ? mix(a, m, f * 2) : mix(m, b, (f - 0.5) * 2);
}

// The colour scale is fixed by the whole run of the nets being coloured, so a colour means the
// same voltage at every cursor position (and while Play runs).
function updateVRange() {
  const names = S.vsel ? new Set(S.rows.map((r) => r.net)) : null;
  let lo = Infinity, hi = -Infinity;
  for (const n of S.info.nets) {
    if (n.vmin === undefined || (names && !names.has(n.name)) || (!names && !n.board)) continue;
    lo = Math.min(lo, n.vmin); hi = Math.max(hi, n.vmax);
  }
  if (!isFinite(lo)) { lo = 0; hi = 5; }
  if (hi - lo < 1e-6) { lo -= 0.5; hi += 0.5; }
  S.vrange = [lo, hi];
}

// ------------------------------------------------------------------ trace map (M7 stage H)
// Z0, delay and DC resistance per mm of every track, from the M5 cross-section solver. The
// server solves each distinct cross-section once (shared with [layout] runs through the
// project's line cache) and reports progress until the map is complete.
const TMODES = { z0: { key: "z0", label: "Z0", unit: "Ω" }, td: { key: "td", label: "delay", unit: "ps/mm" },
  rmm: { key: "r", label: "DC resistance", unit: "mΩ/mm" } };
let tmapTimer = null;
async function loadTraceMap() {
  clearTimeout(tmapTimer);
  const got = await Promise.all((BP.list.length ? BP.list : [null]).map((p) => api(`/api/tracemap${p ? "?b=" + encodeURIComponent(p.name) : ""}`)));
  let more = false;
  eachBoard((k) => {
    const m = got[k];
    if (m.error && !m.state) m.state = "error";  // a saved page has no solver behind it
    S.tmap = m;
    more = more || m.state === "running" || m.state === "idle";
  });
  if (more) tmapTimer = setTimeout(loadTraceMap, 700);
  drawBoard();
}
function tmapColor(v) {
  const r = S.tmap && S.tmap.range && S.tmap.range[TMODES[S.tmode].key];
  if (!r) return "#888";
  const f = Math.max(0, Math.min(1, (v - r[0]) / (r[1] - r[0] || 1)));
  const c = voltRGB(f);
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function trackStyle(ti) {  // a track's colour in a trace-map mode, or null for the net style
  if (!S.tmode) return null;
  const row = S.tmap && S.tmap.tracks ? S.tmap.tracks[ti] : null;
  if (!row) return { color: "#6c737c", alpha: 0.35, lit: false };
  const v = row[TMODES[S.tmode].key];
  if (v === null || v === undefined) return { color: "#6c737c", alpha: 0.6, lit: false };  // no reference plane
  return { color: tmapColor(v), alpha: 0.95, lit: true };
}
function drawTraceLegend(ctx, w, h) {
  const M = TMODES[S.tmode], bw = Math.min(220, w * 0.4), x = 10, y = h - 22;
  ctx.globalAlpha = 1; ctx.fillStyle = "#101214cc"; ctx.fillRect(x - 6, y - 18, bw + 200, 36);
  ctx.font = "11px system-ui"; ctx.fillStyle = "#c4c9d0"; ctx.textAlign = "left";
  const m = S.tmap;
  if (!m || m.state !== "done") {
    const txt = !m ? "Loading the trace map…" : m.state === "error" ? `Trace map failed: ${m.error}`
      : `Solving track cross-sections: ${m.done} of ${m.total} tracks (saved for next time)`;
    ctx.fillText(txt, x, y + 4); return;
  }
  const r = m.range[M.key];
  if (!r) { ctx.fillText(`No track has a ${M.label} (no reference plane anywhere)`, x, y + 4); return; }
  const g = ctx.createLinearGradient(x, 0, x + bw, 0);
  for (const f of [0, 0.25, 0.5, 0.75, 1]) { const c = voltRGB(f); g.addColorStop(f, `rgb(${c})`); }
  ctx.fillStyle = g; ctx.fillRect(x, y, bw, 8);
  ctx.fillStyle = "#c4c9d0";
  const nd = M.key === "z0" ? 1 : 2, ex = (m.extremes || {})[M.key] || r;
  ctx.fillText(`${ex[0] < r[0] ? "≤ " : ""}${r[0].toFixed(nd)} ${M.unit}`, x, y + 19);
  ctx.textAlign = "right"; ctx.fillText(`${ex[1] > r[1] ? "≥ " : ""}${r[1].toFixed(nd)} ${M.unit}`, x + bw, y + 19);
  ctx.textAlign = "center"; ctx.fillText(`Track ${M.label}`, x + bw / 2, y - 5);
  ctx.textAlign = "left"; ctx.fillStyle = "#6c737c"; ctx.fillRect(x + bw + 14, y, 12, 8);
  ctx.fillStyle = "#c4c9d0"; ctx.fillText(M.key === "r" ? "no data" : "no reference plane", x + bw + 30, y + 8);
}
function trackTip(ti) {
  const row = S.tmap && S.tmap.tracks ? S.tmap.tracks[ti] : null;
  if (!row) return S.tmap && S.tmap.state === "running" ? "<br><i>solving cross-sections…</i>"
    : "<br><i>Board → Trace impedance shows Z0, delay and resistance</i>";
  const kind = { microstrip: "microstrip", stripline: "stripline", embedded: "embedded line", none: "no reference plane" }[row.kind] || row.kind;
  const planes = row.planes.filter(Boolean).join(" and ");
  let t = `<br>${esc(kind)}${planes ? " over " + esc(planes) : ""}`;
  if (row.z0 !== null) t += `<br>Z0 <b>${row.z0.toFixed(1)} Ω</b>, delay ${row.td.toFixed(2)} ps/mm (εeff ${row.er.toFixed(2)})`;
  t += `<br>R ${row.r.toFixed(2)} mΩ/mm`;
  t += `<br>this track: ${row.len.toFixed(2)} mm` + (row.td !== null ? `, ${(row.td * row.len).toFixed(1)} ps` : "") + `, ${(row.r * row.len).toFixed(2)} mΩ`;
  if (row.cover !== null && row.cover < 1 && row.kind !== "none") t += `<br><i>plane under ${Math.round(row.cover * 100)} % of it</i>`;
  return t;
}

// --------------------------------------------- board copper of a run (M7 stage H)
// A run with board copper ([layout], or Board copper in the app) saves layout.json: per net its
// sections, each with its circuit nodes in order along the copper ([a, cells..., b]) and the
// copper itself. "Signals along the routes" colours each piece of track by the voltage at its
// place on the line at cursor A (linear between the cell nodes); pads take their own node.
function routeV(sec, f) {  // voltage at fraction f (0 at node a, 1 at node b) along a section
  const ns = sec.nodes, n = ns.length - 1, x = Math.max(0, Math.min(1, f)) * n, i = Math.min(n - 1, Math.floor(x));
  const va = S.values.v[ns[i]], vb = S.values.v[ns[i + 1]];
  if (typeof va !== "number" || typeof vb !== "number") return typeof va === "number" ? va : vb;
  return va + (vb - va) * (x - i);
}
function routeRange() {  // whole-run range of every node of the modelled nets: a fixed colour scale
  let lo = Infinity, hi = -Infinity;
  const base = (n) => n.split("@")[0].split("~")[0];
  const routed = new Set(allRoutes().flatMap((r) => Object.keys(r.nets || {})));
  for (const n of S.info.nets) {
    if (n.vmin === undefined || !routed.has(base(n.name))) continue;
    lo = Math.min(lo, n.vmin); hi = Math.max(hi, n.vmax);
  }
  if (!isFinite(lo)) { lo = 0; hi = 5; }
  if (hi - lo < 1e-6) { lo -= 0.5; hi += 0.5; }
  return [lo, hi];
}
function drawRoutes(ctx, P, s) {
  if (!S.values) return;
  ctx.lineCap = "round";
  for (const [net, m] of Object.entries(S.routes.nets)) {
    if (S.onlySel && !S.rows.some((r) => baseNet(r.net) === net)) continue;
    for (const sec of m.sections) {
      const segs = sec.segments || [];
      const total = segs.reduce((a, g) => a + (g.length_mm || Math.hypot(g.x2 - g.x1, g.y2 - g.y1)), 0) || 1;
      let at = 0;
      for (const g of segs) {
        if (S.layersOn[g.layer] === false) { at += g.length_mm || 0; continue; }
        const L = g.length_mm || Math.hypot(g.x2 - g.x1, g.y2 - g.y1);
        const k = Math.max(1, Math.ceil(2 * (sec.nodes.length - 1) * L / total));
        for (let j = 0; j < k; j++) {
          const u0 = j / k, u1 = (j + 1) / k, v = routeV(sec, (at + L * (u0 + u1) / 2) / total);
          if (typeof v !== "number") continue;
          const pt = (u) => g.mid ? arcPoint(g, u) : [g.x1 + (g.x2 - g.x1) * u, g.y1 + (g.y2 - g.y1) * u];
          const [a, b] = P(...pt(u0)), [c, d] = P(...pt(u1));
          ctx.globalAlpha = 0.95; ctx.strokeStyle = voltColor(v); ctx.lineWidth = Math.max(1.5, (g.width_mm || g.width || 0.2) * s);
          ctx.beginPath(); ctx.moveTo(a, b); ctx.lineTo(c, d); ctx.stroke();
        }
        at += L;
      }
    }
    for (const f of S.board.footprints) for (const p of f.pads) {  // each pad at its own node
      const node = (m.pin_nodes || m.pins || {})[`${f.ref}.${p.n}`];
      const v = node !== undefined ? S.values.v[node] : undefined;
      if (typeof v !== "number") continue;
      ctx.globalAlpha = 1; ctx.fillStyle = voltColor(v); drawPad(ctx, p, P, s);
    }
  }
  ctx.globalAlpha = 1;
}
function arcPoint(g, u) {  // point at fraction u along the arc through (x1,y1), mid, (x2,y2)
  const [x1, y1, x3, y3] = [g.x1, g.y1, g.x2, g.y2], [x2, y2] = g.mid;
  const d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2));
  if (Math.abs(d) < 1e-12) return [x1 + (x3 - x1) * u, y1 + (y3 - y1) * u];
  const ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d;
  const uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d;
  const r = Math.hypot(x1 - ux, y1 - uy), a1 = Math.atan2(y1 - uy, x1 - ux), am = Math.atan2(y2 - uy, x2 - ux), a3 = Math.atan2(y3 - uy, x3 - ux);
  const norm = (a) => (a % (2 * Math.PI) + 2 * Math.PI) % (2 * Math.PI);
  let sweep = norm(a3 - a1);
  if (norm(am - a1) > sweep) sweep -= 2 * Math.PI;  // the arc goes the other way round
  const a = a1 + sweep * u;
  return [ux + r * Math.cos(a), uy + r * Math.sin(a)];
}
// Return-path findings (M5 stage D, layout.json): a marker each, the text on hover.
const FINDING = { no_reference: ["#ff5c8a", "no reference plane"], plane_gap: ["#f2c94c", "over a plane gap"],
  ref_change_no_stitch: ["#c77dff", "reference changes, no stitching via"] };
function drawFindings(ctx, P) {
  ctx.save(); ctx.globalAlpha = 1; ctx.lineWidth = 1.5;
  for (const f of S.findings) {
    if (S.onlySel && !S.rows.some((r) => baseNet(r.net) === f.net.replace(/^\//, ""))) continue;
    const [x, y] = P(f.x, f.y), c = (FINDING[f.kind] || ["#ffffff"])[0];
    ctx.fillStyle = c; ctx.strokeStyle = "#101214";
    ctx.beginPath(); ctx.moveTo(x, y - 7); ctx.lineTo(x + 6, y + 4); ctx.lineTo(x - 6, y + 4); ctx.closePath(); ctx.fill(); ctx.stroke();
  }
  ctx.restore();
}
function findingAt(px, py) {
  if (!S.findings || !S.findings.length || !$("findings").checked) return null;
  const cv = bcv();
  for (const f of S.findings) {
    const [x, y] = toScreen(f.x, f.y, cv.clientWidth, cv.clientHeight);
    if (Math.hypot(px - x, py - y + 1) <= 7) return f;
  }
  return null;
}
function routeNote() {
  const m = S.routes && S.routes.nets ? Object.values(S.routes.nets) : [];
  if (m.length && !m.some((x) => x.sections.some((q) => q.segments && q.segments.length)))
    return "This run's layout data has no track geometry (it was made before layout stage D)";
  return "";
}

// Plane voltage drop: the power copper's potential with each power pin held at its voltage at
// cursor A, solved on a display grid by the server; shown as the drop below the net's own node.
let planeTimer = null;
async function loadPlane() {
  if (S.cursorA === null) S.cursorA = (S.t0 + S.t1) / 2;
  const t = S.cursorA;
  const got = await Promise.all((BP.list.length ? BP.list : [null]).map((p) => api(`/api/plane?t=${t}${p ? "&b=" + encodeURIComponent(p.name) : ""}`)));
  eachBoard((k) => { S.plane = got[k]; });
  drawBoard();
}
function planeColor(dv, lo, hi) {  // blue: least drop on the copper, red: most
  const c = voltRGB(Math.max(0, Math.min(1, (dv - lo) / (hi - lo || 1e-12))));
  return `rgb(${c[0]},${c[1]},${c[2]})`;
}
function drawPlane(ctx, P, w, h) {
  const pl = S.plane;
  if (!pl || pl.error) return;
  let lo = Infinity, hi = -Infinity;
  for (const n of Object.values(pl.nets || {})) for (const c of n.cells) { const dv = n.nominal - c[4]; lo = Math.min(lo, dv); hi = Math.max(hi, dv); }
  if (!isFinite(lo)) return;
  for (const n of Object.values(pl.nets || {})) {
    for (const [x, y, cw, ch, v, li] of n.cells) {
      if (S.layersOn[n.layers[li]] === false) continue;
      const [a, b] = P(x - cw / 2, y - ch / 2), [c, d] = P(x + cw / 2, y + ch / 2);
      ctx.globalAlpha = 0.9; ctx.fillStyle = planeColor(n.nominal - v, lo, hi);
      ctx.fillRect(Math.min(a, c), Math.min(b, d), Math.abs(c - a) + 0.5, Math.abs(d - b) + 0.5);
    }
  }
  ctx.globalAlpha = 1;
  S.planeLo = lo; S.planeHi = hi;
}
function planeAt(px, py) {
  const pl = S.plane;
  if (!pl || !pl.nets) return null;
  const cv = bcv(), [bx, by] = toBoard(px, py, cv.clientWidth, cv.clientHeight);
  for (const [net, n] of Object.entries(pl.nets))
    for (const [x, y, cw, ch, v, li] of n.cells)
      if (Math.abs(bx - x) <= cw / 2 && Math.abs(by - y) <= ch / 2 && S.layersOn[n.layers[li]] !== false)
        return { net, layer: n.layers[li], v, drop: n.nominal - v };
  return null;
}
function drawPlaneLegend(ctx, w, h) {
  const bw = Math.min(220, w * 0.4), x = 10, y = h - 22, pl = S.plane;
  ctx.globalAlpha = 1; ctx.fillStyle = "#101214cc"; ctx.fillRect(x - 6, y - 18, bw + 12, 36);
  ctx.font = "11px system-ui"; ctx.fillStyle = "#c4c9d0"; ctx.textAlign = "left";
  if (!pl) { ctx.fillText("Solving the plane…", x, y + 4); return; }
  if (pl.error) { ctx.fillText(pl.error, x, y + 4); return; }
  const g = ctx.createLinearGradient(x, 0, x + bw, 0);
  for (const f of [0, 0.25, 0.5, 0.75, 1]) { const c = voltRGB(f); g.addColorStop(f, `rgb(${c})`); }
  ctx.fillStyle = g; ctx.fillRect(x, y, bw, 8);
  ctx.fillStyle = "#c4c9d0"; ctx.fillText(`${((S.planeLo || 0) * 1e3).toFixed(3)} mV`, x, y + 19);
  ctx.textAlign = "right"; ctx.fillText(`${((S.planeHi || 0) * 1e3).toFixed(3)} mV`, x + bw, y + 19);
  ctx.textAlign = "left"; ctx.fillText(`Drop below ${Object.keys(pl.nets).join(", ")} at A = ${fmtT(pl.t)}`, x, y - 5);
}

function setBoardMode(m) {
  S.rmode = m === "route" || m === "plane" ? m : null;
  if (S.rmode) {
    S.tmode = null; S.vcolor = false; S.vsel = false; S.rfmode = false; $("bmode").value = m;
    if (m === "route") { S.vrangeRoute = routeRange(); loadValues(); } else loadPlane();
    return;
  }
  S.tmode = TMODES[m] ? m : null;
  if (S.tmode) {
    S.vcolor = false; S.vsel = false; S.rfmode = false; $("bmode").value = m;
    if (!S.tmap || S.tmap.state !== "done") loadTraceMap(); else drawBoard();
    return;
  }
  S.vcolor = m !== "signal"; S.vsel = m === "voltsel"; S.rfmode = m === "rf";
  S.rfrange = S.info.rf ? S.info.rf.prange : [-60, 0];
  $("bmode").value = m;
  updateVRange();
  if (S.vcolor) loadValues(); else drawBoard();
}

// the board follows cursor A in the modes that show values at A
function boardFollow() {
  if (S.vcolor || S.rmode === "route") return loadValues();
  if (S.rmode === "plane") return loadPlane();
  return Promise.resolve();
}
async function loadValues() {
  if (S.cursorA === null) S.cursorA = (S.t0 + S.t1) / 2;
  S.values = await api(`/api/values?t=${S.cursorA}`);
  updateVRange();
  drawBoard();
}

function fitBoard() {
  eachBoard(() => {
    if (!S.board || !S.board.bbox) return;
    const cv = bcv(), [x0, y0, x1, y1] = S.board.bbox;
    const w = cv.clientWidth, h = cv.clientHeight, pad = 20;
    const s = Math.min((w - 2 * pad) / (x1 - x0 || 1), (h - 2 * pad) / (y1 - y0 || 1));
    S.view = { s, cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
  });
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

// A system of boards: one pane (canvas) per board, all on cursor A and one colour scale. The
// board drawing works on S.board, S.routes, S.view...; useBoard(k) swaps those per-board
// fields in, so each pane draws, hit-tests and zooms with the same code as a single board.
const BP = { list: [], k: 0 };
const PER_BOARD = ["board", "routes", "view", "findings", "plane", "planeLo", "planeHi", "tmap", "labelRects"];
function bcv() { return BP.list.length ? BP.list[BP.k].cv : $("boardcanvas"); }
function useBoard(k) {
  if (!BP.list.length || k === BP.k) return;
  const cur = BP.list[BP.k].st, nxt = BP.list[k].st;
  for (const f of PER_BOARD) { cur[f] = S[f]; S[f] = nxt[f]; }
  BP.k = k;
}
function eachBoard(fn) {  // run fn(k) with board k in S, for every pane (or the one board)
  if (!BP.list.length) return fn(0);
  const k0 = BP.k;
  for (let k = 0; k < BP.list.length; k++) { useBoard(k); fn(k); }
  useBoard(k0);
}
function allRoutes() {
  if (!BP.list.length) return [S.routes || {}];
  return BP.list.map((p, k) => (k === BP.k ? S.routes : p.st.routes) || {});
}
function drawBoard() { eachBoard(() => drawBoard1()); }
function drawBoard1() {
  if (!S.board || !S.view) return;
  if (S.vcolor) updateVRange();
  const cv = bcv();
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
      if (st.hidden) continue;
      ctx.globalAlpha = st.lit ? 0.45 : st.alpha * 0.35;
      ctx.fillStyle = st.color || base;
      ctx.beginPath();
      for (const poly of z.polys) poly.forEach(([x, y], i) => { const [a, b] = P(x, y); i ? ctx.lineTo(a, b) : ctx.moveTo(a, b); });
      ctx.fill("evenodd");
    }
    ctx.lineCap = "round";
    for (let ti = 0; ti < S.board.tracks.length; ti++) {
      const t = S.board.tracks[ti];
      if (t.layer !== layer) continue;
      const st = (S.onlySel && netStyle(t.net).hidden) ? { hidden: true } : (trackStyle(ti) || netStyle(t.net));
      if (st.hidden) continue;
      const draw = () => {
        ctx.globalAlpha = st.alpha; ctx.strokeStyle = st.color || base;
        ctx.lineWidth = Math.max(st.line || 1, t.w * s);
        ctx.beginPath(); const [a, b] = P(t.p[0], t.p[1]), [c, d] = P(t.p[2], t.p[3]);
        if (t.mid) { const [mx, my] = P(t.mid[0], t.mid[1]); arcThrough(ctx, a, b, mx, my, c, d); } else { ctx.moveTo(a, b); ctx.lineTo(c, d); }
        ctx.stroke();
      };
      st.lit ? lit.push(draw) : draw();
    }
  });
  lit.forEach((f) => f());
  if (S.rmode === "plane") drawPlane(ctx, P, w, h);
  // pads and vias on top
  for (const f of S.board.footprints) {
    for (const p of f.pads) {
      const on = S.board.copper.some((l) => S.layersOn[l] !== false && padOnLayer(p, l));
      if (!on) continue;
      const st = netStyle(p.net);
      if (st.hidden) { if (S.onlySel) ghostPad(ctx, p, P, s); continue; }
      ctx.globalAlpha = st.lit && !st.line ? 1 : st.alpha;
      ctx.fillStyle = st.color || "#b8a15a";
      drawPad(ctx, p, P, s);
    }
  }
  for (const v of S.board.vias) {
    const st = netStyle(v.net);
    if (st.hidden) continue;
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
  if (S.rmode === "route") drawRoutes(ctx, P, s);
  if (S.focus) drawFocus(ctx, P);
  if (S.findings && S.findings.length && $("findings").checked) drawFindings(ctx, P);
  if (S.rmode === "route") { drawVoltLegend(ctx, w, h); const note = routeNote(); if (note) { ctx.fillStyle = "#c4c9d0"; ctx.font = "12px system-ui"; ctx.textAlign = "left"; ctx.fillText(note, 10, 18); } }
  if (S.rmode === "plane") drawPlaneLegend(ctx, w, h);
  if (S.vcolor) drawVoltLegend(ctx, w, h);
  if (S.tmode) drawTraceLegend(ctx, w, h);
  if (S.vcolor && S.values) drawVoltLabels(ctx, P);
}

// A part picked in the app: a box around its pads, its reference and value above it.
function footprintBox(ref) {
  const f = S.board.footprints.find((q) => q.ref === ref);
  if (!f) return null;
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  for (const p of f.pads) {
    const r = Math.max(p.w, p.h) / 2;
    x0 = Math.min(x0, p.x - r); y0 = Math.min(y0, p.y - r); x1 = Math.max(x1, p.x + r); y1 = Math.max(y1, p.y + r);
  }
  if (!isFinite(x0)) { x0 = f.x - 1; x1 = f.x + 1; y0 = f.y - 1; y1 = f.y + 1; }
  return { f, b: [x0, y0, x1, y1] };
}
function drawFocus(ctx, P) {
  const fb = footprintBox(S.focus);
  if (!fb) return;
  const [a, b] = P(fb.b[0], fb.b[1]), [c, d] = P(fb.b[2], fb.b[3]);
  const x = Math.min(a, c) - 6, y = Math.min(b, d) - 6, w = Math.abs(c - a) + 12, h = Math.abs(d - b) + 12;
  ctx.save(); ctx.globalAlpha = 1; ctx.strokeStyle = "#ffd54a"; ctx.lineWidth = 2; ctx.setLineDash([6, 4]);
  ctx.strokeRect(x, y, w, h); ctx.setLineDash([]);
  ctx.font = "600 12px system-ui"; ctx.textAlign = "left"; ctx.fillStyle = "#ffd54a";
  ctx.fillText(`${fb.f.ref} ${fb.f.value || ""}`, x, y - 6); ctx.restore();
}
function focusPart(ref) {
  const fb = footprintBox(ref);
  if (!fb) return false;
  S.focus = ref;
  const cv = bcv(), w = cv.clientWidth, h = cv.clientHeight, [x0, y0, x1, y1] = fb.b;
  const span = Math.max(x1 - x0, y1 - y0, 4);
  S.view = { s: Math.min(w, h) / (span * 4), cx: (x0 + x1) / 2, cy: (y0 + y1) / 2 };
  drawBoard();
  return true;
}

function ghostPad(ctx, p, P, s) {  // other nets' pads as faint outlines, for orientation
  ctx.save(); ctx.globalAlpha = 0.18; ctx.fillStyle = "#6c737c"; drawPad(ctx, { ...p, drill: 0 }, P, s); ctx.restore();
}

function drawVoltLegend(ctx, w, h) {
  const [lo, hi] = S.rfmode ? S.rfrange : S.rmode === "route" ? S.vrangeRoute : S.vrange, unit = S.rfmode ? "dBm" : "V", bw = Math.max(Math.min(w - 20, 150), Math.min(220, w * 0.4)), x = 10, y = h - 22;
  const g = ctx.createLinearGradient(x, 0, x + bw, 0);
  for (const f of [0, 0.25, 0.5, 0.75, 1]) { const c = voltRGB(f); g.addColorStop(f, `rgb(${c})`); }
  ctx.globalAlpha = 1; ctx.fillStyle = "#101214cc"; ctx.fillRect(x - 6, y - 18, bw + 12, 36);
  ctx.fillStyle = g; ctx.fillRect(x, y, bw, 8);
  ctx.fillStyle = "#c4c9d0"; ctx.font = "11px system-ui";
  ctx.textAlign = "left"; ctx.fillText(fmtV(lo, unit), x, y + 19);
  ctx.textAlign = "right"; ctx.fillText(fmtV(hi, unit), x + bw, y + 19);
  ctx.textAlign = "center";
  ctx.fillText(S.values ? (S.rfmode ? "RF power " : "") + `at A = ${fmtT(S.values.t)}` + (S.vsel ? ", selected nets" : "") : "place cursor A", x + bw / 2, y - 5);
  if (S.rfmode && S.rows.some((r) => r.kind !== "rf" && S.info.nets.some((n) => n.name === r.net && n.board))) {
    ctx.fillStyle = "#c4c9d0"; ctx.textAlign = "left"; ctx.fillText("Others: own colour, brighter = higher", x, y - 24);
  }
  const digital = S.rfmode ? false : S.vsel ? S.rows.some((r) => r.kind === "digital")
    : S.info.nets.some((n) => n.kind === "digital" && n.board);
  if (digital) {  // logic levels, on their own key beside the voltage bar
    let dx = x + bw + 18;
    ctx.fillStyle = "#101214cc"; ctx.fillRect(dx - 6, y - 18, 236, 36);
    ctx.fillStyle = "#c4c9d0"; ctx.textAlign = "left"; ctx.fillText("digital", dx, y - 5);
    for (const k of ["0", "1", "Z", "X"]) {
      ctx.fillStyle = DIGITAL_COLORS[k]; ctx.fillRect(dx, y, 12, 8);
      ctx.fillStyle = "#c4c9d0"; ctx.fillText(k === "0" ? "low" : k === "1" ? "high" : k, dx + 15, y + 8);
      dx += k === "0" || k === "1" ? 58 : 34;
    }
  }
}

function drawVoltLabels(ctx, P) {
  // each selected net's voltage beside its pad nearest the board centre; drag to move (the
  // offset is kept per net, in screen pixels from the pad), double-click to put it back
  S.labelRects = [];
  if (!S.showLabels) return;
  const [x0, y0, x1, y1] = S.board.bbox, mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
  ctx.font = "600 11px system-ui"; ctx.textAlign = "left";
  const placed = [];
  for (const r of S.rows) {
    const v = S.values.v[r.net];
    if (v === undefined) continue;
    let best = null, bd = Infinity;
    for (const f of S.board.footprints) for (const p of f.pads) {
      if (simNet(p.net) !== baseNet(r.net)) continue;
      const d = Math.hypot(p.x - mx, p.y - my);
      if (d < bd) { bd = d; best = p; }
    }
    if (!best) continue;
    const dig = r.kind === "digital";
    const lvl = dig ? (v === 1 || v === "1" || v === "H" ? "1 (high)" : v === 0 || v === "0" || v === "L" ? "0 (low)" : String(v)) : null;
    const txt = `${r.net} ${dig ? lvl : typeof v === "number" ? fmtV(v, r.unit) : v}`;
    const tw = ctx.measureText(txt).width, lw = tw + 8, lh = 16;
    const [ax, ay] = P(best.x, best.y);
    let lx, ly;
    const right = bcv().clientWidth - lw - 4;  // a label stays on its board's pane
    const off = S.labelOff[r.net];
    if (off) { lx = ax + off[0]; ly = ay + off[1]; }
    else {  // automatic: right of the pad, stacked below any label already there
      lx = Math.max(2, Math.min(ax + 7, right)); ly = ax + 7 > right ? ay + 12 : ay - 9;  // moved left: below its line, not over it
      const hit = (yy) => placed.some((q) => lx < q[0] + q[2] && q[0] < lx + lw && yy < q[1] + lh && q[1] < yy + lh);
      for (let k = 0; k < 20 && hit(ly); k++) ly += 17;
    }
    placed.push([lx, ly, lw]);
    if (off || ly !== ay - 9) {  // leader from the pad to the label
      ctx.strokeStyle = r.color; ctx.lineWidth = 1; ctx.globalAlpha = 0.9;
      ctx.beginPath(); ctx.moveTo(ax, ay); ctx.lineTo(Math.max(lx, Math.min(lx + lw, ax)), Math.max(ly, Math.min(ly + lh, ay))); ctx.stroke();
      ctx.fillStyle = r.color; ctx.beginPath(); ctx.arc(ax, ay, 2.5, 0, 2 * Math.PI); ctx.fill();
    }
    ctx.globalAlpha = 0.88; ctx.fillStyle = "#0c0e10"; ctx.fillRect(lx, ly, lw, lh);
    ctx.globalAlpha = 1; ctx.fillStyle = r.color; ctx.fillRect(lx, ly, 3, lh);
    ctx.fillStyle = "#e6e9ee"; ctx.fillText(txt, lx + 6, ly + 12);
    S.labelRects.push({ net: r.net, x: lx, y: ly, w: lw, h: lh, ax, ay });
  }
}
function labelAt(x, y) {
  for (let i = S.labelRects.length - 1; i >= 0; i--) {
    const q = S.labelRects[i];
    if (x >= q.x && x <= q.x + q.w && y >= q.y && y <= q.y + q.h) return q;
  }
  return null;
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
  const cv = bcv(), w = cv.clientWidth, h = cv.clientHeight;
  const [bx, by] = toBoard(px, py, w, h), tol = 4 / S.view.s;
  for (const f of S.board.footprints) {
    for (const p of f.pads) {
      const r = Math.max(p.w, p.h) / 2;
      if (Math.hypot(bx - p.x, by - p.y) <= r) return { kind: "pad", net: p.net, label: `${f.ref} pin ${p.n}`, part: f.value };
    }
  }
  for (const v of S.board.vias) if (Math.hypot(bx - v.x, by - v.y) <= v.size / 2 + tol) return { kind: "via", net: v.net, label: "via" };
  let best = null, bd = Infinity, bi = -1;
  S.board.tracks.forEach((t, i) => {
    if (S.layersOn[t.layer] === false) return;
    const d = segDist(bx, by, t.p[0], t.p[1], t.p[2], t.p[3]) - t.w / 2;
    if (d < bd) { bd = d; best = t; bi = i; }
  });
  if (best && bd <= tol) return { kind: "track", net: best.net, ti: bi, label: `track on ${best.layer}, ${best.w} mm wide` };
  return null;
}

function segDist(px, py, x1, y1, x2, y2) {
  const dx = x2 - x1, dy = y2 - y1, L = dx * dx + dy * dy;
  const u = L ? Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / L)) : 0;
  return Math.hypot(px - (x1 + u * dx), py - (y1 + u * dy));
}

function placeTip(tip, e) {  // beside the mouse, flipped to stay inside the board pane
  const cv = bcv(), w = cv.clientWidth, h = cv.clientHeight, tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = (e.offsetX + 14 + tw > w ? Math.max(0, e.offsetX - 14 - tw) : e.offsetX + 14) + "px";
  tip.style.top = (e.offsetY + 10 + th > h ? Math.max(0, e.offsetY - 10 - th) : e.offsetY + 10) + "px";
}
function setupBoardEvents(cv = $("boardcanvas"), k = 0) {
  const tip = $("tip"), on = () => { useBoard(k); if (tip.parentNode !== cv.parentNode) cv.parentNode.appendChild(tip); };
  let drag = null;
  cv.addEventListener("wheel", (e) => {
    on();
    e.preventDefault();
    const w = cv.clientWidth, h = cv.clientHeight;
    const [bx, by] = toBoard(e.offsetX, e.offsetY, w, h);
    const k = e.deltaY > 0 ? 0.8 : 1.25;
    S.view.s *= k;
    const [nx, ny] = toBoard(e.offsetX, e.offsetY, w, h);
    S.view.cx += bx - nx; S.view.cy += by - ny;
    drawBoard();
  }, { passive: false });
  cv.addEventListener("mousedown", (e) => {
    on();
    const lab = labelAt(e.offsetX, e.offsetY);
    drag = { x: e.offsetX, y: e.offsetY, cx: S.view.cx, cy: S.view.cy, moved: false,
      label: lab ? { net: lab.net, ox: lab.x - lab.ax, oy: lab.y - lab.ay } : null };
  });
  cv.addEventListener("dblclick", (e) => {
    on();
    const lab = labelAt(e.offsetX, e.offsetY);
    if (lab) { delete S.labelOff[lab.net]; store.set("labels", S.labelOff); drawBoard(); }
  });
  cv.addEventListener("mousemove", (e) => {
    on();
    if (drag && drag.label) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 2) drag.moved = true;
      S.labelOff[drag.label.net] = [drag.label.ox + dx, drag.label.oy + dy];
      tip.hidden = true; drawBoard(); return;
    }
    if (!drag && labelAt(e.offsetX, e.offsetY)) { cv.style.cursor = "move"; tip.hidden = true; return; }
    cv.style.cursor = "";
    if (drag) {
      const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true;
      if (drag.moved) {
        S.view.cx = drag.cx - dx / (S.view.s * (S.flip ? -1 : 1)); S.view.cy = drag.cy - dy / S.view.s;
        drawBoard(); tip.hidden = true; return;
      }
    }
    const fd = findingAt(e.offsetX, e.offsetY);
    if (fd) { tip.innerHTML = `<b>${esc((FINDING[fd.kind] || [0, fd.kind])[1])}</b><br>net ${esc(fd.net)}, ${esc(fd.layer)}${fd.length_mm ? `, ${fd.length_mm.toFixed(2)} mm` : ""}<br>${esc(fd.text)}`;
      tip.hidden = false; placeTip(tip, e); return; }
    const ph = S.rmode === "plane" ? planeAt(e.offsetX, e.offsetY) : null;
    if (ph) { tip.innerHTML = `${esc(ph.net)} copper (${esc(ph.layer)})<br><b>${(ph.v).toFixed(5)} V</b>, ${(ph.drop * 1e3).toFixed(3)} mV below ${esc(ph.net)} at A`; tip.hidden = false;
      placeTip(tip, e); return; }
    const hit = hitTest(e.offsetX, e.offsetY);
    if (!hit) { tip.hidden = true; return; }
    const sn = simNet(hit.net);
    let txt = `${esc(hit.label)}${hit.part ? " (" + esc(hit.part) + ")" : ""}<br>net <b>${esc(hit.net || "(none)")}</b>`;
    const lay = hit.net ? layoutOf(hit.net) : null;
    if (lay && lay.routed > 0) txt += `<br>routed ${mm(lay.routed)} mm, ${lay.vias} via${lay.vias === 1 ? "" : "s"}`;
    if (hit.kind === "track") txt += trackTip(hit.ti);
    if (S.rmode === "route" && S.values && S.routes.nets[sn] && hit.kind === "pad") {
      const node = (S.routes.nets[sn].pin_nodes || {})[hit.label.replace(" pin ", ".")];
      if (node && typeof S.values.v[node] === "number") txt += `<br>this pin: <b>${esc(fmtV(S.values.v[node], "V"))}</b> at A (node ${esc(node)})`;
    }
    if (sn === undefined && hit.net && !boardOnly()) txt += "<br><i>not in this simulation</i>";
    else if (S.values && sn !== undefined) txt += `<br>${esc(fmtV(S.values.v[sn], "V"))} at A`;
    tip.innerHTML = txt; tip.hidden = false;
    placeTip(tip, e);
  });
  cv.addEventListener("mouseleave", () => { tip.hidden = true; });
  window.addEventListener("mouseup", (e) => {
    if (!drag) return;
    on();  // the click acts on this pane's board
    const d = drag; drag = null;
    if (d.label) { if (d.moved) store.set("labels", S.labelOff); return; }
    if (d.moved || e.target !== cv) return;
    const hit = hitTest(d.x, d.y);
    if (hit && simNet(hit.net) !== undefined) addRow(simNet(hit.net));
  });
}

let boardEventsReady = false;
async function loadBoardPane(name) {
  const q = name ? "?b=" + encodeURIComponent(name) : "";
  const st = { board: await api("/api/board" + q), routes: await api("/api/routes" + q),
    view: null, plane: null, tmap: null, labelRects: [], planeLo: 0, planeHi: 0 };
  if (st.routes.error) st.routes = {};
  st.routes.nets = st.routes.nets || {};
  st.findings = st.routes.findings || [];
  return st;
}
function makePanes(boards) {  // one canvas per board in #boardwrap, each with its name
  const wrap = $("boardwrap");
  for (const old of wrap.querySelectorAll(".bpane")) old.remove();
  $("boardcanvas").style.display = boards.length > 1 ? "none" : "";
  wrap.classList.toggle("multi", boards.length > 1);
  if (boards.length < 2) return [];
  return boards.map((b, k) => {
    const pane = document.createElement("div");
    pane.className = "bpane";
    const cv = document.createElement("canvas");
    cv.className = "bcanvas";
    const nm = document.createElement("span");
    nm.className = "bpname"; nm.textContent = `${b.name} · ${b.pcb_name}`;
    pane.append(cv, nm);
    wrap.append(pane);
    setupBoardEvents(cv, k);
    return { name: b.name, cv, st: null };
  });
}
async function initBoard() {
  const boards = S.info.boards || [];
  BP.list = []; BP.k = 0;
  const panes = makePanes(boards);
  const sts = panes.length ? await Promise.all(panes.map((p) => loadBoardPane(p.name))) : [await loadBoardPane("")];
  panes.forEach((p, k) => { p.st = sts[k]; });
  for (const f of PER_BOARD) S[f] = sts[0][f];
  BP.list = panes;
  const routes = sts.map((x) => x.routes);
  $("bmode-route").hidden = !routes.some((r) => Object.keys(r.nets).length);
  $("bmode-plane").hidden = !routes.some((r) => Object.keys(r.power || {}).length);
  const nf = sts.reduce((a, x) => a + x.findings.length, 0);
  $("findings-l").hidden = !nf;
  $("findings-n").textContent = nf ? `(${nf})` : "";
  $("findings").onchange = () => drawBoard();
  S.rmode = null;
  $("board").hidden = false;
  const box = $("layers");
  box.textContent = "";
  for (const old of document.querySelectorAll(".pcbname")) old.remove();
  const nm = document.createElement("span");
  nm.className = "pcbname"; nm.textContent = panes.length ? `${panes.length} boards` : S.info.pcb_name;
  nm.title = panes.length ? boards.map((b) => `${b.name}: ${b.pcb_name}`).join("\n") : "PCB file shown";
  $("boardbar").insertBefore(nm, $("boardbar").firstChild);
  [...new Set(sts.flatMap((x) => x.board.copper || []))].forEach((l, i) => {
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
  $("onlysel").onchange = (e) => { S.onlySel = e.target.checked; drawBoard(); };
  $("vlabels").onchange = (e) => { S.showLabels = e.target.checked; drawBoard(); };
  $("bfit").onclick = fitBoard;
  if (!boardEventsReady) { setupBoardEvents(); boardEventsReady = true; }
  requestAnimationFrame(fitBoard);
}

// ---------------------------------------------------------------------------------- analysis
// Generic views of one signal (optionally minus another) over a span of time: eye diagram,
// histogram, spectrum, XY. They use the raw samples, resampled on a uniform time grid so that
// every view is time-weighted whatever step sizes the solver took.
const AN = { on: false, cache: new Map(), busy: false };

function parseSI(s) {
  const m = String(s).trim().match(/^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*([pnuµmkMG]?)/i);
  if (!m) return NaN;
  const k = { p: 1e-12, n: 1e-9, u: 1e-6, "µ": 1e-6, m: 1e-3, k: 1e3, M: 1e6, G: 1e9 }[m[2]] || 1;
  return parseFloat(m[1]) * k;
}
function fmtSI(v, unit, digits = 3) {
  if (!isFinite(v)) return "–";
  const a = Math.abs(v);
  if (a < 1e-15) return "0 " + unit;
  const pre = [[1e9, "G"], [1e6, "M"], [1e3, "k"], [1, ""], [1e-3, "m"], [1e-6, "µ"], [1e-9, "n"], [1e-12, "p"]];
  for (const [k, p] of pre) {
    if (a < k && k !== 1e-12) continue;
    let txt = (v / k).toPrecision(digits);
    if (txt.includes("e")) txt = String(+txt);
    return txt + " " + p + unit;
  }
  return v + " " + unit;
}

function anSignals() {
  if (!S.info) return [];
  const nets = S.info.nets.filter((n) => n.kind !== "digital" || true).map((n) => n.name)
    .concat(S.info.currents.map((c) => "i:" + c));
  return nets;
}
function fillSelect(sel, names, keep, none) {
  const v = keep !== undefined ? keep : sel.value;
  sel.textContent = "";
  if (none) { const o = document.createElement("option"); o.value = ""; o.textContent = "(none)"; sel.append(o); }
  const rowsFirst = S.rows.map((r) => r.net);
  for (const n of [...new Set(rowsFirst.concat(names))]) {
    const o = document.createElement("option"); o.value = n; o.textContent = n; sel.append(o);
  }
  if ([...sel.options].some((o) => o.value === v)) sel.value = v;
}
function refreshAnalysisControls() {
  const names = anSignals();
  const sig = $("an-sig"), minus = $("an-minus");
  const selNet = S.rows[S.sel] ? S.rows[S.sel].net : undefined;
  fillSelect(sig, names, sig.value || selNet);
  fillSelect(minus, names, minus.value, true);
  const type = $("an-type").value;
  $("an-sig-l").textContent = type === "xy" ? "X" : "Signal";
  $("an-minus-l").firstChild.textContent = type === "xy" ? "Y " : "minus ";
  $("an-minus-l").title = type === "xy" ? "Signal on the vertical axis" : "Subtract this signal (for a differential pair)";
  $("an-ui-l").hidden = type !== "eye";
  $("an-bins-l").hidden = type !== "hist";
  $("an-logf-l").hidden = type !== "fft";
}

function anSpan() {
  const m = $("an-span").value;
  if (m === "all") return [S.full[0], S.full[1]];
  if (m === "cursors" && S.cursorA !== null && S.cursorB !== null) return [Math.min(S.cursorA, S.cursorB), Math.max(S.cursorA, S.cursorB)];
  return [S.t0, S.t1];
}

async function rawWave(net, t0, t1) {
  const key = `${net}|${t0}|${t1}`;
  if (AN.cache.has(key)) return AN.cache.get(key);
  const d = await api(`/api/wave?net=${encodeURIComponent(net)}&t0=${t0}&t1=${t1}&px=8000`);
  let out;
  if (d.error) out = { error: d.error };
  else if (d.kind === "digital") {  // levels as 1 / 0 steps
    const lv = (v) => (v === "1" || v === "H" ? 1 : v === "0" || v === "L" ? 0 : 0.5);
    const t = [t0], y = [lv(d.start)];
    for (const [te, v] of d.events) { t.push(te, te); y.push(y[y.length - 1], lv(v)); }
    t.push(t1); y.push(y[y.length - 1]);
    out = { t, y, unit: "", decimated: false };
  } else if (d.kind === "minmax") {
    out = { t: d.t, y: d.t.map((_, i) => (d.lo[i] + d.hi[i]) / 2), unit: net.startsWith("i:") ? "A" : "V", decimated: true };
  } else out = { t: d.t, y: d.y, unit: net.startsWith("i:") ? "A" : "V", decimated: false };
  if (AN.cache.size > 40) AN.cache.clear();
  AN.cache.set(key, out);
  return out;
}

function resample(w, t0, t1, n) {  // linear interpolation on n uniform points
  const out = new Float64Array(n), dt = (t1 - t0) / (n - 1);
  let k = 0;
  for (let i = 0; i < n; i++) {
    const t = t0 + i * dt;
    while (k + 1 < w.t.length && w.t[k + 1] < t) k++;
    if (k + 1 >= w.t.length) { out[i] = w.y[w.t.length - 1]; continue; }
    const ta = w.t[k], tb = w.t[k + 1];
    const f = tb > ta ? Math.max(0, Math.min(1, (t - ta) / (tb - ta))) : 0;
    out[i] = w.y[k] + f * (w.y[k + 1] - w.y[k]);
  }
  return out;
}

async function anData(n) {
  const [t0, t1] = anSpan();
  const a = $("an-sig").value, b = $("an-minus").value;
  if (!a) return null;
  const wa = await rawWave(a, t0, t1);
  if (wa.error) return { error: wa.error };
  let y = resample(wa, t0, t1, n), yb = null, label = a;
  if (b) {
    const wb = await rawWave(b, t0, t1);
    if (wb.error) return { error: wb.error };
    yb = resample(wb, t0, t1, n);
    if ($("an-type").value !== "xy") { y = y.map((v, i) => v - yb[i]); label = `${a} − ${b}`; }
  }
  return { t0, t1, y, yb, label, unit: wa.unit, decimated: wa.decimated, color: (S.rows.find((r) => r.net === a) || {}).color || "#5aa9ff" };
}

function plotFrame(ctx, w, h, xr, yr, fx, fy, xlabel, ylabel, logx) {
  const L = 64, R = 14, T = 12, B = 34, pw = w - L - R, ph = h - T - B;
  const X = logx ? (x) => L + (Math.log10(x) - Math.log10(xr[0])) / (Math.log10(xr[1]) - Math.log10(xr[0])) * pw
    : (x) => L + ((x - xr[0]) / (xr[1] - xr[0] || 1)) * pw;
  const Y = (y) => T + (1 - (y - yr[0]) / (yr[1] - yr[0] || 1)) * ph;
  ctx.fillStyle = "#15171a"; ctx.fillRect(0, 0, w, h);
  ctx.strokeStyle = "#262a30"; ctx.fillStyle = "#8a919b"; ctx.font = "11px system-ui"; ctx.lineWidth = 1;
  const xs = [];
  if (logx) { for (let e = Math.floor(Math.log10(xr[0])); e <= Math.ceil(Math.log10(xr[1])); e++) if (10 ** e >= xr[0] && 10 ** e <= xr[1]) xs.push(10 ** e); }
  else { const st = niceStep(xr[1] - xr[0], Math.max(2, Math.floor(pw / 90))); for (let k = Math.ceil(xr[0] / st - 1e-9); k * st <= xr[1] + st * 1e-9; k++) xs.push(k * st); }
  ctx.textAlign = "center";
  for (const x of xs) { const px = X(x); ctx.beginPath(); ctx.moveTo(px, T); ctx.lineTo(px, T + ph); ctx.stroke(); ctx.fillText(fx(x), px, T + ph + 15); }
  const sty = niceStep(yr[1] - yr[0], Math.max(2, Math.floor(ph / 40)));
  ctx.textAlign = "right";
  for (let k = Math.ceil(yr[0] / sty - 1e-9); k * sty <= yr[1] + sty * 1e-9; k++) { const y = k * sty, py = Y(y); ctx.beginPath(); ctx.moveTo(L, py); ctx.lineTo(L + pw, py); ctx.stroke(); ctx.fillText(fy(y), L - 6, py + 4); }
  ctx.strokeStyle = "#39404a"; ctx.strokeRect(L + 0.5, T + 0.5, pw, ph);
  ctx.textAlign = "center"; ctx.fillText(xlabel, L + pw / 2, h - 4);
  ctx.save(); ctx.translate(12, T + ph / 2); ctx.rotate(-Math.PI / 2); ctx.fillText(ylabel, 0, 0); ctx.restore();
  return { X, Y, L, T, pw, ph };
}

function crossings(y, t0, dt, mid) {
  const out = [];
  for (let i = 1; i < y.length; i++) {
    const a = y[i - 1] - mid, b = y[i] - mid;
    if ((a < 0 && b >= 0) || (a >= 0 && b < 0)) out.push(t0 + (i - 1 + a / (a - b)) * dt);
  }
  return out;
}
function autoUI(cr) {
  if (cr.length < 3) return NaN;
  const d = [];
  for (let i = 1; i < cr.length; i++) d.push(cr[i] - cr[i - 1]);
  const sorted = d.slice().sort((p, q) => p - q);
  let ui = sorted[Math.floor(sorted.length * 0.1)];  // the shortest common spacing is one bit
  for (let it = 0; it < 3; it++) {  // refine: each spacing is a whole number of bits
    let num = 0, den = 0;
    for (const x of d) { const k = Math.round(x / ui); if (k >= 1 && k <= 20) { num += x; den += k; } }
    if (den) ui = num / den;
  }
  return ui;
}

function densityImage(ctx, grid, gw, gh, x, y, w, h, rgb) {
  let mx = 0;
  for (const c of grid) if (c > mx) mx = c;
  const img = ctx.createImageData(gw, gh), lm = Math.log1p(mx || 1);
  for (let i = 0; i < grid.length; i++) {
    if (!grid[i]) continue;
    const f = 0.45 + 0.55 * Math.sqrt(Math.log1p(grid[i]) / lm), j = i * 4;
    img.data[j] = rgb[0] * (0.35 + 0.65 * f) + 255 * f * f * 0.5;
    img.data[j + 1] = rgb[1] * (0.35 + 0.65 * f) + 255 * f * f * 0.5;
    img.data[j + 2] = rgb[2] * (0.35 + 0.65 * f) + 255 * f * f * 0.5;
    img.data[j + 3] = 90 + 165 * f;
  }
  const off = document.createElement("canvas");
  off.width = gw; off.height = gh; off.getContext("2d").putImageData(img, 0, 0);
  ctx.imageSmoothingEnabled = false; ctx.drawImage(off, x, y, w, h);
}
const hexRgb = (c) => [1, 3, 5].map((i) => parseInt(c.slice(i, i + 2), 16));

async function drawAnalysis() {
  if (!AN.on || AN.busy) { AN.again = AN.on; return; }
  AN.busy = true;
  try { await drawAnalysisNow(); } finally {
    AN.busy = false;
    if (AN.again) { AN.again = false; drawAnalysis(); }
  }
}

async function drawAnalysisNow() {
  refreshAnalysisControls();
  const cv = $("ancanvas"), [ctx, w, h] = layoutCanvas(cv), type = $("an-type").value;
  const stats = $("anstats");
  const msg = (m) => { ctx.fillStyle = "#15171a"; ctx.fillRect(0, 0, w, h); ctx.fillStyle = "#8a919b"; ctx.font = "13px system-ui"; ctx.textAlign = "center"; ctx.fillText(m, w / 2, h / 2); };
  if (!$("an-sig").value) { msg("Add a signal to the waveforms, or pick one above."); stats.textContent = ""; return; }
  if (type === "xy" && !$("an-minus").value) { msg("Pick a Y signal."); stats.textContent = ""; return; }
  const [t0, t1] = anSpan();
  if (!(t1 > t0)) { msg("The span is empty."); return; }
  if (type === "eye") return drawEye(ctx, w, h, stats);
  const n = type === "fft" ? 16384 : 8192;
  const d = await anData(n);
  if (!d || d.error) { msg(d ? d.error : "No data"); return; }
  const note = d.decimated ? " (from per-pixel min/max: zoom in for raw samples)" : "";
  const fv = (v) => fmtSI(v, d.unit, 3);
  if (type === "hist") {
    const bins = Math.max(4, Math.min(400, parseInt($("an-bins").value, 10) || 80));
    let lo = Infinity, hi = -Infinity, sum = 0, sq = 0;
    for (const v of d.y) { if (v < lo) lo = v; if (v > hi) hi = v; sum += v; sq += v * v; }
    if (hi - lo < 1e-15) { hi = lo + 1e-3; lo -= 1e-3; }
    const c = new Float64Array(bins);
    for (const v of d.y) c[Math.min(bins - 1, Math.floor(((v - lo) / (hi - lo)) * bins))]++;
    const tot = d.y.length, pct = Array.from(c, (x) => (100 * x) / tot), mx = Math.max(...pct);
    const f = plotFrame(ctx, w, h, [lo, hi], [0, mx * 1.08], fv, (y) => y.toFixed(y < 10 ? 1 : 0) + " %", `${d.label} (${d.unit})`, "share of time", false);
    ctx.fillStyle = d.color; ctx.globalAlpha = 0.85;
    pct.forEach((p, i) => { const xa = f.X(lo + (i / bins) * (hi - lo)), xb = f.X(lo + ((i + 1) / bins) * (hi - lo)); ctx.fillRect(xa, f.Y(p), Math.max(1, xb - xa - 1), f.Y(0) - f.Y(p)); });
    ctx.globalAlpha = 1;
    const mean = sum / tot, rms = Math.sqrt(sq / tot), sd = Math.sqrt(Math.max(0, sq / tot - mean * mean));
    stats.innerHTML = `${esc(d.label)}: min <b>${fv(lo)}</b> max <b>${fv(hi)}</b> mean <b>${fv(mean)}</b> rms <b>${fv(rms)}</b> std dev <b>${fv(sd)}</b> over <b>${fmtT(t1 - t0)}</b>${note}`;
  } else if (type === "fft") {
    const N = d.y.length, re = new Float64Array(N), im = new Float64Array(N);
    let wsum = 0, mean = 0;
    for (const v of d.y) mean += v / N;
    for (let i = 0; i < N; i++) { const wv = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / (N - 1)); wsum += wv; re[i] = (d.y[i] - mean) * wv; }
    fft(re, im);
    const fs = (N - 1) / (t1 - t0), df = fs / N, half = N / 2;
    const db = new Float64Array(half);
    for (let k = 1; k < half; k++) db[k] = 20 * Math.log10(Math.max(1e-15, (2 * Math.hypot(re[k], im[k])) / wsum));
    const logf = $("an-logf").checked, f0 = logf ? df : 0;
    let top = -Infinity; for (let k = 1; k < half; k++) top = Math.max(top, db[k]);
    const yr = [Math.floor((top - 100) / 10) * 10, Math.ceil((top + 5) / 10) * 10];
    const f = plotFrame(ctx, w, h, [f0, df * (half - 1)], yr, (x) => fmtSI(x, "Hz", 2), (y) => y.toFixed(0), "frequency", `dB${d.unit} (peak)`, logf);
    ctx.strokeStyle = d.color; ctx.lineWidth = 1.2; ctx.beginPath();
    for (let k = 1; k < half; k++) { const x = f.X(k * df), y = f.Y(Math.max(yr[0], db[k])); k === 1 ? ctx.moveTo(x, y) : ctx.lineTo(x, y); }
    ctx.stroke();
    let kp = 1; for (let k = 2; k < half; k++) if (db[k] > db[kp]) kp = k;
    stats.innerHTML = `${esc(d.label)}: strongest component <b>${fmtSI(kp * df, "Hz")}</b> at <b>${db[kp].toFixed(1)} dB${d.unit}</b>; DC <b>${fv(mean)}</b>; resolution <b>${fmtSI(df, "Hz")}</b>, Hann window, ${N} points over <b>${fmtT(t1 - t0)}</b>${note}`;
  } else if (type === "xy") {
    const xs = d.y, ys = d.yb;
    const rng = (a) => { let lo = Infinity, hi = -Infinity; for (const v of a) { if (v < lo) lo = v; if (v > hi) hi = v; } const p = (hi - lo || 1) * 0.05; return [lo - p, hi + p]; };
    const ylab = $("an-minus").value;
    const f = plotFrame(ctx, w, h, rng(xs), rng(ys), fv, fv, `${$("an-sig").value} (${d.unit})`, `${ylab}`, false);
    const gw = Math.max(1, Math.floor(f.pw)), gh = Math.max(1, Math.floor(f.ph)), grid = new Float32Array(gw * gh);
    const [x0, x1] = rng(xs), [y0, y1] = rng(ys);
    for (let i = 0; i < xs.length; i++) {
      const gx = Math.floor(((xs[i] - x0) / (x1 - x0)) * (gw - 1)), gy = Math.floor((1 - (ys[i] - y0) / (y1 - y0)) * (gh - 1));
      if (gx >= 0 && gy >= 0 && gx < gw && gy < gh) grid[gy * gw + gx]++;
    }
    densityImage(ctx, grid, gw, gh, f.L, f.T, f.pw, f.ph, hexRgb(d.color));
    stats.innerHTML = `${esc(ylab)} against ${esc($("an-sig").value)} over <b>${fmtT(t1 - t0)}</b>, brightness is time spent${note}`;
  }
}

async function drawEye(ctx, w, h, stats) {
  const [t0, t1] = anSpan();
  // resolution: about 600 points per bit, at most 4 M points
  const base = await anData(16384);
  if (!base || base.error) return;
  let lo = Infinity, hi = -Infinity;
  for (const v of base.y) { if (v < lo) lo = v; if (v > hi) hi = v; }
  const mid = (lo + hi) / 2, dt0 = (t1 - t0) / (base.y.length - 1);
  let ui = parseSI($("an-ui").value);
  if (!(ui > 0)) {
    ui = autoUI(crossings(base.y, t0, dt0, mid));
    if (ui > 0) $("an-ui").value = fmtSI(ui, "s", 4).replace(" ", "");
  }
  const fv = (v) => fmtSI(v, base.unit, 3);
  if (!(ui > 0) || (t1 - t0) / ui < 2) {
    ctx.fillStyle = "#15171a"; ctx.fillRect(0, 0, w, h); ctx.fillStyle = "#8a919b"; ctx.textAlign = "center";
    ctx.fillText("Not enough edges in this span to find the bit time. Enter a UI or widen the span.", w / 2, h / 2);
    stats.textContent = ""; return;
  }
  const n = Math.min(4e6, Math.max(base.y.length, Math.ceil(((t1 - t0) / ui) * 600)));
  const d = n > base.y.length ? await anData(n) : base, y = d.y, dt = (t1 - t0) / (y.length - 1);
  const cr = crossings(y, t0, dt, mid);
  // phase: put the crossings at 0.5 and 1.5 UI, so the eye opens around 1 UI
  let sx = 0, sy = 0;
  for (const c of cr) { const a = 2 * Math.PI * (c / ui); sx += Math.cos(a); sy += Math.sin(a); }
  const phase = (Math.atan2(sy, sx) / (2 * Math.PI)) * ui;
  const pad = (hi - lo) * 0.08;
  const f = plotFrame(ctx, w, h, [0, 2], [lo - pad, hi + pad], (x) => x.toFixed(1), fv, "time (UI)", `${d.label} (${d.unit})`, false);
  const gw = Math.max(1, Math.floor(f.pw)), gh = Math.max(1, Math.floor(f.ph)), grid = new Float32Array(gw * gh);
  const gy = (v) => Math.round((1 - (v - (lo - pad)) / (hi - lo + 2 * pad)) * (gh - 1));
  let pu = -1, pyy = 0;
  for (let i = 0; i < y.length; i++) {
    let u = ((t0 + i * dt - phase) / ui + 0.5) % 2; if (u < 0) u += 2;
    const gx = Math.min(gw - 1, Math.floor((u / 2) * gw)), yy = gy(y[i]);
    if (pu >= 0 && gx >= pu && gx - pu <= 2) {  // join to the previous point with a vertical run
      const a = Math.min(pyy, yy), b = Math.max(pyy, yy);
      for (let r = a - 1; r <= b + 1; r++) if (r >= 0 && r < gh) grid[r * gw + gx]++;
    } else for (let r = yy - 1; r <= yy + 1; r++) if (r >= 0 && r < gh) grid[r * gw + gx]++;
    pu = gx; pyy = yy;
  }
  densityImage(ctx, grid, gw, gh, f.L, f.T, f.pw, f.ph, hexRgb(d.color));
  ctx.strokeStyle = "#8a919b"; ctx.setLineDash([3, 4]); ctx.beginPath(); ctx.moveTo(f.L, f.Y(mid)); ctx.lineTo(f.L + f.pw, f.Y(mid)); ctx.stroke(); ctx.setLineDash([]);
  // measurements: eye height at the centre (1 UI), eye width at the threshold
  const up = [], dn = [], left = [], right = [];
  for (let i = 0; i < y.length; i++) {
    let u = ((t0 + i * dt - phase) / ui + 0.5) % 2; if (u < 0) u += 2;
    if (Math.abs(u - 1) < 0.05) (y[i] >= mid ? up : dn).push(y[i]);
  }
  for (const c of cr) { let u = ((c - phase) / ui + 0.5) % 2; if (u < 0) u += 2; (u < 1 ? left : right).push(u); }
  const eh = up.length && dn.length ? Math.min(...up) - Math.max(...dn) : NaN;
  const ew = left.length && right.length ? Math.min(...right) - Math.max(...left) : NaN;
  const nUI = Math.floor((t1 - t0) / ui);
  stats.innerHTML = `${esc(d.label)}: UI <b>${fmtSI(ui, "s", 4)}</b> (${fmtSI(1 / ui, "Bd", 4)}), <b>${nUI}</b> bits, <b>${cr.length}</b> crossings of <b>${fv(mid)}</b>; ` +
    `eye height at centre <b>${isFinite(eh) ? fv(eh) : "–"}</b>, eye width <b>${isFinite(ew) ? ew.toFixed(3) + " UI (" + fmtT(ew * ui) + ")" : "–"}</b>` +
    (d.decimated ? " (from per-pixel min/max: zoom in for raw samples)" : "");
}

function fft(re, im) {  // in place, radix 2
  const n = re.length;
  for (let i = 1, j = 0; i < n; i++) {
    let bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) { [re[i], re[j]] = [re[j], re[i]]; [im[i], im[j]] = [im[j], im[i]]; }
  }
  for (let len = 2; len <= n; len <<= 1) {
    const a = (-2 * Math.PI) / len, wr = Math.cos(a), wi = Math.sin(a);
    for (let i = 0; i < n; i += len) {
      let cr = 1, ci = 0;
      for (let k = 0; k < len / 2; k++) {
        const ur = re[i + k], ui = im[i + k];
        const vr = re[i + k + len / 2] * cr - im[i + k + len / 2] * ci, vi = re[i + k + len / 2] * ci + im[i + k + len / 2] * cr;
        re[i + k] = ur + vr; im[i + k] = ui + vi; re[i + k + len / 2] = ur - vr; im[i + k + len / 2] = ui - vi;
        const nr = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = nr;
      }
    }
  }
}

// ---------------------------------------------------------------------------------- layout
function layoutOf(boardNet) { return S.board && S.board.layout && S.board.layout.nets ? S.board.layout.nets[boardNet] : null; }
function boardNetsOf(simNetName) { return Object.keys(S.board.board_to_sim || {}).filter((b) => S.board.board_to_sim[b] === simNetName); }
function mm(v) { return v === null || v === undefined ? "–" : v.toFixed(2); }

function drawLayout() {
  const box = $("laywrap");
  const L = S.board && S.board.layout;
  if (!L || !L.nets) { box.innerHTML = "<p>No PCB file loaded.</p>"; return; }
  const copper = S.board.copper || [];
  const selSim = S.rows.map((r) => r.net);
  const selBoard = new Set(selSim.flatMap((n) => boardNetsOf(n)));
  const routed = Object.keys(L.nets).filter((n) => L.nets[n].routed > 0);
  const order = [...routed.filter((n) => selBoard.has(n)), ...routed.filter((n) => !selBoard.has(n)).sort((a, b) => L.nets[b].routed - L.nets[a].routed)];
  const link = (b) => { const sn = simNet(b); return sn === undefined ? esc(b) : `<span class="netlink" data-net="${esc(sn)}">${esc(b)}</span>`; };
  let h = "";
  if (L.pairs && L.pairs.length) {
    h += "<h3>Differential pairs</h3><table><tr><th>Pair</th><th>P routed</th><th>N routed</th><th>Routed skew</th><th>Pin-to-pin skew</th></tr>";
    for (const p of L.pairs) {
      const sel = selBoard.has(p.p) || selBoard.has(p.n) ? " class=sel" : "";
      const warn = p.path_skew !== null && Math.abs(p.path_skew - p.routed_skew) > 0.1 ? " class=warn" : "";
      h += `<tr${sel}><td>${esc(p.name)}</td><td>${mm(L.nets[p.p].routed)}</td><td>${mm(L.nets[p.n].routed)}</td><td>${p.routed_skew >= 0 ? "+" : ""}${mm(p.routed_skew)}</td><td${warn}>${p.path_skew === null ? "–" : (p.path_skew >= 0 ? "+" : "") + mm(p.path_skew)}</td></tr>`;
    }
    h += "</table><div class=muted>Pin-to-pin skew compares the longest pin-to-pin path of each leg; it leaves out branches and copper inside pads and vias.</div>";
  }
  const picked = order.filter((n) => selBoard.has(n));
  for (const n of picked) {
    const e = L.nets[n];
    if (!e.pins.length) continue;
    h += `<h3>${link(n)}: pin to pin</h3><table><tr><th>From</th><th>To</th><th>Length</th></tr>`;
    for (const [a, b, d] of e.pins) h += `<tr><td>${esc(a)}</td><td>${esc(b)}</td><td>${mm(d)}</td></tr>`;
    h += "</table>";
  }
  h += `<h3>Nets by routed length</h3><table><tr><th>Net</th><th>Routed</th>${copper.map((c) => `<th>${esc(c)}</th>`).join("")}<th>Vias</th><th>Pads</th><th>Longest pin to pin</th></tr>`;
  for (const n of order) {
    const e = L.nets[n];
    const sel = selBoard.has(n) ? " class=sel" : "";
    h += `<tr${sel}><td>${link(n)}</td><td>${mm(e.routed)}</td>${copper.map((c) => `<td>${e.by_layer[c] ? mm(e.by_layer[c]) : ""}</td>`).join("")}<td>${e.vias}</td><td>${e.pads}</td><td>${e.pins.length ? mm(e.pins[0][2]) : ""}</td></tr>`;
  }
  h += "</table>";
  box.innerHTML = h;
  for (const el of box.querySelectorAll(".netlink")) el.onclick = () => addRow(el.dataset.net).then(drawLayout);
}

function setupAnalysis() {
  let tab = "waves";
  const show = (which) => {
    tab = which; AN.on = which === "an";
    for (const [t, pane] of [["waves", "wavepane"], ["an", "anpane"], ["lay", "laypane"]]) {
      $("tab-" + t).classList.toggle("on", t === which); $(pane).hidden = t !== which;
    }
    if (which === "an") drawAnalysis(); else if (which === "lay") drawLayout(); else drawWaves();
  };
  S.layoutShown = () => tab === "lay";
  $("tab-waves").onclick = () => show("waves");
  $("tab-an").onclick = () => show("an");
  $("tab-lay").onclick = () => show("lay");
  for (const id of ["an-type", "an-sig", "an-minus", "an-span", "an-logf"]) $(id).onchange = () => drawAnalysis();
  $("an-sig").addEventListener("change", () => { $("an-ui").value = ""; });
  $("an-minus").addEventListener("change", () => { $("an-ui").value = ""; });
  $("an-ui").onchange = () => drawAnalysis();
  $("an-bins").onchange = () => drawAnalysis();
  $("an-auto").onclick = () => { $("an-ui").value = ""; drawAnalysis(); };
  refreshAnalysisControls();
}

// ---------------------------------------------------------------------------------- start
let playing = null;
function togglePlay() {
  if (playing) { cancelAnimationFrame(playing); playing = null; $("play").classList.remove("on"); return; }
  $("play").classList.add("on");
  if (!S.vcolor && !S.rmode) setBoardMode(S.rows.length ? "voltsel" : "volt");
  const span = S.t1 - S.t0, t0 = performance.now(), dur = 8000;
  let busy = false;
  const tick = async (now) => {
    const f = ((now - t0) % dur) / dur;
    S.cursorA = S.t0 + f * span;
    drawWaves(); drawSnap();
    if (!busy && S.board) { busy = true; await boardFollow(); busy = false; }
    if (playing) playing = requestAnimationFrame(tick);
  };
  playing = requestAnimationFrame(tick);
}

// Load (or reload) whatever the server is showing. keep: rows to bring back, by net name.
const RF_OFF = -200;  // dBm: a row that never rises above this carried nothing
function boardOnly() { return !!(S.info && S.info.meta && S.info.meta.board_only); }
async function openData(keep = []) {
  S.info = await api("/api/info");
  document.body.classList.toggle("boardonly", boardOnly());
  S.full = [S.info.t0, S.info.t1];
  S.t0 = S.full[0]; S.t1 = S.full[1];
  S.rows = []; S.sel = -1; S.cursorA = null; S.cursorB = null; S.values = null; S.colorIdx = 0;
  AN.cache.clear();
  document.title = S.info.empty ? "Quirket" : `Quirket: ${S.info.title}`;
  $("title").textContent = S.info.title || "Quirket";
  if (S.info.source) $("proj").value = S.info.source;
  updateRange();
  renderNetList();
  if (S.info.has_pcb) await initBoard();
  else { S.board = null; $("board").hidden = true; }
  const gone = S.info.pcb_missing || [];
  $("nopcb").hidden = !gone.length;
  $("nopcb").textContent = gone.length ? `Board not shown: no PCB file at ${gone.join(", ")}. Run again here, or open the run inside its project folder.` : "";
  $("split-board").classList.toggle("off", $("board").hidden);
  $("rfsnap").hidden = !S.info.rf;
  $("bmode-rf").hidden = !S.info.rf;
  $("split-rf").classList.toggle("off", !S.info.rf);
  if (S.info.rf) setupSnapControls();
  const view = (S.info.meta && S.info.meta.view) || {};
  const chosen = keep.length > 0 || !!view.nets || new URLSearchParams(location.search).has("nets");
  if (!keep.length && view.nets) keep = view.nets.map((net) => ({ net }));
  if (!keep.length && S.info.rf) keep = S.info.nets.filter((n) => n.kind === "rf" && n.vmax > RF_OFF && n.pins.some((p) => S.info.rf.ports.includes(p.split(".")[0])))
    .sort((p, q) => q.vmax - p.vmax).slice(0, 6).map((n) => ({ net: n.name }));
  if (!chosen) {
    const seen = (n) => n.board || !S.info.has_pcb;  // without a PCB every net counts
    // show what happens in the run, not an empty plot
    const moving = S.info.nets.filter((n) => n.kind === "analog" && seen(n) && n.vmax - n.vmin > 0.01)
      .sort((p, q) => (q.vmax - q.vmin) - (p.vmax - p.vmin)).slice(0, 6)
      .concat(S.info.nets.filter((n) => n.kind === "digital" && seen(n) && n.changes > 1).slice(0, 4), S.info.nets.filter((n) => n.kind === "series" && n.unit === "Hz" && n.vmax > n.vmin).slice(0, 2));  // 1: its first level
    keep = keep.concat(moving.map((n) => ({ net: n.name })));
  }
  if (typeof view.a === "number") S.cursorA = view.a;
  if (view.board && S.board) setBoardMode(view.board);
  else if (S.info.rf && S.board && !chosen) setBoardMode("rf");
  for (const k of keep) {
    if (!netEntry(k.net) && !(S.info.rf && S.info.rf.base[k.net]) && !(k.net.startsWith("i:") && S.info.currents.includes(k.net.slice(2)))) continue;
    await addRow(k.net);
    const r = S.rows.find((q) => q.net === k.net);
    if (r && k.color) { r.color = k.color; r.h = k.h; }
  }
  if (S.vcolor) await loadValues();
  showEmpty();
  relayout();
  drawSnap();
}

// ------------------------------------------------------------------------ RF snapshot pane
// S-parameters of the RF network in the state it is in at cursor A (one snapshot per state,
// computed when the run was saved). Ports are the run's RF sources and loads.
const SNAP = { data: null, t: null, busy: false, again: false, show: new Set() };
function setupSnapControls() {
  const box = $("snapsel"); box.textContent = "";
  const P = S.info.rf.ports, n = P.length;
  const prev = SNAP.show.size ? SNAP.show : null;
  SNAP.show = new Set();
  for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) {
    const id = `S${i + 1}${j + 1}`;
    const on = prev ? prev.has(id) : j === 0;  // default: everything seen from port 1
    if (on) SNAP.show.add(id);
    const lab = document.createElement("label"); lab.className = "tog";
    lab.title = i === j ? `match at ${P[i]}` : `${P[j]} to ${P[i]}`;
    const cb = document.createElement("input"); cb.type = "checkbox"; cb.checked = on;
    cb.onchange = () => { if (cb.checked) SNAP.show.add(id); else SNAP.show.delete(id); drawSnapNow(); };
    lab.append(cb, ` ${id}`);
    box.append(lab);
  }
  $("snapdeg").onchange = () => drawSnapNow();
}
async function drawSnap() {
  if (!S.info || !S.info.rf || $("rfsnap").hidden) return;
  if (SNAP.busy) { SNAP.again = true; return; }
  SNAP.busy = true;
  try {
    const t = S.cursorA !== null ? S.cursorA : S.full[0];
    if (!SNAP.data || SNAP.t !== t) { SNAP.data = await api(`/api/snap?t=${t}`); SNAP.t = t; }
    drawSnapNow();
  } finally {
    SNAP.busy = false;
    if (SNAP.again) { SNAP.again = false; drawSnap(); }
  }
}
function drawSnapNow() {
  const d = SNAP.data, cv = $("snapcanvas");
  if (!d || d.error) return;
  const [ctx, w, h] = layoutCanvas(cv, $("snapwrap").clientHeight);
  ctx.clearRect(0, 0, w, h);
  const deg = $("snapdeg").checked, src = deg ? d.deg : d.db;
  const L = 52, R = 12, T = 14, B = 30, pw = w - L - R, ph = h - T - B;
  const f0 = d.f[0], f1 = d.f[d.f.length - 1];
  const ids = [...SNAP.show].sort();
  let lo = Infinity, hi = -Infinity;
  for (const id of ids) { const ys = src[+id[1] - 1][+id[2] - 1]; for (const y of ys) { if (y < lo) lo = y; if (y > hi) hi = y; } }
  if (deg) { lo = -180; hi = 180; } else { lo = Math.max(lo, hi - 80); lo = Math.floor(lo / 10) * 10; hi = Math.ceil(hi / 10) * 10 + (hi % 10 === 0 ? 5 : 0); }
  if (!(hi > lo)) { lo = -1; hi = 1; }
  const X = (f) => L + (f - f0) / (f1 - f0) * pw, Y = (y) => T + (hi - y) / (hi - lo) * ph;
  ctx.font = "11px system-ui, sans-serif"; ctx.fillStyle = "#9aa4b2"; ctx.strokeStyle = "#2a3340"; ctx.lineWidth = 1;
  const fs = niceStep((f1 - f0) / 1e9, 6);
  for (let g = Math.ceil(f0 / 1e9 / fs) * fs; g <= f1 / 1e9 + 1e-9; g += fs) {
    const x = X(g * 1e9); ctx.beginPath(); ctx.moveTo(x, T); ctx.lineTo(x, T + ph); ctx.stroke();
    ctx.textAlign = "center"; ctx.fillText(g.toFixed(fs < 0.1 ? 2 : fs < 1 ? 1 : 0), x, T + ph + 14);
  }
  ctx.fillText("GHz", L + pw / 2, T + ph + 27);
  const ys = niceStep(hi - lo, 6);
  for (let g = Math.ceil(lo / ys) * ys; g <= hi + 1e-9; g += ys) {
    const y = Y(g); ctx.beginPath(); ctx.moveTo(L, y); ctx.lineTo(L + pw, y); ctx.stroke();
    ctx.textAlign = "right"; ctx.fillText(String(Math.round(g * 10) / 10), L - 6, y + 4);
  }
  ctx.save(); ctx.translate(12, T + ph / 2); ctx.rotate(-Math.PI / 2); ctx.textAlign = "center";
  ctx.fillText(deg ? "degrees" : "dB", 0, 0); ctx.restore();
  const carriers = d.carriers || [d.fc];
  carriers.forEach((fc, k) => {  // carriers (test tones)
    const xc = X(fc);
    ctx.strokeStyle = "#f2c94c"; ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(xc, T); ctx.lineTo(xc, T + ph); ctx.stroke(); ctx.setLineDash([]);
    ctx.fillStyle = "#f2c94c"; ctx.textAlign = "left";
    ctx.fillText(carriers.length > 1 ? `${(fc / 1e9).toFixed(3)} GHz` : `carrier ${(fc / 1e9).toFixed(3)} GHz`, xc + 4, T + 10 + 12 * (k % 2));
  });
  ctx.save(); ctx.beginPath(); ctx.rect(L, T, pw, ph); ctx.clip();
  const leg = [];
  ids.forEach((id, k) => {
    const yv = src[+id[1] - 1][+id[2] - 1], col = PALETTE[k % PALETTE.length];
    ctx.strokeStyle = col; ctx.lineWidth = 1.6; ctx.beginPath();
    yv.forEach((y, m) => { const x = X(d.f[m]), yy = Y(y); if (m) ctx.lineTo(x, yy); else ctx.moveTo(x, yy); });
    ctx.stroke();
    const at = (fc) => { let m = 0; while (m + 1 < d.f.length && d.f[m + 1] <= fc) m++; const f = (fc - d.f[m]) / ((d.f[m + 1] || d.f[m]) - d.f[m] || 1); return yv[m] + f * ((yv[m + 1] ?? yv[m]) - yv[m]); };
    leg.push(`<span style="color:${col}">${id}</span> ` + carriers.map((fc) => at(fc).toFixed(2)).join(" / ") + (deg ? "°" : " dB"));
  });
  ctx.restore();
  $("snapinfo").innerHTML = `At ${fmtT(d.t)} (RF state ${d.state + 1} of ${S.info.rf.states}). Ports: `
    + d.ports.map((p, i) => `${i + 1} ${esc(p)}`).join(", ") + `<br>At ${carriers.length > 1 ? "the carriers (" + carriers.map((fc) => (fc / 1e9).toFixed(3)).join(" / ") + " GHz)" : "the carrier"}: ${leg.join(" &nbsp; ")}`;
}

function showEmpty() {
  let el = $("empty");
  if (!S.info.empty) { if (el) el.remove(); return; }
  if (!el) { el = document.createElement("div"); el.id = "empty"; $("wavewrap").append(el); }
  el.textContent = STATIC_PAGE ? "This page has no run in it."
    : "Nothing open yet. Type a project folder (with a quirket.toml) or a .qres file above and press Open.";
}

// ------------------------------------------------------------------------- project loading
const STATIC_PAGE = !!window.__QUIRKET_STATIC;
function recentList() { return store.get("recent", []); }
function rememberRecent(path) {
  const r = [path, ...recentList().filter((x) => x !== path)].slice(0, 12);
  store.set("recent", r);
  const dl = $("recent"); dl.textContent = "";
  for (const x of r) { const o = document.createElement("option"); o.value = x; dl.append(o); }
}
function projStatus(text, err) {
  const el = $("projstatus");
  el.textContent = text; el.className = err ? "err" : ""; el.title = text;
}
async function openProject(path) {
  path = path.trim();
  if (!path) return;
  const keep = S.rows.map((r) => ({ net: r.net, color: r.color, h: r.h }));
  let st;
  try {
    st = await fetch("/api/load", { method: "POST", headers: { "Content-Type": "application/json", "X-Quirket": "1" },
      body: JSON.stringify({ path }) }).then((r) => r.json());
  } catch (e) { return projStatus(`Could not reach the viewer: ${e}`, true); }
  if (st.error) return projStatus(st.error, true);
  rememberRecent(path);
  $("projopen").disabled = $("projrerun").disabled = true;
  const v0 = st.version;
  for (;;) {
    await new Promise((res) => setTimeout(res, 700));
    st = await api("/api/status");
    if (st.state === "running") { projStatus(`${st.message}… ${st.elapsed} s`); continue; }
    break;
  }
  $("projopen").disabled = $("projrerun").disabled = false;
  if (st.state === "error" && st.trust) {
    const t = st.trust;
    if (window.confirm(`This project has its own Python (${t.what}). Python can do anything you can on this computer.

${t.folder}

Trust this folder? You will be asked once.`)) {
      const r = await fetch("/api/app/trust", { method: "POST", headers: { "Content-Type": "application/json", "X-Quirket": "1" }, body: JSON.stringify({ folder: t.folder }) }).then((x) => x.json());
      if (!r.error) return openProject(path);
      return projStatus(r.error, true);
    }
  }
  if (st.state === "error") return projStatus(st.message, true);
  if (st.version !== v0) { projStatus(""); await openData(keep); }
}
// ------------------------------------------------------------------------- folder browser
// Lists folders on this computer through the local server (the browser alone cannot give a
// page real file paths). Projects (folders with a quirket.toml) and .qres results open.
const BR = { path: "" };
async function browseTo(path) {
  let d;
  try {
    d = await fetch(`/api/ls?path=${encodeURIComponent(path || "")}`, { headers: { "X-Quirket": "1" } }).then((r) => r.json());
  } catch (e) { $("br-msg").textContent = `Could not list folders: ${e}`; return; }
  if (d.error) { $("br-msg").textContent = d.error; return; }
  BR.path = d.path; store.set("browse", d.path);
  $("br-path").textContent = d.path; $("br-path").title = d.path;
  $("br-up").disabled = !d.parent; $("br-up").onclick = () => browseTo(d.parent);
  $("br-home").onclick = () => browseTo(d.home);
  const dr = $("br-drives"); dr.textContent = "";
  for (const x of d.drives) { const b = document.createElement("button"); b.type = "button"; b.textContent = x.slice(0, 2); b.onclick = () => browseTo(x); dr.append(b); }
  $("br-openhere").hidden = !d.is_project;
  $("br-openhere").onclick = () => browseOpen(d.path);
  $("br-msg").textContent = d.is_project ? "This folder is a project." : "Folders with a quirket.toml are projects. Double-click to open.";
  const ul = $("br-list"); ul.textContent = "";
  const ICON = { dir: "▸", project: "◆", kicad: "▸", qres: "≈", toml: "⚙", kicad_pro: "▦" };
  const TAG = { project: "project", kicad: "KiCad", qres: "result", toml: "settings", kicad_pro: "KiCad project" };
  if (!d.items.length) { const li = document.createElement("li"); li.textContent = "(empty)"; li.style.color = "var(--muted)"; ul.append(li); }
  for (const it of d.items) {
    const li = document.createElement("li");
    li.className = it.kind; li.tabIndex = 0;
    const ic = document.createElement("span"); ic.className = "ic"; ic.textContent = ICON[it.kind] || "·";
    const nm = document.createElement("span"); nm.textContent = it.name;
    li.append(ic, nm);
    if (TAG[it.kind]) { const tg = document.createElement("span"); tg.className = "tag"; tg.textContent = TAG[it.kind]; li.append(tg); }
    const isDir = it.kind === "dir" || it.kind === "project" || it.kind === "kicad";
    const openable = it.kind === "project" || it.kind === "qres" || it.kind === "toml" || it.kind === "kicad_pro";
    li.onclick = () => (isDir ? browseTo(it.path) : browseOpen(it.path));
    li.ondblclick = () => { if (openable) browseOpen(it.path); };
    li.onkeydown = (e) => { if (e.key === "Enter") li.onclick(); };
    if (it.kind === "project") li.title = "Click to look inside, double-click to open";
    ul.append(li);
  }
}
function browseOpen(path) {
  $("browse").close();
  $("proj").value = path;
  openProject(path);
}
function setupBrowse() {
  $("projbrowse").onclick = () => {
    $("browse").showModal();
    browseTo($("proj").value.trim() || store.get("browse", ""));
  };
  $("br-close").onclick = () => $("browse").close();
}

function setupProject() {
  const form = $("projform");
  if (STATIC_PAGE) {
    form.classList.add("static");
    for (const id of ["proj", "projopen", "projrerun", "projbrowse"]) $(id).disabled = true;
    $("proj").placeholder = "Saved page: open projects in the app (quirket view)";
    form.title = "This is a saved page with one run in it. To open or run other projects, start the app with: quirket view";
    return;
  }
  rememberRecent(recentList()[0] || "");
  form.onsubmit = (e) => { e.preventDefault(); openProject($("proj").value); };
  setupBrowse();
  $("projrerun").onclick = () => openProject($("proj").value);
}

async function main() {
  $("search").oninput = renderNetList;
  $("fit").onclick = fitTime;
  $("bmode").onchange = (e) => setBoardMode(e.target.value);
  $("play").onclick = togglePlay;
  S.open = new Set(store.get("open", []));
  S.labelOff = store.get("labels", {});
  setupWaveEvents();
  setupOverviewEvents();
  setupAnalysis();
  setupProject();
  window.addEventListener("resize", () => { relayout(); refetch(); });
  await openData();
  setupSplitters();
  window.__quirket = { S, addRow, drawWaves, drawBoard, toScreen, fitTime, setTime, drawAnalysis, AN, openData, openProject };
  const params = new URLSearchParams(location.search);
  for (const n of (params.get("nets") || "").split(",").filter(Boolean)) await addRow(n);
  if (params.has("a")) S.cursorA = parseFloat(params.get("a"));
  if (params.has("vcolor")) setBoardMode({ sel: "voltsel", rf: "rf" }[params.get("vcolor")] || "volt");
  if (params.has("only")) { S.onlySel = true; $("onlysel").checked = true; drawBoard(); }
  if (params.has("bmode") && S.board) setBoardMode(params.get("bmode"));
  if (params.has("focus") && S.board) requestAnimationFrame(() => requestAnimationFrame(() => focusPart(params.get("focus"))));
  drawWaves();
}

main();

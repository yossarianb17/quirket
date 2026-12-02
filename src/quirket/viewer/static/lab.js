/* Quirket app (M7): Import, Parts, System, Tests, Results.
   Everything here reads /api/app/model and changes the project through /api/app/* actions,
   which write the project's own files (quirket.toml, blocks/*.py). */
"use strict";

const H = {"X-Quirket": "1"};
async function api(path, body){
  const opt = body === undefined ? {headers: H} :
    {method: "POST", headers: {...H, "Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch("/api/app/" + path, opt);
  const j = await r.json();
  if (j && j.error) throw new Error(j.error);
  if (j && j.history) setHistory(j.history);
  return j;
}
/* undo and redo of edits made in the app (the server keeps the files' contents before and after) */
let HIST = {undo: null, redo: null};
function setHistory(h){
  HIST = h;
  const u = $("undo"), r = $("redo");
  u.disabled = !h.undo; r.disabled = !h.redo;
  u.title = h.undo ? `Undo: ${h.undo} (Ctrl+Z)` : "Nothing to undo";
  r.title = h.redo ? `Redo: ${h.redo} (Ctrl+Shift+Z)` : "Nothing to redo";
  u.textContent = h.undo ? `↶ Undo ${h.undo.length > 28 ? h.undo.slice(0, 27) + "…" : h.undo}` : "↶ Undo";
}
async function undoRedo(which){
  if (!HIST[which]) return;
  try { const r = await api(which, {}); setHistory(r); toast(`${which === "undo" ? "Undid" : "Redid"}: ${r.label}`, true); await reload(); }
  catch (e) { toast(e.message); }
}
/* a path as the user thinks of it: ".." folded away, and relative to the workspace when inside it */
const fmtHz = f => f >= 1e9 ? `${+(f / 1e9).toPrecision(4)} GHz` : f >= 1e6 ? `${+(f / 1e6).toPrecision(4)} MHz` : f >= 1e3 ? `${+(f / 1e3).toPrecision(4)} kHz` : `${+f.toPrecision(4)} Hz`;
function shortPath(p){
  if (!p) return "";
  const norm = x => { const out = []; for (const seg of String(x).replace(/\\/g, "/").split("/")){ if (seg === "..") out.pop(); else if (seg !== ".") out.push(seg); } return out.join("/"); };
  const full = norm(p), root = M && M.root ? norm(M.root) : "";
  if (root && full.startsWith(root + "/")) return full.slice(root.length + 1);
  if (root){ const a = root.split("/"), b = full.split("/"); let k = 0; while (k < a.length && a[k] === b[k]) k++;
    if (k > 1 && a.length - k <= 2) return "../".repeat(a.length - k) + b.slice(k).join("/"); }
  return full;
}
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const $ = id => document.getElementById(id);
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const nat = (a, b) => String(a).localeCompare(String(b), undefined, {numeric: true});
function toast(msg, ok){
  const t = $("toast"); t.textContent = msg; t.className = ok ? "ok" : ""; t.hidden = false;
  clearTimeout(toast.h); toast.h = setTimeout(() => t.hidden = true, ok ? 2500 : 9000);
}
function fmt(v){
  if (typeof v !== "number") return esc(v);
  const a = Math.abs(v); if (a === 0) return "0";
  for (const [m, s] of [[1e9,"G"],[1e6,"M"],[1e3,"k"],[1,""],[1e-3,"m"],[1e-6,"µ"],[1e-9,"n"],[1e-12,"p"]])
    if (a >= m * 0.9999) return (+(v / m).toPrecision(4)) + " " + s;
  return v.toExponential(3);
}

const KIND = {library: "Library part", passive: "Built-in passive", project: "Project block",
  fixture: "Fixture", port: "Board port", covered: "In another part's model", needs: "Needs a block", skipped: "Not simulated"};
const KDESC = {
  library: "Matched in Quirket's part library; its parameters cite a datasheet revision.",
  passive: "Filled in from the schematic value.",
  project: "Given a block from this project's own files (the [blocks] table).",
  fixture: "A part that quirket.toml replaces with a fixture (for example a header the Mega plugs into).",
  port: "A connector: link it to a port on another board, directly or through a cable.",
  needs: "No model found. Write or import a block, pick a library part or an S-parameter file, or leave it out on purpose; until then it is left out of the simulation.",
  covered: "Already inside another part's model (for example an S-parameter file measured on an eval board with this part on it). Across ground or a supply it is left out; in series its two nets become one node.",
  skipped: "Left out on purpose (excluded in KiCad, mechanical, a crystal the IC model covers, or left out in this project)."};
const col = k => `var(--k-${k})`;
const chip = k => `<span class="chip" style="color:${col(k)};border-color:${col(k)}">${esc(KIND[k] || k)}</span>`;
const isRail = n => !n || /^(GND|AGND|DGND|PGND|0|VCC|VDD|VEE|VSS|VBUS)$/i.test(n) || /^[+-]/.test(n) || n.startsWith("unconnected");

let M = null;                // the model
let tab = "Import", level = {k: "system"}, sel = null, vb = null, arrange = "pcb", pfilter = "all", pboard = "all";
let lastClick = {}, editors = [];

const STEPS = ["Import", "Parts", "System", "Tests", "Results"];
function board(name){ return M.boards.find(b => b.name === name); }
function part(b, ref){ return board(b)?.parts.find(p => p.ref === ref); }

async function reload(){
  try { M = await api("model"); }
  catch (e) { M = {kind: "error", boards: [], links: [], classes: {}, error: e.message}; }
  vb = null;  // boards may have moved (a new link changes the columns): fit again
  await loadRuns();
  $("pname").textContent = M.kind === "none" ? "no project open" : `${M.name || ""}${M.kind === "system" ? " (system)" : ""}`;
  $("pname").title = M.path || "";
  if (M.kind === "project" && level.k === "system") level = {k: "board", b: M.boards[0]?.name};
  if (level.b && !board(level.b)) level = {k: "system"};
  render();
}

/* ================================================================ layout helpers */
/* Every board, KiCad or Python, is a list of components of one shape (model.py): each has a
   type (what it is: switch, filter, line, IC...), a kind (how it is modelled) and maybe a PCB or
   schematic position. Type sets the size, the tint and the "By type" groups; kind sets the outline. */
const TSIZE = {switch: [100, 64], amplifier: [76, 48], filter: [78, 42], line: [46, 20], source: [60, 32],
  load: [60, 32], module: [120, 80], mechanical: [30, 20], resistor: [38, 22], capacitor: [34, 22],
  inductor: [38, 22], diode: [38, 22], transistor: [44, 34], crystal: [44, 28], other: [80, 36], unknown: [60, 32]};
function partSize(p){
  const n = Object.keys(p.pins || {}).length;
  if (p.type === "ic") return [Math.min(130, 64 + n), Math.min(170, Math.max(44, n * 5))];
  if (p.type === "connector") return [56, Math.min(200, Math.max(34, n * 6))];
  return TSIZE[p.type] || TSIZE.other;
}
const tcol = t => `var(--t-${t}, var(--t-other))`;
const typeLabel = t => (M.types || []).find(x => x.id === t)?.label || t;
let foldLines = true, showPcb = true, pcbSide = "both";  // pcbSide: top / bottom / both
const PCBS = {};  // board name -> its PCB drawing (/api/app/pcb), fetched when first shown
async function loadPcb(name){
  if (PCBS[name]) return;
  PCBS[name] = "loading";
  try { PCBS[name] = await api("pcb?board=" + encodeURIComponent(name)); } catch (e) { PCBS[name] = {error: e.message}; }
  vb = null; render();
}
const LAYER_COL = {"F.Cu": "#c8553d", "B.Cu": "#3d7cc8"};
/* the board itself behind the blocks: zones, tracks, pads, outline, in board mm (inner layers dim) */
function pcbArt(d, xf){
  if (!d || !d.copper) return "";
  // the side being looked at is drawn last (on top); seen from below, the board is mirrored
  const lc = l => LAYER_COL[l] || "#8a7a3c", order = xf.mir ? [...d.copper] : [...d.copper].reverse();
  let s = `<g transform="translate(${xf.tx} ${xf.ty}) scale(${xf.sx} ${xf.S})" opacity="0.5" style="pointer-events:none">`;
  for (const l of order){
    for (const z of d.zones) if (z.l === l) for (const poly of z.polys)
      s += `<polygon points="${poly.map(p => p.join(",")).join(" ")}" fill="${lc(l)}" opacity="${l === (xf.mir ? "B.Cu" : "F.Cu") ? 0.22 : 0.1}"/>`;
    for (const t of d.tracks) if (t.l === l){ const p = t.p;
      s += p.length > 4 ? `<path d="M${p[0]} ${p[1]}Q${2 * p[4] - (p[0] + p[2]) / 2} ${2 * p[5] - (p[1] + p[3]) / 2} ${p[2]} ${p[3]}" fill="none" stroke="${lc(l)}" stroke-width="${t.w}" stroke-linecap="round"/>`
        : `<line x1="${p[0]}" y1="${p[1]}" x2="${p[2]}" y2="${p[3]}" stroke="${lc(l)}" stroke-width="${t.w}" stroke-linecap="round"/>`; }
  }
  const pads = [...d.pads].sort((p, q) => (p.l.includes(xf.mir ? "B.Cu" : "F.Cu") ? 1 : 0) - (q.l.includes(xf.mir ? "B.Cu" : "F.Cu") ? 1 : 0));
  for (const q of pads){ const top = q.l.includes("F.Cu") || q.l.includes("*.Cu"), near = q.l.includes(xf.mir ? "B.Cu" : "F.Cu") || q.l.includes("*.Cu");
    s += `<rect opacity="${near ? 1 : 0.35}" x="${q.x - q.w / 2}" y="${q.y - q.h / 2}" width="${q.w}" height="${q.h}" rx="${q.round ? Math.min(q.w, q.h) / 2 : 0}" fill="${top ? "#d9a441" : "#6f87a8"}" transform="rotate(${-q.a} ${q.x} ${q.y})"/>`; }
  for (const f of d.bodies || []){ const near = f.bottom === !!xf.mir;  // each part's courtyard (or fab outline)
    s += `<path d="${f.segs.map(g => `M${g[0]} ${g[1]}L${g[2]} ${g[3]}`).join("")}" fill="none" stroke="#e6e9ee" stroke-width="${1.2 / xf.S}" opacity="${near ? 0.9 : 0.3}"/>`; }
  for (const o of d.outline) s += `<line x1="${o[0]}" y1="${o[1]}" x2="${o[2]}" y2="${o[3]}" stroke="#d9dde3" stroke-width="${0.6 / xf.S * 2}"/>`;
  return s + "</g>";
}
const openFolds = new Set();
function boardNodes(b){
  const nodes = [], lines = [], rails = new Set(b.rails || []);  // supply nets: rails, not wires
  for (const p of b.parts){
    const n = {id: "p:" + p.ref, ref: p.ref, kind: p.kind, type: p.type, p, nets: Object.values(p.pins).filter(x => !rails.has(x)), size: partSize(p),
      label: [p.ref, (p.value || "").slice(0, 16)], drill: p.blocks.length > 1 || (p.origin !== "code" && (p.kind === "library" || p.kind === "project"))};
    (p.type === "line" && foldLines ? lines : nodes).push(n);
  }
  // runs of line sections joined end to end (sharing a signal net) fold into one node
  const parent = new Map(lines.map(n => [n.id, n.id])), find = x => parent.get(x) === x ? x : find(parent.get(x));
  const byNet = {};
  for (const n of lines) for (const net of n.nets) if (!isRail(net)) (byNet[net] ??= []).push(n.id);
  for (const ids of Object.values(byNet)) for (const id of ids.slice(1)) parent.set(find(id), find(ids[0]));
  const groups = {};
  for (const n of lines) (groups[find(n.id)] ??= []).push(n);
  for (const g of Object.values(groups)){
    g.sort((x, y) => nat(x.ref, y.ref));
    const key = g[0].ref;
    if (g.length < 2 || openFolds.has(key)){ nodes.push(...g); continue; }
    const len = g.reduce((t, n) => t + (+(n.p.blocks[0]?.params || {}).length || 0), 0);
    nodes.push({id: "f:" + key, ref: key, kind: g[0].kind, type: "line", fold: g, nets: [...new Set(g.flatMap(n => n.nets))], size: [108, 36],
      label: [`${g.length} line sections`, len ? `${+(len * 1e3).toPrecision(3)} mm` : g[0].p.value]});
  }
  return nodes;
}
/* components with no position of their own sit between the placed ones they connect to: relaxed
   along their nets, so a run of line sections spreads evenly between its two ends */
function relax(nodes, pos){
  const byNet = {};
  for (const n of nodes) for (const net of new Set(n.nets)) if (!isRail(net)) (byNet[net] ??= []).push(n);
  const nbOf = n => [...new Set(n.nets.filter(x => !isRail(x)).flatMap(x => byNet[x] || []))].filter(m => m !== n);
  // only groups of unplaced components that join two or more placed ones lie between them; a
  // group hanging off one placed component (a cable's far end) is set beside the board instead
  const free = [], seen = new Set();
  // fixtures (a cable's far end, a board plugged on) are not on this board: they stay beside it
  for (const n0 of nodes){ if (pos[n0.id] || seen.has(n0.id) || n0.kind === "fixture") continue;
    const grp = [], anchors = new Set(), q = [n0]; seen.add(n0.id);
    while (q.length){ const n = q.pop(); grp.push(n);
      for (const m of nbOf(n)){ if (pos[m.id]){ anchors.add(m.id); continue; } if (m.kind !== "fixture" && !seen.has(m.id)){ seen.add(m.id); q.push(m); } } }
    if (anchors.size >= 2) free.push(...grp);
  }
  const nb = new Map(free.map(n => [n.id, nbOf(n)]));
  const tmp = {};
  for (let it = 0; it < 300; it++){
    let moved = false;
    for (const n of free){
      const ps = nb.get(n.id).map(m => pos[m.id] || tmp[m.id]).filter(Boolean);
      if (!ps.length) continue;
      const x = ps.reduce((t, q) => t + q.x, 0) / ps.length, y = ps.reduce((t, q) => t + q.y, 0) / ps.length;
      const o = tmp[n.id];
      if (!o || Math.abs(o.x - x) + Math.abs(o.y - y) > 0.05) moved = true;
      tmp[n.id] = {x, y, w: n.size[0], h: n.size[1]};
    }
    if (!moved) break;
  }
  Object.assign(pos, tmp);
  spread(Object.keys(tmp), pos);
  return nodes.filter(n => !pos[n.id]);
}
/* in a one-side view, unplaced components that join only parts on the other side are left out */
function offSide(rest, hidden){
  const byNet = {}, hid = new Set(hidden.map(n => n.id));
  for (const n of [...rest, ...hidden]) for (const net of new Set(n.nets)) if (!isRail(net)) (byNet[net] ??= []).push(n);
  const left = new Set(rest.map(n => n.id)), keep = [];
  for (const n0 of rest){ if (!left.has(n0.id)) continue;
    const grp = [], q = [n0]; let other = false; left.delete(n0.id);
    while (q.length){ const n = q.pop(); grp.push(n);
      for (const net of n.nets) for (const m of byNet[net] || []){ if (hid.has(m.id)) other = true; else if (left.has(m.id)){ left.delete(m.id); q.push(m); } } }
    if (!other) keep.push(...grp);
  }
  return keep;
}
/* off-board groups (a cable and its far end, a plugged-on board) go just outside the board edge
   nearest the part they connect to (a connector if there is one), laid out in steps away from it */
function beside(rest, nodes, pos, edge){
  const placed = Object.values(pos).filter(q => q.w);
  if (!placed.length) return rest;
  const e = edge || [Infinity, Infinity, -Infinity, -Infinity];  // the drawn PCB outline, if shown
  const bx0 = Math.min(e[0], ...placed.map(q => q.x - q.w / 2)), bx1 = Math.max(e[2], ...placed.map(q => q.x + q.w / 2));
  const by0 = Math.min(e[1], ...placed.map(q => q.y - q.h / 2)), by1 = Math.max(e[3], ...placed.map(q => q.y + q.h / 2));
  const byNet = {};
  for (const n of nodes) for (const net of new Set(n.nets)) if (!isRail(net)) (byNet[net] ??= []).push(n);
  const nbOf = n => [...new Set(n.nets.filter(x => !isRail(x)).flatMap(x => byNet[x] || []))].filter(m => m !== n);
  const left = new Set(rest.map(n => n.id)), out = [], moved = [], plans = [];
  const bw = Math.max(bx1 - bx0, 1), bh = Math.max(by1 - by0, 1);
  for (const n0 of rest){ if (!left.has(n0.id)) continue;
    const grp = [], anchors = new Map(), q = [n0]; left.delete(n0.id);
    while (q.length){ const n = q.pop(); grp.push(n);
      for (const m of nbOf(n)){ if (pos[m.id]?.w){ anchors.set(m, (anchors.get(m) || 0) + 1); continue; } if (left.has(m.id)){ left.delete(m.id); q.push(m); } } }
    if (!anchors.size){ out.push(...grp); continue; }
    const as = [...anchors.keys()], conn = as.filter(a => a.type === "connector");
    const a = (conn.length ? conn : as).sort((x, y) => anchors.get(y) - anchors.get(x))[0], ap = pos[a.id];
    // steps away from the anchor (breadth first), one column (or row) per step
    const depth = new Map(), ids = new Set(grp.map(n => n.id)), bq = [];
    for (const n of grp) if (nbOf(n).includes(a)){ depth.set(n.id, 0); bq.push(n); }
    if (!bq.length){ depth.set(grp[0].id, 0); bq.push(grp[0]); }
    while (bq.length){ const n = bq.shift(); for (const m of nbOf(n)) if (ids.has(m.id) && !depth.has(m.id)){ depth.set(m.id, depth.get(n.id) + 1); bq.push(m); } }
    for (const n of grp) if (!depth.has(n.id)) depth.set(n.id, 0);
    // nearest edge, as a share of the board's size; a near tie goes to the side (left or right)
    const d = {l: (ap.x - bx0) / bw, r: (bx1 - ap.x) / bw, t: (ap.y - by0) / bh, b: (by1 - ap.y) / bh};
    const side = Math.min(d.l, d.r) <= Math.min(d.t, d.b) + 0.05 ? (d.l <= d.r ? "l" : "r") : (d.t <= d.b ? "t" : "b");
    plans.push({grp, depth, ap, d, side, conn: a.type === "connector"});
  }
  // connectors in a row along one edge keep their cables on that edge, the corner ones too
  const cnt = {};
  for (const p of plans) if (p.conn) cnt[p.side] = (cnt[p.side] || 0) + 1;
  const major = Object.keys(cnt).sort((x, y) => cnt[y] - cnt[x])[0];
  for (const p of plans) if (p.conn && major && p.d[major] <= 0.3) p.side = major;
  for (const {grp, depth, ap, side} of plans){
    const cols = {};
    for (const n of grp) (cols[depth.get(n.id)] ??= []).push(n);
    for (const [k, col] of Object.entries(cols)){
      col.sort((x, y) => nat(x.ref, y.ref));
      const along = side === "l" || side === "r";
      const step = along ? Math.max(...col.map(n => n.size[1])) + 10 : Math.max(...col.map(n => n.size[0])) + 10;
      const across = 60 + (+k) * 130;
      col.forEach((n, i) => { const off = (i - (col.length - 1) / 2) * step;
        pos[n.id] = {x: side === "l" ? bx0 - across : side === "r" ? bx1 + across : ap.x + off,
                     y: side === "t" ? by0 - across : side === "b" ? by1 + across : ap.y + off, w: n.size[0], h: n.size[1]};
        moved.push(n.id); });
    }
  }
  spread(moved, pos);
  return out;
}
/* push the relaxed boxes apart where they overlap each other or a placed box (placed ones stay) */
function spread(ids, pos, only){
  const movable = new Set(ids), all = Object.keys(pos).filter(id => pos[id].w && (!only || only.has(id) || movable.has(id))), gap = 6;
  for (let it = 0; it < 80; it++){
    let moved = false;
    for (const a of ids){ const p = pos[a];
      for (const b of all){ if (a === b) continue; const q = pos[b];
        const ox = (p.w + q.w) / 2 + gap - Math.abs(p.x - q.x), oy = (p.h + q.h) / 2 + gap - Math.abs(p.y - q.y);
        if (ox <= 0 || oy <= 0) continue;
        const both = movable.has(b), share = both ? 0.5 : 1;
        // along the axis that needs the smaller move; ties (same spot) step down
        if (oy <= ox || p.x === q.x){ const d = (p.y > q.y || (p.y === q.y && a > b) ? 1 : -1) * oy * share; p.y += d; if (both) q.y -= d; }
        else { const d = (p.x > q.x ? 1 : -1) * ox * share; p.x += d; if (both) q.x -= d; }
        moved = true;
      }
    }
    if (!moved) break;
  }
}
/* a position for a node in a mode: its own, or (a folded run) the mean of its sections' */
function nodeXY(n, mode){
  if (n.p) return n.p[mode];
  const ps = (n.fold || []).map(m => m.p[mode]).filter(Boolean);
  return ps.length ? [ps.reduce((t, q) => t + q[0], 0) / ps.length, ps.reduce((t, q) => t + q[1], 0) / ps.length] : null;
}
function arrangeModes(b){
  return {pcb: b.parts.some(p => p.pcb), sch: b.parts.some(p => p.sch), type: true};
}
function placeBoard(b){
  let nodes = boardNodes(b);
  const pos = {}, under = [], heads = [], leaders = [];
  let W = 900, Hh = 600;
  const avail = arrangeModes(b);
  let xf = null;
  const mode = avail[arrange] ? arrange : avail.pcb ? "pcb" : avail.sch ? "sch" : "type";
  // which side of the board: bottom-side footprints (pcb[4] = 1) are shown from below (mirrored)
  const bottomOf = n => mode === "pcb" && (n.p?.pcb?.[4] === 1 || (n.fold || []).some(m => m.p.pcb?.[4] === 1));
  const sides = b.parts.some(p => p.pcb?.[4] === 1);
  const all = nodes;
  if (mode === "pcb" && sides && pcbSide !== "both") nodes = nodes.filter(n => !n.p?.pcb || bottomOf(n) === (pcbSide === "bottom"));
  const hidden = all.filter(n => !nodes.includes(n));
  const mir = mode === "pcb" && sides && pcbSide === "bottom";
  const xy = n => { const v = nodeXY(n, mode); return v && mir ? [-v[0], ...v.slice(1)] : v; };
  let rest = nodes;
  if (mode !== "type"){
    const pts = nodes.filter(n => xy(n)), every = all.filter(n => xy(n));  // scale and origin: both sides, so the views line up
    const xs = every.map(n => xy(n)[0]), ys = every.map(n => xy(n)[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const span = Math.max(x1 - x0, y1 - y0, 1), S = Math.min(40, Math.max(3, 1400 / span));
    const ox = 80, oy = 90;
    if (mode === "pcb") xf = {S, sx: mir ? -S : S, tx: ox - x0 * S, ty: oy - y0 * S, mir};
    // a footprint covering a third of the area the parts' boxes take up is a plugged-on module
    const bx = pts.flatMap(n => { const [cx, , sx = 0] = xy(n); return [cx - sx / 2, cx + sx / 2]; });
    const by = pts.flatMap(n => { const [, cy, , sy = 0] = xy(n); return [cy - sy / 2, cy + sy / 2]; });
    const area = (Math.max(...bx) - Math.min(...bx)) * (Math.max(...by) - Math.min(...by));
    const big = (sx, sy) => sx * sy > area / 3;
    for (const n of pts){
      const [cx, cy, sx = 0, sy = 0] = xy(n);
      if (mode === "pcb" && n.p && n.p.origin !== "code" && big(sx, sy) && pts.length > 3){
        const u = {n, x: ox + (cx - sx / 2 - x0) * S - 14, y: oy + (cy - sy / 2 - y0) * S - 14, w: sx * S + 28, h: sy * S + 28};
        under.push(u); pos[n.id] = {x: u.x, y: u.y + u.h / 2, w: 0, h: 0}; continue;
      }
      // a component on a footprint is drawn the size of the footprint's copper (a minimum so it stays clickable)
      // (a footprint spanning much of the board, a plugged-on module, keeps the usual box)
      const fp = mode === "pcb" && n.p && sx > 0 && !big(sx, sy);
      const [w, h] = fp ? [Math.max(sx * S + 4, 18), Math.max(sy * S + 4, 12)] : n.size;
      pos[n.id] = {x: ox + (cx - x0) * S, y: oy + (cy - y0) * S, w, h, fp};
    }
    if (mode === "pcb" && sides && pcbSide === "both"){  // a bottom part under a top one: moved clear, a line back to its place
      const bot = pts.filter(n => bottomOf(n) && pos[n.id]?.w).map(n => n.id);
      const at = Object.fromEntries(bot.map(id => [id, {x: pos[id].x, y: pos[id].y}]));
      spread(bot, pos, new Set(pts.filter(n => !bottomOf(n)).map(n => n.id)));
      for (const id of bot) if (Math.hypot(pos[id].x - at[id].x, pos[id].y - at[id].y) > 2) leaders.push({a: at[id], b: pos[id]});
    }
    rest = relax(nodes, pos);
    const art = xf && showPcb && PCBS[b.name]?.outline;
    const ox_ = art ? art.flatMap(o => [o[0], o[2]]).map(x => xf.tx + x * xf.sx) : [], oy_ = art ? art.flatMap(o => [o[1], o[3]]).map(y => xf.ty + y * xf.S) : [];
    if (hidden.length) rest = offSide(rest, hidden);
    rest = beside(rest, nodes, pos, ox_.length ? [Math.min(...ox_), Math.min(...oy_), Math.max(...ox_), Math.max(...oy_)] : null);
    const ps = Object.values(pos).filter(q => q.w);
    const bx0 = Math.min(...ps.map(q => q.x - q.w / 2), ...ox_), by0 = Math.min(...ps.map(q => q.y - q.h / 2), ...oy_);
    if (bx0 < 40 || by0 < 90){ const dx = Math.max(0, 40 - bx0), dy = Math.max(0, 90 - by0);  // keep all on the canvas
      for (const q of Object.values(pos)){ q.x += dx; q.y += dy; } for (const u of under){ u.x += dx; u.y += dy; }
      for (const l of leaders){ l.a.x += dx; l.a.y += dy; }
      if (xf){ xf.tx += dx; xf.ty += dy; } }
    W = Math.max(...ps.map(q => q.x + q.w / 2), ...ox_.map(x => x + 40)) + 80; Hh = Math.max(...ps.map(q => q.y + q.h / 2), ...oy_.map(y => y + 40)) + 80;
  }
  if (rest.length){  // by type: every node in "By type"; otherwise the ones off the board, in a band below it
    const y0 = mode === "type" ? 90 : Hh + 40;
    let x = 40, Hc = 0;
    const order = (M.types || []).map(t => t.id), used = new Set();
    for (const t of [...order, ...new Set(rest.map(n => n.type))]){
      const items = rest.filter(n => !used.has(n.id) && n.type === t);
      if (!items.length) continue;
      items.sort((a, c) => nat(a.ref, c.ref)); items.forEach(n => used.add(n.id));
      const w = Math.max(110, ...items.map(n => n.size[0])), hmax = Math.max(...items.map(n => n.size[1]));
      const per = Math.max(1, Math.floor(700 / (hmax + 16))), ncol = Math.ceil(items.length / per);
      items.forEach((n, k) => { pos[n.id] = {x: x + Math.floor(k / per) * (w + 16) + w / 2, y: y0 + (k % per) * (hmax + 16) + hmax / 2, w: n.size[0], h: n.size[1]}; });
      heads.push({name: typeLabel(t), x, y: y0 - 28, type: t}); x += Math.max(ncol * (w + 16), typeLabel(t).length * 7.5 + 16) + 40;
      Hc = Math.max(Hc, y0 + Math.min(items.length, per) * (hmax + 16));
    }
    W = Math.max(W, x); Hh = Math.max(Hh, Hc + 60);
  }
  return {nodes, pos, under, heads, leaders, sides, bottomOf, mode, avail, xf, W: Math.max(W, 400), H: Math.max(Hh, 300)};
}
/* each signal net drawn as a chain through exactly the nodes on it (left to right) */
function netEdges(nodes, pos){
  const m = {};
  for (const n of nodes){ if (!pos[n.id]) continue;
    for (const net of new Set(n.nets)) if (!isRail(net)) (m[net] ??= []).push(n.id); }
  const out = [];
  for (const [net, ids] of Object.entries(m)){
    if (ids.length < 2) continue;
    ids.sort((a, b) => pos[a].x - pos[b].x || pos[a].y - pos[b].y);
    for (let i = 1; i < ids.length; i++) out.push({net, a: ids[i - 1], b: ids[i]});
  }
  return out;
}

/* ================================================================ SVG pieces */
function box(id, x, y, w, h, k, lines, opt = {}){
  const on = selId() === id;
  const dash = opt.dash ? ' stroke-dasharray="5 4"' : "";
  let s = `<g data-id="${esc(id)}" data-drill="${esc(opt.drill || "")}" style="cursor:pointer">${opt.title ? `<title>${esc(opt.title)}</title>` : ""}<rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${opt.rx ?? 6}" fill="${opt.fill || "var(--panel2)"}" stroke="${on ? "var(--acc)" : col(k)}" stroke-width="${on ? 2.5 : 1.3}"${dash}/>`;
  lines.forEach((t, i) => {
    const ty = y + (opt.ty ?? h / 2 - (lines.length - 1) * 7) + i * (opt.lh ?? 14) + 4;
    s += `<text x="${x + w / 2}" y="${ty}" text-anchor="middle" fill="${i ? "var(--quiet)" : "var(--ink)"}" font-size="${i ? (opt.fs2 ?? 10) : (opt.fs ?? 12)}" font-weight="${i ? 400 : 600}">${esc(t)}</text>`;
  });
  return s + (opt.extra || "") + "</g>";
}
function wire(a, b, title, hi, dim){
  const dx = (b.x - a.x) / 2;
  return `<path d="M${a.x} ${a.y}C${a.x + dx} ${a.y},${b.x - dx} ${b.y},${b.x} ${b.y}" fill="none" stroke="${hi ? "var(--acc)" : "#56606e"}" stroke-width="${hi ? 2 : 1}" opacity="${hi ? 1 : dim ? 0.2 : 0.6}"><title>${esc(title)}</title></path>`;
}
function selId(){
  if (!sel) return null;
  return {board: "board:" + sel.b, part: "p:" + sel.ref, sub: "s:" + sel.name,
    port: "port:" + sel.b + "." + sel.port, link: "link:" + sel.i}[sel.t];
}

/* ---------------------------------------------------------------- system level */
function systemLayout(){
  const names = M.boards.map(b => b.name), col_ = {}, adj = {}, isTo = new Set();
  names.forEach(n => adj[n] = []);
  M.links.forEach(l => { const a = l.from.split(".")[0], b = l.to.split(".")[0]; adj[a]?.push(b); adj[b]?.push(a); isTo.add(b); });
  // each group of linked boards starts at a board that is only ever linked "from" (the start of
  // a chain); groups sit side by side, so boards not yet linked are laid out in a row, not a stack
  let next = 0;
  const starts = [...names.filter(n => !isTo.has(n)), ...names];
  for (const start of starts){ if (start in col_) continue; col_[start] = next; const q = [start]; let last = next;
    while (q.length){ const n = q.shift(); for (const m of adj[n]) if (!(m in col_)){ col_[m] = col_[n] + 1; last = Math.max(last, col_[m]); q.push(m); } }
    next = last + 1; }
  const cols = {}; names.forEach(n => (cols[col_[n]] ??= []).push(n));
  const L = {}, CW = 300, GAP = 260;
  let H = 0;
  for (const [c, list] of Object.entries(cols)){
    let y = 60;
    for (const n of list){
      const b = board(n), np = Object.keys(b.ports || {}).length;
      const h = Math.max(b.touchstone ? 150 : 130, 64 + np * 26);
      L[n] = {x: 60 + c * (CW + GAP), y, w: CW, h, c: +c};
      y += h + 40;
    }
    H = Math.max(H, y);
  }
  const W = 60 + Object.keys(cols).length * (CW + GAP);
  // which side each port sits on: towards the board it links to
  const side = {};
  for (const b of M.boards){  // a two-port's first port faces left, the rest right, as on a datasheet
    const ks = Object.keys(b.ports || {}).sort(nat);
    if (b.kind === "touchstone" && ks.length > 1) side[b.name + "." + ks[0]] = "l";
  }
  M.links.forEach(l => { const [a, pa] = l.from.split("."), [b, pb] = l.to.split(".");
    if (!L[a] || !L[b]) return;
    side[l.from] = L[b].c >= L[a].c ? "r" : "l"; side[l.to] = L[a].c > L[b].c ? "r" : "l";
    if (L[a].c === L[b].c){ side[l.from] = "r"; side[l.to] = "r"; } });
  const ports = {};
  for (const n of names){
    const b = board(n), B = L[n], keys = Object.keys(b.ports || {}).sort(nat);
    const ls = keys.filter(k => side[n + "." + k] === "l"), rs = keys.filter(k => side[n + "." + k] !== "l");
    ls.forEach((k, i) => ports[n + "." + k] = {x: B.x, y: B.y + 56 + i * 26, s: "l"});
    rs.forEach((k, i) => ports[n + "." + k] = {x: B.x + B.w, y: B.y + 56 + i * 26, s: "r"});
  }
  return {L, ports, W, H: H + 40};
}
/* |S21| of a Touchstone board, drawn small inside its box */
function sparkline(t, x, y, w, h){
  const lo = Math.min(...t.db), hi = Math.max(...t.db), span = Math.max(hi - lo, 1);
  const lf = t.fmax / t.fmin > 20, X = f => x + (lf ? Math.log(f / t.fmin) / Math.log(t.fmax / t.fmin) : (f - t.fmin) / (t.fmax - t.fmin || 1)) * w;
  const Y = d => y + 14 + (hi - d) / span * (h - 30);
  const path = t.f.map((f, i) => (i ? "L" : "M") + X(f).toFixed(1) + " " + Y(t.db[i]).toFixed(1)).join("");
  return `<path d="${path}" fill="none" stroke="var(--k-board)" stroke-width="1.5"/>`
    + `<text x="${x}" y="${y + 6}" fill="var(--quiet)" font-size="10">|${t.trace}| ${hi.toFixed(1)} to ${lo.toFixed(1)} dB</text>`
    + `<text x="${x}" y="${y + h - 2}" fill="var(--faint)" font-size="9.5">${fmt(t.fmin)}Hz</text><text x="${x + w}" y="${y + h - 2}" text-anchor="end" fill="var(--faint)" font-size="9.5">${fmt(t.fmax)}Hz</text>`;
}
function drawSystem(){
  if (!M.boards.length) return {svg: `<text x="40" y="60" fill="var(--quiet)" font-size="14">No boards yet. Import one on the Import step.</text>`, w: 700, h: 200};
  const {L, ports, W, H} = systemLayout();
  let s = "";
  for (const b of M.boards){
    const B = L[b.name];
    let mini = "";
    const pts = b.parts.filter(p => p.pcb && p.kind !== "skipped");
    if (b.touchstone) mini = sparkline(b.touchstone, B.x + 34, B.y + 70, B.w - 68, B.h - 84);
    else if (pts.length){
      const xs = pts.map(p => p.pcb[0]), ys = pts.map(p => p.pcb[1]);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const S = Math.min((B.w - 80) / Math.max(x1 - x0, 1), (B.h - 70) / Math.max(y1 - y0, 1));
      for (const p of pts){ const n = Object.keys(p.pins).length, z = n > 4 ? 9 : 5;
        mini += `<rect x="${B.x + 40 + (p.pcb[0] - x0) * S - z / 2}" y="${B.y + 46 + (p.pcb[1] - y0) * S - z / 2}" width="${z}" height="${z}" rx="1.5" fill="${col(p.kind)}" opacity=".75"><title>${esc(p.ref)}</title></rect>`; }
    } else {
      b.parts.slice(0, 48).forEach((it, i) => {
        mini += `<rect x="${B.x + 30 + (i % 12) * 19}" y="${B.y + 50 + Math.floor(i / 12) * 19}" width="13" height="13" rx="2" fill="${tcol(it.type)}" opacity=".8"><title>${esc(it.ref)}: ${esc(typeLabel(it.type))}</title></rect>`; });
    }
    const n = b.touchstone ? `${b.touchstone.ports}-port, ${fmt(b.touchstone.fmin)}Hz to ${fmt(b.touchstone.fmax)}Hz`
      : plural(b.parts.length, "component");
    const needs = b.parts.filter(p => p.kind === "needs").length;
    s += box("board:" + b.name, B.x, B.y, B.w, B.h, needs ? "needs" : "board",
      [b.name, `${b.kind === "touchstone" ? "S-parameters" : b.kind} · ${n}${needs ? ` · ${needs} need a block` : ""}`],
      {drill: "board:" + b.name, ty: 22, rx: 12, fill: "rgba(111,156,240,.06)", extra: mini});
  }
  M.links.forEach((l, i) => {
    const a = ports[l.from], b = ports[l.to]; if (!a || !b) return;
    const hi = sel && sel.t === "link" && sel.i === i || sel && sel.t === "port" && [l.from, l.to].includes(sel.b + "." + sel.port);
    const ax = a.x + (a.s === "r" ? 8 : -8), bx = b.x + (b.s === "r" ? 8 : -8);
    const mx = (ax + bx) / 2, my = (a.y + b.y) / 2;
    s += wire({x: ax, y: a.y}, {x: mx - 50, y: my}, l.from, hi) + wire({x: mx + 50, y: my}, {x: bx, y: b.y}, l.to, hi);
    const v = l.via;
    const lbl = v ? (v.block ? `${v.block}${v.length ? " " + v.length + " m" : ""}` : "S-parameters") : "direct";
    s += box("link:" + i, mx - 50, my - 12, 100, 24, "link", [lbl], {fs: 10.5, rx: 12, dash: !v});
  });
  for (const [key, p] of Object.entries(ports)){
    const [bn, pn] = [key.slice(0, key.indexOf(".")), key.slice(key.indexOf(".") + 1)];
    const linked = M.links.some(l => l.from === key || l.to === key), on = selId() === "port:" + key;
    s += `<g data-id="port:${esc(key)}" style="cursor:pointer"><rect x="${p.x - 8}" y="${p.y - 8}" width="16" height="16" rx="3" fill="${linked ? "var(--panel)" : "var(--bg)"}" stroke="${on ? "var(--acc)" : col("port")}" stroke-width="${on ? 2.5 : 1.2}" ${linked ? "" : 'stroke-dasharray="3 2"'}/>`
      + `<text x="${p.s === "r" ? p.x - 13 : p.x + 13}" y="${p.y + 4}" text-anchor="${p.s === "r" ? "end" : "start"}" fill="var(--quiet)" font-size="10.5">${esc(pn)}</text></g>`;
    void bn;
  }
  return {svg: s, w: W, h: H};
}

/* ---------------------------------------------------------------- board level */
function drawBoard(bname){
  const b = board(bname), Lb = placeBoard(b), pos = Lb.pos;
  let s = "";
  if (Lb.xf && showPcb && b.pcb){ if (!PCBS[b.name]) loadPcb(b.name); s += pcbArt(PCBS[b.name], Lb.xf); }
  const sid = selId();
  for (const u of Lb.under){ const on = sid === u.n.id;
    s += `<g data-id="${esc(u.n.id)}" style="cursor:pointer"><rect x="${u.x}" y="${u.y}" width="${u.w}" height="${u.h}" rx="14" fill="none" stroke="${on ? "var(--acc)" : col(u.n.kind)}" stroke-width="${on ? 2.5 : 1.5}" stroke-dasharray="7 5"/><text x="${u.x + 12}" y="${u.y - 8}" fill="${col(u.n.kind)}" font-size="12" font-weight="600">${esc(u.n.ref)} ${esc(u.n.p?.value || "")} (spans the board; drawn behind)</text></g>`; }
  Lb.heads.forEach(c => { s += `<text x="${c.x}" y="${c.y}" fill="${tcol(c.type)}" font-size="13" font-weight="600">${esc(c.name)}</text>`; });
  for (const l of Lb.leaders) s += `<line x1="${l.a.x}" y1="${l.a.y}" x2="${l.b.x}" y2="${l.b.y}" stroke="var(--quiet)" stroke-width="1" stroke-dasharray="2 3"/><circle cx="${l.a.x}" cy="${l.a.y}" r="2.5" fill="var(--quiet)"/>`;
  const selNode = Lb.nodes.find(n => n.id === sid);
  const selNets = new Set(selNode ? selNode.nets : []);
  for (const e of netEdges(Lb.nodes, pos)) s += wire(pos[e.a], pos[e.b], e.net, selNets.has(e.net), !!selNode);
  for (const n of Lb.nodes){ const q = pos[n.id]; if (!q || !q.w) continue;
    const small = q.w < 50;
    s += box(n.id, q.x - q.w / 2, q.y - q.h / 2, q.w, q.h, n.kind, small ? [n.ref] : n.label,
      {drill: n.drill ? "part:" + n.ref : "", fs: small ? 10 : 12, dash: n.kind === "needs" || n.kind === "skipped" || n.kind === "covered" || (pcbSide === "both" && Lb.bottomOf(n)), lh: 16,
       fill: q.fp && showPcb ? `color-mix(in srgb, ${tcol(n.type)} 30%, transparent)` : `color-mix(in srgb, ${tcol(n.type)} 22%, var(--panel2))`,
       rx: n.fold ? 13 : q.fp ? 2 : undefined,
       title: n.fold ? `${n.fold.length} line sections in a row: click to show each one` : `${n.ref}: ${typeLabel(n.type)}${Lb.bottomOf(n) ? " (bottom side)" : ""}`}); }
  return {svg: s, w: Lb.W, h: Lb.H, mode: Lb.mode, avail: Lb.avail, pcb: !!(Lb.xf && b.pcb), sides: Lb.mode === "pcb" && Lb.sides, types: [...new Set(Lb.nodes.map(n => n.type))]};
}

/* ---------------------------------------------------------------- part level */
function drawPart(bname, ref){
  const p = part(bname, ref);
  if (!p) return {svg: "", w: 400, h: 200};
  let s = ""; const bw = 300, gap = 200, pos = {};
  const placed = p.blocks.map((blk, i) => {
    const c = M.classes[blk.cls] || {pins: []};
    const left = c.pins.filter(q => q.dir === "in" || (q.dir === "analog" && !isRail(blk.nets[q.name]))).filter((q, j, a) => j < Math.ceil(a.length / (c.pins.some(z => z.dir === "out") ? 1 : 2)));
    const right = c.pins.filter(q => !left.includes(q) && !isRail(blk.nets[q.name]));
    const rails = c.pins.filter(q => !left.includes(q) && !right.includes(q));
    const h = Math.max(90, 50 + Math.max(left.length, right.length) * 24 + (rails.length ? 20 : 0));
    return {blk, c, left, right, rails, h, i};
  });
  let y = [40, 40];
  for (const q of placed){
    const k = q.i % 2, x = 80 + k * (bw + gap), yy = y[k]; y[k] += q.h + 60;
    pos[q.blk.name] = {x, y: yy, h: q.h, q};
  }
  // nets shared between the sub-blocks
  const at = {};
  for (const {x, y: yy, q} of Object.values(pos)){
    q.left.forEach((pin, j) => (at[q.blk.nets[pin.name]] ??= []).push({x: x - 30, y: yy + 44 + j * 24}));
    q.right.forEach((pin, j) => (at[q.blk.nets[pin.name]] ??= []).push({x: x + bw + 30, y: yy + 44 + j * 24}));
  }
  for (const [net, pts] of Object.entries(at)) for (let i = 1; i < pts.length; i++) s += wire(pts[i - 1], pts[i], net, false);
  for (const {x, y: yy, h, q} of Object.values(pos)){
    let ex = "";
    q.left.forEach((pin, j) => { const py = yy + 44 + j * 24;
      ex += `<line x1="${x - 30}" y1="${py}" x2="${x}" y2="${py}" stroke="#56606e"/><text x="${x + 8}" y="${py + 4}" fill="var(--ink)" font-size="11">${esc(pin.name)}</text><text x="${x - 34}" y="${py + 4}" text-anchor="end" fill="var(--acc)" font-size="10.5">${esc(q.blk.nets[pin.name] || "–")}</text>`; });
    q.right.forEach((pin, j) => { const py = yy + 44 + j * 24;
      ex += `<line x1="${x + bw}" y1="${py}" x2="${x + bw + 30}" y2="${py}" stroke="#56606e"/><text x="${x + bw - 8}" y="${py + 4}" text-anchor="end" fill="var(--ink)" font-size="11">${esc(pin.name)}</text><text x="${x + bw + 34}" y="${py + 4}" fill="var(--acc)" font-size="10.5">${esc(q.blk.nets[pin.name] || "–")}</text>`; });
    if (q.rails.length) ex += `<text x="${x + bw / 2}" y="${yy + h - 10}" text-anchor="middle" fill="var(--faint)" font-size="10.5">${esc(q.rails.map(r => r.name + " " + (q.blk.nets[r.name] || "")).join(" · "))}</text>`;
    s += box("s:" + q.blk.name, x, yy, bw, h, p.kind, [`${q.blk.name} · ${q.blk.cls}`], {ty: 20, extra: ex});
  }
  return {svg: s, w: 80 * 2 + bw * 2 + gap + 120, h: Math.max(y[0], y[1]) + 20};
}

/* ---------------------------------------------------------------- canvas */
function systemPage(){
  const v = $("view");
  const crumbs = [];
  if (M.kind === "system") crumbs.push(["System", {k: "system"}]);
  if (level.b) crumbs.push([level.b, {k: "board", b: level.b}]);
  if (level.k === "part") crumbs.push([`${level.ref} (${part(level.b, level.ref)?.value || ""})`, level]);
  const r = level.k === "system" ? drawSystem() : level.k === "board" ? drawBoard(level.b) : drawPart(level.b, level.ref);
  const key = JSON.stringify(level) + (r.mode || "") + (r.sides ? pcbSide : "");
  if (!vb || vb.key !== key) vb = {key, x: 0, y: 0, w: r.w, h: r.h};
  const kinds = level.k === "system" ? ["board", "needs", "port", "link"] : ["library", "passive", "project", "fixture", "port", "covered", "needs", "skipped"];
  const legend = level.k === "board"
    ? (r.types || []).map(t => `<span><span class="dot" style="background:${tcol(t)}"></span>${esc(typeLabel(t))}</span>`).join("")
      + `<span class="sub" title="${esc(kinds.map(k => KIND[k]).join(", "))}">Outline: how it is modelled</span>`
    : kinds.map(k => `<span><span class="dot" style="background:${col(k)}"></span>${esc({board: "Board", link: "Link"}[k] || KIND[k])}</span>`).join("");
  const nx = level.k === "system" ? nextStep() : null;
  v.innerHTML = (M.error ? `<div class="bar err">Could not build the project: ${esc(M.error)}</div>` : "")
    + (nx && nx.tab !== "Results" ? `<div style="padding:0 14px">${nextBar()}</div>` : "") + `<div class="bar">${crumbs.map((c, i) => `<span class="crumb${i === crumbs.length - 1 ? " last" : ""}" data-i="${i}">${esc(c[0])}</span>`).join(' <span class="sub">›</span> ')}
    <button class="btn" id="fit" title="Show everything at this level">Fit</button>
    ${level.k === "board" ? `<span class="sub" style="margin-left:8px">Arrange:</span>${[["pcb", "Board position"], ["sch", "Schematic"], ["type", "By type"]].map(([m, l]) => `<button class="btn${r.mode === m ? " pri" : ""}" data-lm="${m}"${r.avail[m] ? "" : ` disabled title="No component of this board has a ${m === "pcb" ? "PCB" : "schematic"} position"`}>${l}</button>`).join("")}
      ${r.pcb ? `<button class="btn${showPcb ? " pri" : ""}" id="showpcb" title="The board's copper, pads and outline behind the blocks, to scale">Show PCB</button>` : ""}
      ${r.sides ? `<span class="sub" style="margin-left:8px">Side:</span>${[["top", "Top"], ["bottom", "Bottom"], ["both", "Both"]].map(([k, l]) => `<button class="btn${pcbSide === k ? " pri" : ""}" data-side="${k}" title="${k === "bottom" ? "Bottom-side parts, seen from below (mirrored)" : k === "both" ? "Both sides; bottom-side parts dashed, moved clear of top-side ones with a line to their place" : "Top-side parts"}">${l}</button>`).join("")}` : ""}
      <button class="btn" id="folds" title="Runs of line sections joined end to end: one box each, or every section">${foldLines ? "Show each line section" : "Fold line sections"}</button>` : ""}
    ${crumbs.length > 1 ? '<button class="btn" id="out">Zoom out a level</button>' : ""}<div class="legend">${legend}</div></div>
    <div class="canvaswrap"><svg id="canvas" viewBox="${vb.x} ${vb.y} ${vb.w} ${vb.h}">${r.svg}</svg>
    <div class="hint">Wheel to zoom, drag to pan, click to inspect, double-click a board or part to go inside.${level.k === "system" && M.kind === "system" && M.boards.length > 1 ? " Drag from a port to a port to link two boards." : ""}</div></div>`;
  mountNext();
  v.querySelectorAll(".crumb").forEach(e => e.onclick = () => { level = crumbs[+e.dataset.i][1]; sel = null; render(); });
  $("fit").onclick = () => { vb = null; render(); };
  v.querySelectorAll("[data-lm]").forEach(e => e.onclick = () => { arrange = e.dataset.lm; vb = null; render(); });
  v.querySelectorAll("[data-side]").forEach(e => e.onclick = () => { pcbSide = e.dataset.side; vb = null; render(); });
  if ($("showpcb")) $("showpcb").onclick = () => { showPcb = !showPcb; vb = null; render(); };
  if ($("folds")) $("folds").onclick = () => { foldLines = !foldLines; openFolds.clear(); render(); };
  if ($("out")) $("out").onclick = () => { level = crumbs[crumbs.length - 2][1]; sel = null; render(); };
  const svg = $("canvas");
  svg.addEventListener("wheel", e => { e.preventDefault(); const r0 = svg.getBoundingClientRect(); const f = e.deltaY > 0 ? 1.15 : 1 / 1.15;
    const ar = Math.max(vb.w / r0.width, vb.h / r0.height);
    const mx = vb.x + (e.clientX - r0.left) * ar, my = vb.y + (e.clientY - r0.top) * ar;
    vb.x = mx - (mx - vb.x) * f; vb.y = my - (my - vb.y) * f; vb.w *= f; vb.h *= f;
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); }, {passive: false});
  let drag = null;
  // a point in the drawing's own coordinates (the viewBox keeps its aspect ratio, centred)
  const toSvg = e => { const r0 = svg.getBoundingClientRect(), ar = Math.max(vb.w / r0.width, vb.h / r0.height);
    return {x: vb.x + (e.clientX - r0.left) * ar - (r0.width * ar - vb.w) / 2, y: vb.y + (e.clientY - r0.top) * ar - (r0.height * ar - vb.h) / 2}; };
  svg.onmousedown = e => {
    const pg = e.target.closest && e.target.closest('g[data-id^="port:"]');
    drag = {x: e.clientX, y: e.clientY, vx: vb.x, vy: vb.y, moved: false,
            port: pg && M.kind === "system" && level.k === "system" ? pg.dataset.id.slice(5) : null};
    if (drag.port){ const p0 = toSvg(e); drag.p0 = p0;
      svg.insertAdjacentHTML("beforeend", `<path id="dragline" d="" stroke="var(--acc)" stroke-width="2" stroke-dasharray="6 4" fill="none" pointer-events="none"/>`); }
  };
  window.onmousemove = e => { if (!drag) return; const r0 = svg.getBoundingClientRect(); const ar = Math.max(vb.w / r0.width, vb.h / r0.height);
    if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 3) drag.moved = true;
    if (drag.port){ const p = toSvg(e); const dl = $("dragline"); if (dl) dl.setAttribute("d", `M${drag.p0.x} ${drag.p0.y}L${p.x} ${p.y}`);
      const hn = document.querySelector(".hint"); if (hn) hn.textContent = `Drop on a port of another board to link ${drag.port} to it.`; return; }
    vb.x = drag.vx - (e.clientX - drag.x) * ar; vb.y = drag.vy - (e.clientY - drag.y) * ar;
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); };
  window.onmouseup = async e => { const d = drag; drag = null; if (!d) return;
    if (d.port && d.moved){
      $("dragline")?.remove();
      const tg = e.target.closest && e.target.closest('g[data-id^="port:"]');
      const to = tg ? tg.dataset.id.slice(5) : null;
      if (!to || to === d.port) return;
      if (to.split(".")[0] === d.port.split(".")[0]){ toast("Both ports are on the same board; link ports of two boards."); return; }
      try {
        await api("add_link", {from: d.port, to});
        toast(`Linked ${d.port} to ${to}, directly (same-numbered pins). Click the link to change it, or Undo.`, true);
        sel = {t: "link", i: M.links.length}; await reload();
      } catch (err){ toast(`Could not link ${d.port} to ${to}: ${err.message}. Set the pins by hand in the panel.`);
        sel = {t: "port", b: d.port.split(".")[0], port: d.port.slice(d.port.indexOf(".") + 1), to}; render(); }
      return;
    }
    if (d.moved) return;
    const g = e.target.closest && e.target.closest("g[data-id]");
    if (!g || !svg.contains(g)) { sel = null; render(); return; }
    const id = g.dataset.id, now = Date.now(), dbl = lastClick.id === id && now - lastClick.t < 400;
    lastClick = {id, t: now};
    if (dbl && g.dataset.drill){ const dr = g.dataset.drill; lastClick = {}; sel = null;
      level = dr.startsWith("board:") ? {k: "board", b: dr.slice(6)} : {k: "part", b: level.b, ref: dr.slice(5)};
      render(); return; }
    sel = fromId(id); render(); };
}
function fromId(id){
  const [t, rest] = [id.slice(0, id.indexOf(":")), id.slice(id.indexOf(":") + 1)];
  if (t === "board") return {t: "board", b: rest};
  if (t === "p") return {t: "part", b: level.b, ref: rest};
  if (t === "f"){ openFolds.add(rest); return null; }
  if (t === "s") return {t: "sub", b: level.b, ref: level.ref, name: rest};
  if (t === "link") return {t: "link", i: +rest};
  if (t === "port"){ const k = rest.indexOf("."); return {t: "port", b: rest.slice(0, k), port: rest.slice(k + 1)}; }
  return null;
}

/* ================================================================ inspector */
function editor(where, code, readOnly, onChange){
  const el = $(where); if (!el) return null;
  if (!window.QuirketCM){ el.outerHTML = `<pre class="mono">${esc(code)}</pre>`; return null; }
  const ed = window.QuirketCM.create(el, code, readOnly, onChange); editors.push(ed); return ed;
}
function paramTable(c, inst){
  if (!c.params.length) return '<p class="note">No parameters declared as Param.</p>';
  const vals = inst?.params || {};
  return `<table><tr><th>Name</th><th>Value</th><th>Unit</th><th>Source</th></tr>${c.params.map(q => `<tr><td>${esc(q.name)}</td><td class="num">${fmt(vals[q.name] ?? q.value)}</td><td>${esc(q.unit)}</td><td class="sub">${esc(q.description)}</td></tr>`).join("")}</table>`;
}
function pinTable(pins, head = ["Pin", "Net"]){
  return `<table><tr><th>${head[0]}</th><th>${head[1]}</th></tr>${Object.entries(pins).sort((a, b) => nat(a[0], b[0])).map(([k, v]) => `<tr><td>${esc(k)}</td><td${isRail(v) ? ' class="sub"' : ""}>${esc(v)}</td></tr>`).join("")}</table>`;
}
let codeEdit = null;  // {file, text} while a project block file is being edited
function classSection(clsName, inst, noParams){
  const c = M.classes[clsName]; if (!c) return "";
  return `<h3>${esc(c.name)}</h3>${c.doc ? `<p class="note">${esc(c.doc)}</p>` : ""}${noParams ? "" : `<h3>Parameters</h3>${paramTable(c, inst)}`}
    <h3>Code · <span class="mono" style="text-transform:none">${esc(c.file)}</span></h3>
    <div class="editor" id="ed-${esc(c.name)}"></div>
    ${c.editable ? `<div class="row"><button class="btn pri" data-save="${esc(c.name)}">Save ${esc(c.file)}</button><span class="note">This file belongs to the project.</span></div>`
      : '<p class="note">Library code (read-only). To change it for this board, write a project block.</p>'}`;
}
function mountClass(clsName){
  const c = M.classes[clsName]; if (!c) return;
  let text = c.source;
  editor("ed-" + c.name, c.source, !c.editable, t => text = t);
  const b = document.querySelector(`[data-save="${CSS.escape(c.name)}"]`);
  if (b) b.onclick = async () => { try { await api("save_source", {file: c.file, code: text}); toast(`Saved ${c.file}`, true); await reload(); } catch (e) { toast(e.message); } };
}
function inspector(){
  editors = [];
  const el = $("insp"); const mounts = [];
  let h = "";
  if (tab === "Results"){ el.innerHTML = runInspector(); if ($("mkreport")) $("mkreport").onclick = makeReport; return; }
  if (tab === "Import" || tab === "Tests"){ el.innerHTML = sideHelp(); return; }
  if (!sel){
    if (M.kind === "none" || !M.boards.length){ el.innerHTML = sideHelp(); return; }
    if (level.k === "system" && tab === "System"){
      h = `<h2>${esc(M.name)}</h2><p class="sub">${plural(M.boards.length, "board")}, ${plural(M.links.length, "link")}. Click a board, a port or a link; double-click a board to go inside.</p>
        <h3>Boards</h3><table>${M.boards.map(b => `<tr class="rowsel" data-b="${esc(b.name)}"><td>${esc(b.name)}</td><td class="sub">${esc(b.kind)}</td><td class="num">${plural(Object.keys(b.ports || {}).length, "port")}</td></tr>`).join("")}</table>`;
    } else {
      const b = board(level.b) || M.boards[0];
      h = boardSummary(b) + boardSettings(b) + '<p class="note">Click a part or block to inspect it.</p>';
      el.innerHTML = h; mountBoardSettings(b); bindLayoutButtons(el);
      return;
    }
    el.innerHTML = h;
    el.querySelectorAll("[data-b]").forEach(e => e.onclick = () => { sel = {t: "board", b: e.dataset.b}; render(); });
    return;
  }
  if (sel.t === "board"){ const b = board(sel.b);
    h = boardSummary(b) + boardSettings(b) + `<div class="row"><button class="btn pri" id="goin">Open this board</button></div>`; mounts.push(() => mountBoardSettings(b)); }
  else if (sel.t === "part"){
    const p = part(sel.b, sel.ref); if (!p){ sel = null; return inspector(); }
    const code = p.origin === "code", pcbOnly = p.origin === "pcb";
    const desc = code && p.kind !== "fixture" ? "Defined by the board's Python code."
      : pcbOnly ? (p.kind === "skipped" ? "On the PCB only: a mechanical part, not simulated." : "On the PCB but not in the board's Python code, so it is not simulated. Add it to the board's code to include it.")
      : KDESC[p.kind] || "";
    h = `<h2>${esc(p.ref)} <span class="sub" style="font-weight:400">${esc(p.value)}</span></h2>${chip(p.kind)}
      <p class="note">${esc(desc)}</p>
      <table><tr><td class="sub">Board</td><td>${esc(sel.b)}</td></tr><tr><td class="sub">Type</td><td style="color:${tcol(p.type)}">${esc(typeLabel(p.type))}</td></tr>
      ${p.footprint || p.footprint_ref ? `<tr><td class="sub">Footprint</td><td>${esc(p.footprint || p.footprint_ref)}</td></tr>` : ""}
      ${p.mpn ? `<tr><td class="sub">MPN</td><td>${esc(p.mpn)}</td></tr>` : ""}
      ${p.datasheet && p.datasheet !== "~" ? `<tr><td class="sub">Datasheet</td><td class="mono" style="word-break:break-all">${esc(p.datasheet)}</td></tr>` : ""}
      ${code || pcbOnly ? "" : `<tr><td class="sub">Mapping rule</td><td>${esc(p.rule || "none")}</td></tr>`}
      ${p.flag ? `<tr><td class="sub">Note</td><td>${esc(p.flag)}</td></tr>` : ""}
      ${p.blocks.length ? `<tr><td class="sub">Blocks</td><td>${p.blocks.map(b => esc(b.name) + " (" + esc(b.cls) + ")").join(", ")}</td></tr>` : ""}</table>
      ${board(sel.b)?.pcb && p.pcb ? `<div class="row"><button class="btn" data-layout="${esc(sel.b)}" data-ref="${esc(p.footprint_ref || p.ref)}">Show ${esc(p.footprint_ref || p.ref)} on the board</button></div>` : ""}`;
    const mapped = (board(sel.b)?.models || {})[p.ref] !== undefined;
    if (pcbOnly){}
    else if (p.kind === "needs" || p.kind === "fixture" || mapped || modelOpen === sel.b + "." + p.ref){ h += needsPanel(p); mounts.push(() => mountNeeds(p)); }
    else if (p.kind !== "port" && !code) h += `<p class="note"><button class="btn" id="chmodel">Give ${esc(p.ref)} a different model</button></p>`;
    if (p.kind === "port"){ h += connectPanel(sel.b, p.ref); mounts.push(() => mountConnect(sel.b, p.ref)); }
    const pinsHtml = `<h3>Pins</h3>${pinTable(p.pins)}`;
    const one = p.blocks.length && new Set(p.blocks.map(x => x.cls)).size === 1;  // a part's params reach each of its blocks
    const c1 = one ? M.classes[p.blocks[0].cls] : null;
    if (c1 && c1.params.length && p.kind !== "fixture"){ h += partParams(sel.b, p, c1); mounts.push(() => mountPartParams(sel.b, p, c1)); }
    h += pinsHtml;
    if (p.blocks.length === 1){ h += classSection(p.blocks[0].cls, p.blocks[0], !!(c1 && c1.params.length)); mounts.push(() => mountClass(p.blocks[0].cls)); }
    else if (p.blocks.length > 1) h += `<p class="note">${p.blocks.length} blocks${one ? ` of ${esc(p.blocks[0].cls)}` : ""}: double-click the part to see each one and its code.</p>`;
  } else if (sel.t === "sub"){
    const blk = part(sel.b, sel.ref)?.blocks.find(x => x.name === sel.name);
    if (!blk){ sel = null; return inspector(); }
    h = `<h2>${esc(blk.name)}</h2>${chip("library")}
      <p class="note">One of the blocks of ${esc(sel.ref)}.</p>
      <h3>Pins</h3>${pinTable(blk.nets)}` + classSection(blk.cls, blk);
    mounts.push(() => mountClass(blk.cls));
  } else if (sel.t === "port"){
    h = `<h2>${esc(sel.b)}.${esc(sel.port)}</h2>${chip("port")}<p class="note">${esc(KDESC.port)}</p>` + connectPanel(sel.b, sel.port);
    mounts.push(() => mountConnect(sel.b, sel.port));
  } else if (sel.t === "link"){
    const l = M.links[sel.i]; if (!l){ sel = null; return inspector(); }
    const via = l.via ? (l.via.block ? `${l.via.block}, pairs ${JSON.stringify(l.via.pairs)}${l.via.length ? `, ${l.via.length} m` : ""}` : `S-parameters ${l.via.touchstone}`) : "direct (pins joined)";
    h = `<h2>Link ${sel.i + 1}</h2>${chip("link")}<table><tr><td class="sub">From</td><td>${esc(l.from)}</td></tr><tr><td class="sub">To</td><td>${esc(l.to)}</td></tr><tr><td class="sub">Through</td><td>${esc(via)}</td></tr></table>
      <h3>Pin map</h3>${pinTable(l.pins, [l.from + " pin", l.to + " pin"])}
      ${l.unmatched.from.length || l.unmatched.to.length ? `<p class="note">Not linked: ${esc(l.from)} pins ${esc(l.unmatched.from.join(", ") || "none")}; ${esc(l.to)} pins ${esc(l.unmatched.to.join(", ") || "none")}.</p>` : '<p class="note">Every pin is linked.</p>'}
      <div class="row"><button class="btn bad" id="unlink">Remove this link</button></div>`;
    if (l.blocks.length){ const c = M.via_classes?.[l.blocks[0]] || l.via?.block; if (c && M.classes[c]){ h += classSection(c, null); mounts.push(() => mountClass(c)); } }
  }
  el.innerHTML = h;
  bindLayoutButtons(el);
  if ($("chmodel")) $("chmodel").onclick = () => { modelOpen = sel.b + "." + sel.ref; inspector(); };
  if ($("goin")) $("goin").onclick = () => { level = {k: "board", b: sel.b}; sel = null; tab = "System"; render(); };
  if ($("unlink")) $("unlink").onclick = async () => { try { await api("remove_link", {index: sel.i}); sel = null; toast("Link removed", true); await reload(); } catch (e) { toast(e.message); } };
  mounts.forEach(f => f());
}
/* ---------------------------------------------------------------- settings in the inspector */
const raw = v => v === undefined || v === null ? "" : typeof v === "string" ? v : JSON.stringify(v);
function partParams(bname, p, c){
  const ov = (board(bname)?.overrides || {})[p.ref] || {};
  return `<h3>Parameters</h3><p class="note">Blank uses the block's value (its source in the last column). A value typed here overrides it for ${esc(p.ref)} only and is saved in quirket.toml as <span class="mono">[params.${esc(p.ref)}]</span>.</p>
    <table class="form"><tr><th>Name</th><th>Value</th><th>Unit</th><th>Source</th></tr>${c.params.map(q => `<tr><td>${esc(q.name)}</td><td><input class="txt small" data-pp="${esc(q.name)}" value="${esc(raw(ov[q.name]))}" placeholder="${esc(raw(q.value))}"${q.name in ov ? ' style="border-color:var(--acc)"' : ""}></td><td>${esc(q.unit)}</td><td class="sub">${esc(q.description)}</td></tr>`).join("")}</table>
    <div class="row"><button class="btn pri" id="ppsave">Save parameters</button><span class="note err" id="pperr"></span></div>`;
}
function mountPartParams(bname, p, c){
  $("ppsave").onclick = async () => {
    const ov = (board(bname)?.overrides || {})[p.ref] || {}, values = {};
    document.querySelectorAll("[data-pp]").forEach(i => { const k = i.dataset.pp, v = i.value.trim();
      if (v !== raw(ov[k])) values[k] = v; });
    if (!Object.keys(values).length){ toast("No changes", true); return; }
    try { await api("set_part_params", {board: M.kind === "system" ? bname : "", ref: p.ref, values}); toast(`Saved parameters of ${p.ref}`, true); await reload(); }
    catch (e) { $("pperr").textContent = e.message; }
  };
  void c;
}
function boardSettings(b){
  let h = "";
  if (b.kind === "python"){
    const rows = Object.entries(b.params || {});
    h += `<h3>Board parameters</h3><p class="note">Passed to <span class="mono">${esc(b.source)}</span>. Values are read as TOML: numbers, true/false, "text", [lists].</p>
      <table class="form" id="bpt">${rows.map(([k, v]) => `<tr><td><input class="txt small" data-bk value="${esc(k)}"></td><td><input class="txt" data-bv value="${esc(typeof v === "string" ? JSON.stringify(v) : raw(v))}"></td></tr>`).join("")}
      <tr><td><input class="txt small" data-bk placeholder="new name"></td><td><input class="txt" data-bv placeholder="value"></td></tr></table>
      <div class="row"><button class="btn pri" id="bpsave">Save and rebuild</button><span class="note err" id="bperr"></span></div>`;
  }
  if (b.kind === "project" || b.kind === "kicad"){
    const sup = b.supplies || [];
    h += `<h3>Supplies</h3><p class="note">Ideal sources from a net to ground. ${b.kind === "project" ? "Saved in the board's own quirket.toml." : "Saved in this board's table in the workspace."}</p>
      <table class="form" id="supt"><tr><th>Name</th><th>Net</th><th>Volts</th><th></th></tr>${[...sup, {}].map((x, i) => `<tr><td><input class="txt small" data-sn value="${esc(x.name || "")}" placeholder="${i === sup.length ? "new, e.g. V3" : ""}"></td><td><input class="txt small" data-snet value="${esc(x.net || "")}" list="boardnets"></td><td><input class="txt small" data-sv value="${esc(raw(x.volts))}"></td><td>${i < sup.length ? `<button class="btn bad" data-sdel="${i}" title="Remove">×</button>` : ""}</td></tr>`).join("")}</table>
      <datalist id="boardnets">${[...new Set(b.parts.flatMap(p => Object.values(p.pins)))].filter(n => n && !n.startsWith("unconnected")).sort(nat).map(n => `<option value="${esc(n)}">`).join("")}</datalist>
      <div class="row"><button class="btn pri" id="supsave">Save supplies</button><span class="note err" id="superr"></span></div>`;
  }
  return h;
}
function mountBoardSettings(b){
  if ($("bpsave")) $("bpsave").onclick = async () => {
    const params = {}, ks = [...document.querySelectorAll("[data-bk]")], vs = [...document.querySelectorAll("[data-bv]")];
    ks.forEach((k, i) => { if (k.value.trim() && vs[i].value.trim()) params[k.value.trim()] = vs[i].value.trim(); });
    try { await api("set_board_params", {board: b.name, params}); toast(`Saved parameters of ${b.name}`, true); await reload(); }
    catch (e) { $("bperr").textContent = e.message; }
  };
  if ($("supsave")){
    const rows = () => [...document.querySelectorAll("#supt tr")].slice(1).map(tr => ({name: tr.querySelector("[data-sn]").value.trim(), net: tr.querySelector("[data-snet]").value.trim(), volts: tr.querySelector("[data-sv]").value.trim()}));
    const save = async list => {
      try { await api("set_supplies", {board: M.kind === "system" ? b.name : "", supplies: list.filter(x => x.name || x.net).map(x => ({...x, volts: parseFloat(x.volts)}))});
        toast(`Saved supplies of ${b.name}`, true); await reload(); }
      catch (e) { $("superr").textContent = e.message; }
    };
    $("supsave").onclick = () => save(rows());
    document.querySelectorAll("[data-sdel]").forEach(x => x.onclick = () => save(rows().filter((_r, i) => i !== +x.dataset.sdel)));
  }
}
function boardSummary(b){
  if (!b) return "";
  const cnt = {}; b.parts.forEach(p => cnt[p.kind] = (cnt[p.kind] || 0) + 1);
  return `<h2>${esc(b.name)}</h2><p class="sub">${esc(b.kind === "touchstone" ? "S-parameter" : b.kind)} board${b.source ? ` · <span class="mono" title="${esc(b.source)}">${esc(shortPath(b.source))}</span>` : ""}</p>
    ${(b.unfilled_zones || []).length ? `<p class="note warn">${plural(b.unfilled_zones.length, "zone")} in the PCB file ${b.unfilled_zones.length > 1 ? "are" : "is"} not filled, so that copper is missing from board-copper runs: ${b.unfilled_zones.map(z => esc(`${z.net} on ${z.layers.join(", ")}`)).join("; ")}. Fill zones in KiCad (B) and save the file.</p>` : ""}
    ${b.touchstone ? `<p class="note">${b.touchstone.ports} ports, ${b.touchstone.points} points from ${fmt(b.touchstone.fmin)}Hz to ${fmt(b.touchstone.fmax)}Hz. Each port is one pin ("1") against ground.</p>` : ""}
    ${b.parts.length ? `<h3>Components by how they are modelled</h3><table>${Object.entries(cnt).map(([k, v]) => `<tr><td>${chip(k)}</td><td class="num">${v}</td></tr>`).join("")}</table>` : ""}
    ${b.parts.length ? `<h3>Components by type</h3><table>${Object.entries(b.parts.reduce((m, p) => (m[p.type] = (m[p.type] || 0) + 1, m), {})).sort((a, c) => c[1] - a[1]).map(([t, v]) => `<tr><td style="color:${tcol(t)}">${esc(typeLabel(t))}</td><td class="num">${v}</td></tr>`).join("")}</table>` : ""}
    <h3>Ports</h3>${Object.keys(b.ports || {}).length ? `<table>${Object.entries(b.ports).sort((a, c) => nat(a[0], c[0])).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="sub">${plural(Object.keys(v).length, "pin")}</td></tr>`).join("")}</table>` : '<p class="note">None.</p>'}
    ${b.pcb ? `<h3>Files</h3><p class="mono">${esc(shortPath(b.pcb))}</p>${b.sch ? `<p class="mono">${esc(shortPath(b.sch))}</p>` : ""}
      <div class="row"><button class="btn" data-layout="${esc(b.name)}">Open the board layout</button><span class="note">The copper from the PCB file: hover a track for its impedance, delay and resistance.</span></div>` : ""}`;
}
/* the real board (its .kicad_pcb) in the viewer, before or without a run (M7 stage H) */
async function boardView(bname, ref){
  const b = board(bname);
  if (!b || !b.pcb) { toast("This board has no PCB file"); return; }
  const m = $("modal");
  m.innerHTML = `<div class="dlg board"><div class="pad row"><b>${esc(bname)}</b><span class="note">${ref ? `${esc(ref)} is outlined. ` : ""}Board: pick Trace impedance, delay or resistance to colour the tracks. The first time, each track's cross-section is solved (a few minutes on a large board) and saved for later.</span><span class="grow"></span><button class="btn" id="bvclose">Close</button></div><div class="pad sub" id="bvwait">Reading ${esc(shortPath(b.pcb))}…</div></div>`;
  m.hidden = false;
  $("bvclose").onclick = () => { m.hidden = true; m.innerHTML = ""; };
  try {
    const res = await fetch("/api/load", {method: "POST", headers: {...H, "Content-Type": "application/json"}, body: JSON.stringify({path: b.pcb, board: true})});
    const j = await res.json(); if (j.error) throw new Error(j.error);
    for (let i = 0; i < 240; i++){
      const st = await (await fetch("/api/status")).json();
      if (st.state === "ready") break;
      if (st.state === "error") throw new Error(st.message);
      await new Promise(ok => setTimeout(ok, 250));
    }
    viewerRun = null;  // the viewer now shows this board, not a run
    if (m.hidden || !$("bvwait")) return;
    $("bvwait").outerHTML = `<iframe src="/?${ref ? "focus=" + encodeURIComponent(ref) : ""}" title="Board layout of ${esc(bname)}"></iframe>`;
  } catch (e) { if ($("bvwait")) $("bvwait").textContent = e.message; }
}
function bindLayoutButtons(el){
  el.querySelectorAll("[data-layout]").forEach(e => e.onclick = () => boardView(e.dataset.layout, e.dataset.ref || ""));
}

/* ---------------------------------------------------------------- give a part a model */
let needsTab = "write", LIBPARTS = null, spPorts = 2, modelOpen = null;
const NT = [["write", "Write a block"], ["file", "Import a block file"], ["part", "Library part"], ["sparams", "S-parameter file"], ["covered", "Inside another part's model"], ["skip", "Leave it out"]];
function modelText(ent){
  if (ent === "skip") return "left out of the simulation";
  if (typeof ent === "string") return `block ${ent}`;
  if (ent.skip !== undefined) return `left out: ${ent.skip}`;
  if (ent.covered_by) return `inside ${ent.covered_by}'s model`;
  if (ent.part) return `library part ${ent.part}`;
  if (ent.touchstone) return `S-parameters ${shortPath(ent.touchstone)}${ent.ports ? ", " + Object.entries(ent.ports).map(([k, v]) => `port ${k} on pin ${v}`).join(", ") : ", ports on the pins the file's header states (else port k on pin k)"}`;
  if (ent.block) return `block ${ent.block}`;
  return JSON.stringify(ent);
}
function needsPanel(p){
  const ent = (board(sel.b)?.models || {})[p.ref];
  const pins = Object.keys(p.pins).sort(nat);
  const note = {write: "A template from the part's pins. Fill in <code>build</code> (analog insides) and <code>process</code> (digital behaviour); cite the datasheet revision for every Param.",
    file: "Pick a .py file that defines a Block class; it is copied into the project's blocks/ folder.",
    part: "Use an entry of Quirket's part library for this part, whatever its value field says (each entry cites its datasheet). Pins are wired by number.",
    sparams: "Model the part by a Touchstone file: each port sits between the pin you give and ground. S-parameter blocks work in S-parameter and comms tests, not in transient runs.",
    covered: "The part is already inside another part's model, for example an S-parameter file measured on an eval board that carries this part. Across ground or a supply it is left out; in series its two nets become one node at the far side of the other part.",
    skip: "Leave the part out of the simulation on purpose; the reason is kept in quirket.toml and shown in the parts list."}[needsTab];
  let body = "";
  if (needsTab === "write" || needsTab === "file") body = `${needsTab === "file" ? '<div class="row"><input type="file" id="pyfile" accept=".py"></div>' : ""}
    <div class="row"><span class="sub">File</span><input class="txt grow" id="bfile"><span class="sub">Class</span><input class="txt" id="bcls" size="16"></div>
    <div class="editor short" id="ed-new"></div>
    <div class="row"><button class="btn pri" id="bsave">Save and map ${esc(p.ref)} to it</button></div>`;
  else if (needsTab === "part") body = `<div class="row"><select class="txt grow" id="lpart"><option value="">Loading the library…</option></select></div><p class="note" id="lpdesc"></p>
    <div class="row"><button class="btn pri" id="msave">Use this part for ${esc(p.ref)}</button></div>`;
  else if (needsTab === "sparams") body = `<div class="row"><input class="txt grow" id="spfile" placeholder="file.s2p, relative to the workspace" value="${esc(ent && ent.touchstone ? ent.touchstone : "")}"><button class="btn" data-browse="spfile">Browse…</button></div>
    <table class="form">${Array.from({length: spPorts}, (_x, k) => `<tr><td class="sub">Port ${k + 1} on pin</td><td><select class="txt" data-spp="${k + 1}">${pins.map(q => `<option${(ent?.ports?.[k + 1] ?? pins[k]) === q ? " selected" : ""} value="${esc(q)}">${esc(q)} · ${esc(p.pins[q] || "not connected")}</option>`).join("")}</select></td></tr>`).join("")}</table>
    <div class="row"><button class="btn" id="spmore">One more port</button>${spPorts > 1 ? '<button class="btn" id="spless">One port less</button>' : ""}<button class="btn pri" id="msave">Use this file for ${esc(p.ref)}</button></div>
    <div id="spinfo"></div>`;
  else if (needsTab === "covered"){
    const mine = new Set(Object.values(p.pins));  // parts that share a net with this one first
    const others = (board(sel.b)?.parts || []).filter(q => q.ref !== p.ref && q.blocks.length)
      .sort((a, b) => (Object.values(b.pins).some(n => mine.has(n)) - Object.values(a.pins).some(n => mine.has(n))) || nat(a.ref, b.ref));
    body = `<div class="row"><span class="sub">Inside</span><select class="txt grow" id="covby">${others.map(q => `<option value="${esc(q.ref)}"${ent?.covered_by === q.ref ? " selected" : ""}>${esc(q.ref)} · ${esc(q.value)}</option>`).join("")}</select></div>
    <div class="row"><button class="btn pri" id="msave">${esc(p.ref)} is inside this part's model</button></div>`;
  }
  else body = `<div class="row"><input class="txt grow" id="skipwhy" placeholder="Why (optional), e.g. modelled on its own board"></div>
    <div class="row"><button class="btn pri" id="msave">Leave ${esc(p.ref)} out</button></div>`;
  return `<h3>${ent ? "Model set in this project" : "Give this part a model"}</h3>
    ${ent ? `<p class="note">${esc(p.ref)}: ${esc(modelText(ent))}. <button class="btn" id="munmap">Remove (back to the automatic match)</button></p><h3>Change it</h3>` : ""}
    <div class="tabs2">${NT.map(([k, l]) => `<button data-nt="${k}" class="${needsTab === k ? "on" : ""}">${l}</button>`).join("")}</div>
    <p class="note">${note}</p>${body}<p class="note err" id="berr"></p>`;
}
async function mountNeeds(p){
  const b = sel.b;
  const bArg = M.kind === "system" ? b : "";
  document.querySelectorAll("[data-nt]").forEach(e => e.onclick = () => { needsTab = e.dataset.nt; inspector(); });
  const done = async (r, what) => { toast(`${p.ref} now ${what}`, true); await reload(); void r; };
  const fail = e => { $("berr").textContent = e.message; };
  if ($("munmap")) $("munmap").onclick = async () => { try { await done(await api("map_part", {board: bArg, ref: p.ref, kind: "none"}), "uses the automatic match"); } catch (e) { fail(e); } };
  if (needsTab === "part"){
    try { LIBPARTS ??= (await api("parts")).parts; } catch (e) { fail(e); return; }
    const s = $("lpart"); if (!s) return;
    s.innerHTML = LIBPARTS.map(x => `<option value="${esc(x.name)}">${esc(x.name)}</option>`).join("");
    const show = () => { const x = LIBPARTS.find(y => y.name === s.value); $("lpdesc").textContent = x ? `${x.description} (matches ${x.patterns.join(", ")})` : ""; };
    s.onchange = show; show();
    $("msave").onclick = async () => { try { await done(await api("map_part", {board: bArg, ref: p.ref, kind: "part", part: s.value}), `uses library part ${s.value}`); } catch (e) { fail(e); } };
    return;
  }
  if (needsTab === "sparams"){
    document.querySelectorAll("#insp [data-browse]").forEach(x => x.onclick = () => browse(x.dataset.browse, false));
    // what the file says about itself: its header comments and the pin-out they state
    const info = async () => {
      let file = $("spfile").value.trim(); const box = $("spinfo"); if (!box) return;
      if (M.root && file.startsWith(M.root + "/")) file = file.slice(M.root.length + 1);
      if (!file){ box.innerHTML = ""; return; }
      let t; try { t = await api("touchstone?file=" + encodeURIComponent(file)); } catch (e) { box.innerHTML = `<p class="note err">${esc(e.message)}</p>`; return; }
      const po = Object.entries(t.pinout);
      const fits = po.length === t.ports && po.every(([, pin]) => p.pins[pin] !== undefined);
      box.innerHTML = `<p class="note">${esc(shortPath(t.file))}: ${t.ports} ports, ${fmtHz(t.fmin)} to ${fmtHz(t.fmax)}, ${t.points} points.
        ${po.length ? `The file's header says ${po.map(([k, v]) => `port ${esc(k)} is pin ${esc(v)}`).join(", ")}.` : "The header states no pin-out; check the vendor's documentation for which port is which pin."}</p>
        ${fits ? `<div class="row"><button class="btn" id="sppin">Use the file's pin-out</button></div>` : po.length ? `<p class="note err">That pin-out does not fit ${esc(p.ref)}'s pins.</p>` : ""}
        ${t.header.length ? `<details><summary class="sub">Header of the file</summary><pre class="mono" style="white-space:pre-wrap;font-size:11px">${esc(t.header.join("\n"))}</pre></details>` : ""}`;
      const apply = () => po.forEach(([k, v]) => { const sel_ = document.querySelector(`[data-spp="${k}"]`); if (sel_) sel_.value = v; });
      if (fits) $("sppin").onclick = () => { if (spPorts !== t.ports){ spPorts = t.ports; inspector(); } else apply(); };
      // a [blocks] entry without ports uses the header's pin-out: show what is in use
      const ent = (board(sel.b)?.models || {})[p.ref];
      if (fits && ent?.touchstone && !ent.ports && spPorts === t.ports) apply();
    };
    $("spfile").onchange = info; info();
    $("spmore").onclick = () => { spPorts++; inspector(); };
    if ($("spless")) $("spless").onclick = () => { spPorts--; inspector(); };
    $("msave").onclick = async () => {
      const ports = {}; document.querySelectorAll("[data-spp]").forEach(x => ports[x.dataset.spp] = x.value);
      let file = $("spfile").value.trim();
      if (M.root && file.startsWith(M.root + "/")) file = file.slice(M.root.length + 1);
      try { await done(await api("map_part", {board: bArg, ref: p.ref, kind: "touchstone", file, ports}), `uses ${shortPath(file)}`); } catch (e) { fail(e); }
    };
    return;
  }
  if (needsTab === "covered"){
    $("msave").onclick = async () => { const by = $("covby").value; try { await done(await api("map_part", {board: bArg, ref: p.ref, kind: "covered", by}), `is inside ${by}'s model`); } catch (e) { fail(e); } };
    return;
  }
  if (needsTab === "skip"){
    $("msave").onclick = async () => { try { await done(await api("map_part", {board: bArg, ref: p.ref, kind: "skip", reason: $("skipwhy").value}), "is left out"); } catch (e) { fail(e); } };
    return;
  }
  let text = "";
  try {
    const t = await api(`template?board=${encodeURIComponent(b)}&ref=${encodeURIComponent(p.ref)}`);
    $("bfile").value = t.file; $("bcls").value = t.cls; text = needsTab === "write" ? t.code : "";
  } catch (e) { fail(e); }
  let ed = editor("ed-new", text, false, x => text = x);
  if ($("pyfile")) $("pyfile").onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    text = await f.text();
    $("bfile").value = "blocks/" + f.name;
    const m = text.match(/^class\s+(\w+)\s*\(/m); if (m) $("bcls").value = m[1];
    $("ed-new").innerHTML = ""; ed = editor("ed-new", text, false, x => text = x);
  };
  $("bsave").onclick = async () => {
    try {
      const r = await api("save_block", {board: b, ref: p.ref, file: $("bfile").value, cls: $("bcls").value, code: text});
      toast(`Saved ${r.file}; ${p.ref} now uses ${r.spec}`, true); await reload();
    } catch (e) { fail(e); }
  };
  void ed;
}

/* ---------------------------------------------------------------- connect a port */
function connectPanel(bname, port){
  if (M.kind !== "system")
    return `<h3>Connect</h3><p class="note">This project is one board. To link it to other boards, open a workspace folder on the Import step and import this board into it.</p>`;
  const key = bname + "." + port;
  const mine = M.links.map((l, i) => [l, i]).filter(([l]) => l.from === key || l.to === key);
  const others = M.boards.filter(b => b.name !== bname && Object.keys(b.ports || {}).length);
  return `${mine.length ? `<h3>Linked</h3><table>${mine.map(([l, i]) => `<tr class="rowsel" data-link="${i}"><td>${esc(l.from === key ? l.to : l.from)}</td><td class="sub">${l.via ? esc(l.via.block || "S-parameters") : "direct"}</td></tr>`).join("")}</table>` : ""}
    <h3>Add a link</h3>
    ${others.length ? `<table><tr><td class="sub">To board</td><td><select class="txt" id="lb">${others.map(b => `<option>${esc(b.name)}</option>`).join("")}</select></td></tr>
      <tr><td class="sub">Port</td><td><select class="txt" id="lp"></select></td></tr>
      <tr><td class="sub">Through</td><td><select class="txt" id="lv"><option value="direct">Direct (mated connectors)</option><option value="cable">Cable (twisted pairs)</option><option value="s">S-parameter file</option></select></td></tr>
      <tr id="lcab" hidden><td class="sub">Cable</td><td><div class="row"><input class="txt" id="llen" size="5" value="1.0"> m · pairs <input class="txt" id="lpairs" size="14" placeholder="1-2, 3-4"></div></td></tr>
      <tr id="lsp" hidden><td class="sub">File</td><td><input class="txt" id="lfile" placeholder="cable.s2p (in the workspace folder)"></td></tr></table>
      <h3>Pin map</h3><div id="lmap"></div>
      <div class="row"><button class="btn pri" id="lsave">Save link</button></div><p class="note err" id="lerr"></p>`
      : '<p class="note">Import another board with ports to link this one to it.</p>'}`;
}
function mountConnect(bname, port){
  document.querySelectorAll("[data-link]").forEach(e => e.onclick = () => { sel = {t: "link", i: +e.dataset.link}; render(); });
  if (!$("lb")) return;
  const mine = board(bname).ports[port] || {};
  const fillPorts = () => {
    const ob = board($("lb").value);
    $("lp").innerHTML = Object.keys(ob.ports).sort(nat).map(k => `<option>${esc(k)}</option>`).join("");
    fillMap();
  };
  const fillMap = () => {
    const other = board($("lb").value).ports[$("lp").value] || {};
    const opts = Object.keys(other).sort(nat);
    $("lmap").innerHTML = `<table><tr><th>${esc(port)} pin</th><th>Net here</th><th>${esc($("lb").value)}.${esc($("lp").value)} pin</th></tr>${Object.entries(mine).sort((a, b) => nat(a[0], b[0])).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="sub">${esc(v)}</td><td><select class="txt" data-pin="${esc(k)}"><option value="">not linked</option>${opts.map(o => `<option${o === k ? " selected" : ""}>${esc(o)}</option>`).join("")}</select></td></tr>`).join("")}</table>`;
  };
  $("lb").onchange = fillPorts; $("lp").onchange = fillMap;
  $("lv").onchange = () => { $("lcab").hidden = $("lv").value !== "cable"; $("lsp").hidden = $("lv").value !== "s"; };
  if (sel && sel.to){ const [tb, tp] = [sel.to.split(".")[0], sel.to.slice(sel.to.indexOf(".") + 1)]; $("lb").value = tb; fillPorts(); $("lp").value = tp; fillMap(); }
  else fillPorts();
  $("lsave").onclick = async () => {
    const pins = {};
    document.querySelectorAll("[data-pin]").forEach(s => { if (s.value) pins[s.dataset.pin] = s.value; });
    let via = null;
    if ($("lv").value === "cable"){
      const pairs = $("lpairs").value.split(",").map(x => x.trim()).filter(Boolean).map(x => x.split(/[-\s]+/));
      via = {block: "TwistedPair", pairs, length: parseFloat($("llen").value)};
    } else if ($("lv").value === "s") via = {touchstone: $("lfile").value};
    try {
      await api("add_link", {from: bname + "." + port, to: $("lb").value + "." + $("lp").value, pins, via});
      toast("Link saved to quirket.toml", true); sel = {t: "port", b: bname, port}; await reload();
    } catch (e) { $("lerr").textContent = e.message; }
  };
}

function sideHelp(){
  return `<h3>How a project is built</h3><ol class="note" style="padding-left:18px">
    <li><b>Import:</b> open a workspace folder, then add boards: a KiCad project, a netlist, a Quirket project or a Touchstone file. Quirket reads which pins share a net.</li>
    <li><b>Parts:</b> simple parts are filled from Quirket's library. A part with no model asks for a block: write one here or import a .py file.</li>
    <li><b>System:</b> boards are blocks that contain blocks. Link a connector on one board to a connector on another, directly or through a cable. Zoom in to any block and read its code.</li>
    <li><b>Tests:</b> run the project and the checks it defines.</li>
    <li><b>Results:</b> waveforms on the board, analysis and reports.</li></ol>
    <p class="note">Everything the app changes is written to plain files (quirket.toml, blocks/*.py), so an editor, a script or Claude sees the same project.</p>`;
}

/* ================================================================ Import */
let START = {recent: [], examples: []};
/* what to do next, from the state of the project: one suggestion, always the earliest step not done */
function nextStep(){
  if (M.kind === "none") return null;
  if (!M.boards.length) return {text: "Add the first board below: a KiCad project, a netlist, a Quirket project or a Touchstone file.", tab: null};
  if (M.error) return {text: "The project does not build. Fix or remove the board named in the error.", tab: null};
  const needs = M.boards.reduce((n, b) => n + b.parts.filter(p => p.kind === "needs").length, 0);
  if (needs) return {text: `${plural(needs, "part")} ${needs === 1 ? "has" : "have"} no model yet. Give ${needs === 1 ? "it" : "them"} a block, or run without ${needs === 1 ? "it" : "them"}.`, tab: "Parts", go: "Go to Parts"};
  if (M.kind === "system" && M.boards.length > 1){
    const linked = new Set(M.links.flatMap(l => [l.from.split(".")[0], l.to.split(".")[0]]));
    const alone = M.boards.filter(b => !linked.has(b.name));
    if (alone.length) return {text: `${alone.map(b => b.name).join(", ")} ${alone.length === 1 ? "is" : "are"} not linked to any board. Drag from a port to a port on the System step.`, tab: "System", go: "Link boards"};
  }
  if (!RUNS.length) return {text: M.boards.every(b => b.kind === "touchstone") ? "Ready to run. S-parameters of the chain are a good first test." : "Ready to run. A transient run is a good first test.", tab: "Tests", go: "Go to Tests"};
  return {text: `${plural(RUNS.length, "run")} so far. See them on Results, or run another test.`, tab: "Results", go: "Go to Results"};
}
function nextBar(){
  const n = nextStep(); if (!n) return "";
  return `<div class="next"><b>Next</b><span>${esc(n.text)}</span>${n.tab && n.tab !== tab ? `<button class="btn pri" data-next="${n.tab}" style="margin-left:auto">${esc(n.go)}</button>` : ""}</div>`;
}
function mountNext(){ document.querySelectorAll("[data-next]").forEach(b => b.onclick = () => { tab = b.dataset.next; sel = null; level = M.kind === "system" ? {k: "system"} : level; vb = null; render(); }); }
function startCards(){
  const rec = START.recent.filter(r => !M.root || r.path !== M.root);
  return `${rec.length ? `<h3>Recent workspaces</h3><div class="cards">${rec.map(r => `<div class="card rowsel" data-openws="${esc(r.path)}"><b>${esc(r.name)}</b><p class="note mono" style="word-break:break-all">${esc(r.path)}</p></div>`).join("")}</div>` : ""}
    ${START.examples.length ? `<h3>Examples</h3><div class="cards">${START.examples.map(r => `<div class="card rowsel" data-openws="${esc(r.path)}"><b>${esc(r.name)}</b><p class="note">${esc(r.about)}</p></div>`).join("")}</div>` : ""}`;
}
function importPage(){
  const open = M.kind !== "none";
  return `<div class="page"><h2>${open ? "Import" : "Open a workspace"}</h2>
    <p class="sub">A workspace is a folder with a quirket.toml that lists its boards and the links between them. Open one, or pick an empty folder to start one.</p>
    <div class="row"><input class="txt grow" id="wpath" placeholder="Workspace folder" value="${esc(open ? M.root : "")}"><button class="btn" data-browse="wpath" data-dirs="1">Browse…</button><button class="btn pri" id="wopen">Open</button><button class="btn" id="wnew" title="Create the folder if it does not exist">New</button></div>
    ${nextBar()}
    ${open ? "" : startCards()}
    ${M.error ? `<p class="err">Could not build the project: ${esc(M.error)}</p><p class="note">Fix or remove the board below; the files are unchanged.</p>` : ""}
    ${open ? `<h3>Add a board</h3>
    <div class="drop" id="drop">Drop a KiCad project folder (or its files), a .net netlist or a Touchstone .sNp here.<br><span class="note">Dropped files are copied into this workspace under imports/.</span></div>
    <div class="row"><input class="txt grow" id="bpath" placeholder="Or a path: project folder, quirket.toml, .kicad_pro, .net or .sNp"><button class="btn" data-browse="bpath">Browse…</button><input class="txt" id="bname" placeholder="Name (optional)" size="14"><button class="btn pri" id="badd">Add board</button></div>
    ${M.kind === "project" ? '<p class="note">This folder is a single-board project. Boards are combined in a workspace folder of their own; each board keeps its folder.</p>' : ""}
    <h3>Boards</h3>
    ${M.boards.length ? `<div class="cards">${M.boards.map(b => {
      const needs = b.parts.filter(p => p.kind === "needs").length;
      return `<div class="card"><b>${esc(b.name)}</b> <span class="sub">${esc(b.kind)}</span><p class="note mono" style="word-break:break-all" title="${esc(b.source || "")}">${esc(shortPath(b.source))}</p>
        <p class="note">${plural(b.parts.length, "component")} · ${plural(Object.keys(b.ports || {}).length, "port")}${needs ? ` · <span style="color:var(--k-needs)">${needs} need a block</span>` : ""}</p>
        <div class="row"><button class="btn" data-goto="${esc(b.name)}">Show</button>${M.kind === "system" ? `<button class="btn bad" data-rm="${esc(b.name)}">Remove</button>` : ""}</div></div>`; }).join("")}</div>` : '<p class="note">None yet.</p>'}
    ${M.kind === "system" ? `<h3>Links</h3>${M.links.length ? `<table>${M.links.map((l, i) => `<tr><td>${esc(l.from)}</td><td class="sub">→</td><td>${esc(l.to)}</td><td class="sub">${l.via ? esc(l.via.block || "S-parameters") : "direct"}</td><td><button class="btn bad" data-unlink="${i}">Remove</button></td></tr>`).join("")}</table>` : '<p class="note">None yet. Link ports on the System step: click a port, pick the other board and port.</p>'}` : ""}` : ""}
    </div>`;
}
function mountImport(){
  mountNext();
  document.querySelectorAll("[data-openws]").forEach(c => c.onclick = () => { $("wpath").value = c.dataset.openws; openWs(false); });
  $("wopen").onclick = () => openWs(false);
  $("wnew").onclick = () => openWs(true);
  document.querySelectorAll("[data-browse]").forEach(b => b.onclick = () => browse(b.dataset.browse, !!b.dataset.dirs));
  if ($("badd")) $("badd").onclick = async () => {
    try { const r = await api("add_board", {source: $("bpath").value, name: $("bname").value}); toast(`Added board ${r.name}`, true); await reload(); }
    catch (e) { toast(e.message); }
  };
  document.querySelectorAll("[data-goto]").forEach(b => b.onclick = () => { tab = "System"; level = {k: "board", b: b.dataset.goto}; sel = null; vb = null; render(); });
  document.querySelectorAll("[data-rm]").forEach(b => b.onclick = async () => {
    try { await api("remove_board", {name: b.dataset.rm}); toast("Board removed from quirket.toml", true); await reload(); } catch (e) { toast(e.message); } });
  document.querySelectorAll("[data-unlink]").forEach(b => b.onclick = async () => {
    try { await api("remove_link", {index: +b.dataset.unlink}); await reload(); } catch (e) { toast(e.message); } });
  const d = $("drop"); if (!d) return;
  d.ondragover = e => { e.preventDefault(); d.classList.add("over"); };
  d.ondragleave = () => d.classList.remove("over");
  d.ondrop = async e => {
    e.preventDefault(); d.classList.remove("over");
    try {
      const files = await droppedFiles(e.dataTransfer);
      if (!files.length) throw new Error("nothing to import in what was dropped");
      $("status").textContent = `copying ${files.length} files…`;
      const top = files[0].path.split("/")[0], folder = files.every(f => f.path.split("/")[0] === top && f.path.includes("/")) ? top : (files[0].path.replace(/\.[^.]*$/, "") || "board");
      const payload = [];
      for (const f of files) payload.push({path: folder === top && f.path.includes("/") ? f.path.slice(top.length + 1) : f.path, data: await b64(f.file)});
      const up = await api("upload", {folder, files: payload});
      const r = await api("add_board", {source: up.dir});
      $("status").textContent = ""; toast(`Added board ${r.name}`, true); await reload();
    } catch (err) { $("status").textContent = ""; toast(err.message); }
  };
}
async function openWs(create){
  try { await api("open", {path: $("wpath").value, create}); sel = null; level = {k: "system"}; vb = null; testVals = {}; selRun = null; viewerRun = null;
    setHistory({undo: null, redo: null}); await reload(); if (M.boards.length && !M.error) tab = "System"; render(); }
  catch (e) { toast(e.message); }
}
async function droppedFiles(dt){
  const out = [], skip = /(^|\/)(\.|__pycache__|node_modules|.*-backups|runs\/)/;
  async function walk(entry, prefix){
    if (entry.isFile){ const f = await new Promise((ok, no) => entry.file(ok, no)); out.push({path: prefix + f.name, file: f}); return; }
    const rd = entry.createReader(); let batch;
    do { batch = await new Promise((ok, no) => rd.readEntries(ok, no)); for (const e of batch) await walk(e, prefix + entry.name + "/"); } while (batch.length);
  }
  const entries = [...dt.items].map(i => i.webkitGetAsEntry && i.webkitGetAsEntry()).filter(Boolean);
  if (entries.length) for (const e of entries) await walk(e, "");
  else for (const f of dt.files) out.push({path: f.name, file: f});
  return out.filter(f => !skip.test(f.path) && f.file.size < 50e6);
}
function b64(file){
  return new Promise((ok, no) => { const r = new FileReader(); r.onload = () => ok(String(r.result).split(",")[1] || ""); r.onerror = no; r.readAsDataURL(file); });
}
/* the project's quirket.toml files, as text: for stimulus, fixtures and anything without a form */
async function tomlEditor(which = 0){
  let d; try { d = await api("toml"); } catch (e) { toast(e.message); return; }
  const m = $("modal"), f = d.files[which] || d.files[0];
  let text = f.text;
  m.innerHTML = `<div class="dlg wide"><div class="pad row"><b>Edit</b>${d.files.length > 1 ? `<select class="txt" id="tsel">${d.files.map((x, i) => `<option value="${i}"${x === f ? " selected" : ""}>${esc(shortPath(x.path))}</option>`).join("")}</select>` : `<span class="mono">${esc(shortPath(f.path))}</span>`}
    <span class="note">Checked as TOML before it is saved; Undo puts the previous text back.</span></div>
    <div class="editor" id="ed-toml"></div>
    <div class="pad row"><button class="btn pri" id="tsave">Save</button><button class="btn" id="tclose">Close</button><span class="note err" id="terr"></span></div></div>`;
  m.hidden = false;
  editors = editors.filter(Boolean);
  editor("ed-toml", text, false, t => text = t);
  if ($("tsel")) $("tsel").onchange = e => tomlEditor(+e.target.value);
  $("tclose").onclick = () => { m.hidden = true; m.innerHTML = ""; };
  $("tsave").onclick = async () => {
    try { await api("save_toml", {file: f.path, text}); m.hidden = true; m.innerHTML = ""; toast(`Saved ${shortPath(f.path)}`, true); await reload(); }
    catch (e) { $("terr").textContent = e.message; }
  };
}
async function browse(target, dirsOnly, start){
  const m = $("modal");
  let d;
  try { const r = await fetch("/api/ls?path=" + encodeURIComponent(start ?? $(target).value ?? ""), {headers: H}); d = await r.json(); if (d.error) throw new Error(d.error); }
  catch (e) { if (start === undefined) return browse(target, dirsOnly, ""); toast(e.message); return; }
  m.innerHTML = `<div class="dlg"><div class="pad"><b>Choose ${dirsOnly ? "a folder" : "a board"}</b><div class="mono sub" style="word-break:break-all">${esc(d.path)}</div></div>
    <div class="list">${d.parent ? `<div data-p="${esc(d.parent)}" data-dir="1">⬑ ..</div>` : ""}${(d.drives || []).map(x => `<div data-p="${esc(x)}" data-dir="1">${esc(x)}</div>`).join("")}
    ${d.items.filter(i => !dirsOnly || ["dir", "project", "kicad"].includes(i.kind)).map(i => `<div data-p="${esc(i.path)}" ${["dir", "project", "kicad"].includes(i.kind) ? 'data-dir="1"' : ""}>${["dir", "project", "kicad"].includes(i.kind) ? "📁 " : ""}${esc(i.name)}<span class="tag${i.kind === "project" || i.kind === "kicad" ? " yes" : ""}">${esc({project: "Quirket project", kicad: "KiCad project", dir: ""}[i.kind] ?? i.kind)}</span></div>`).join("")}</div>
    <div class="pad row"><button class="btn pri" id="mpick">Use this folder</button><button class="btn" id="mclose">Cancel</button></div></div>`;
  m.hidden = false;
  m.querySelectorAll("[data-p]").forEach(e => e.onclick = () => {
    if (e.dataset.dir) browse(target, dirsOnly, e.dataset.p);
    else { $(target).value = e.dataset.p; m.hidden = true; }
  });
  $("mpick").onclick = () => { $(target).value = d.path; m.hidden = true; };
  $("mclose").onclick = () => m.hidden = true;
}

/* ================================================================ Parts */
function partsPage(){
  const all = M.boards.flatMap(b => b.parts.map(p => ({b: b.name, p})));
  const inBoard = all.filter(x => pboard === "all" || x.b === pboard);
  const cnt = {}; inBoard.forEach(x => cnt[x.p.kind] = (cnt[x.p.kind] || 0) + 1);
  const rows = inBoard.filter(x => pfilter === "all" || x.p.kind === pfilter);
  if (!all.length) return `<div class="page"><h2>Parts</h2><p class="note">${M.kind === "none" ? "Open a workspace on the Import step." : "No board with parts yet."}</p></div>`;
  return `<div class="page"><h2>Parts</h2><p class="sub">${inBoard.length} parts. Simple ones are filled from Quirket's library; a part with no model asks for a block. Click a part to see its code or give it a block.</p>
    <div class="row">${M.boards.length > 1 ? `<select class="txt" id="pb"><option value="all">All boards</option>${M.boards.filter(b => b.parts.length).map(b => `<option${pboard === b.name ? " selected" : ""}>${esc(b.name)}</option>`).join("")}</select>` : ""}
    <button class="btn${pfilter === "all" ? " pri" : ""}" data-f="all">All ${inBoard.length}</button>${Object.entries(cnt).map(([k, v]) => `<button class="btn${pfilter === k ? " pri" : ""}" data-f="${k}"><span class="dot" style="background:${col(k)}"></span>${esc(KIND[k] || k)} ${v}</button>`).join("")}</div>
    <table><tr>${M.boards.length > 1 ? "<th>Board</th>" : ""}<th>Ref</th><th>Value</th><th>Status</th><th>Rule</th><th>Blocks</th></tr>${rows.sort((a, c) => nat(a.b + a.p.ref, c.b + c.p.ref)).map(({b, p}) => `<tr class="rowsel${sel && sel.t === "part" && sel.ref === p.ref && sel.b === b ? " on" : ""}" data-r="${esc(p.ref)}" data-rb="${esc(b)}">${M.boards.length > 1 ? `<td class="sub">${esc(b)}</td>` : ""}<td>${esc(p.ref)}</td><td>${esc(p.value)}</td><td>${chip(p.kind)}</td><td class="sub">${esc(p.rule)}</td><td class="sub">${p.blocks.map(x => esc(x.cls)).join(", ")}</td></tr>`).join("")}</table></div>`;
}
function mountParts(){
  document.querySelectorAll("[data-f]").forEach(e => e.onclick = () => { pfilter = e.dataset.f; render(); });
  if ($("pb")) $("pb").onchange = e => { pboard = e.target.value; render(); };
  document.querySelectorAll("[data-r]").forEach(e => e.onclick = () => {
    sel = {t: "part", b: e.dataset.rb, ref: e.dataset.r};
    document.querySelectorAll("tr.on").forEach(x => x.classList.remove("on")); e.classList.add("on"); inspector(); });
}

/* ================================================================ Tests and Results */
let TESTS = null, RUNS = [], selRun = null, polling = null, viewerRun = null;
async function loadRuns(){ try { RUNS = (await api("runs")).runs; } catch (e) { RUNS = []; } }
/* the ends of the chain nobody has linked: the natural S-parameter ports of a cascade */
function openPorts(){
  if (M.kind !== "system") return [];
  const linked = new Set(M.links.flatMap(l => [l.from, l.to]));
  const out = [];
  try {
    const {L} = systemLayout();
    const order = [...M.boards].sort((a, b) => (L[a.name]?.x ?? 0) - (L[b.name]?.x ?? 0) || (L[a.name]?.y ?? 0) - (L[b.name]?.y ?? 0));
    for (const b of order) for (const [p, pins] of Object.entries(b.ports || {}).sort((x, y) => nat(x[0], y[0]))){
      const nets = Object.values(pins);
      if (!linked.has(b.name + "." + p) && nets.length === 1) out.push(nets[0].includes("/") ? nets[0] : b.name + "/" + nets[0]);
    }
  } catch (e) { return []; }
  return out;
}
function choicesOf(p){
  if (p.choices !== "benches") return p.choices;
  const B = M.benches || {list: {}}, d = B.default;
  const out = {"": d ? `The default (${d})` : "None: the board as built"};
  for (const n of Object.keys(B.list)) out[n] = n + (B.list[n].doc ? ` · ${B.list[n].doc}` : "");
  return out;
}
function testDefault(k, pk, p){
  if ((k === "sparams" || k === "verify_sparams" || k === "ber") && pk === "ports" && !p.default){
    const o = openPorts(); if (o.length >= 2) return k === "ber" ? [o[0], o[o.length - 1]].join(", ") : o.join(", "); }
  if (k === "compare" && (pk === "run_a" || pk === "run_b")){
    const tr = RUNS.filter(r => r.status === "done" && (r.files || []).includes("result.qres"));
    return tr[pk === "run_a" ? 1 : 0]?.id || "";
  }
  return p.default;
}
/* tests in the order that suits the project; a test that cannot run on it says why */
function testOrder(){
  const rfOnly = M.boards.length && M.boards.every(b => b.kind === "touchstone");
  const transientRuns = RUNS.filter(r => r.status === "done" && (r.files || []).includes("result.qres")).length;
  const why = k => rfOnly && ["transient", "verify", "compare"].includes(k) ? "Needs time-domain blocks; this project is S-parameter files only."
    : k === "compare" && transientRuns < 2 ? "Needs two finished transient runs." : "";
  const list = Object.entries(TESTS).map(([k, t]) => [k, t, why(k)]);
  return list.sort((a, b) => (a[2] ? 1 : 0) - (b[2] ? 1 : 0));
}
let testVals = {};  // what the user typed, kept across re-renders
function runCard(r){
  const pr = r.progress, frac = pr && pr.stop ? Math.min(1, pr.t / pr.stop) : null;
  const el = r.elapsed ?? 0;
  const eta = frac && frac > 0.02 ? Math.max(0, el / frac - el) : null;
  return `<div class="card runcard" id="runcard"><b>Running: ${esc(r.title)}</b> <span class="sub mono">${esc(r.id)}</span>
    <div class="progress${frac === null ? " indet" : ""}"><div style="width:${((frac ?? 0) * 100).toFixed(1)}%"></div></div>
    <div class="row"><span class="note">${frac !== null ? `simulated ${fmt(pr.t)}s of ${fmt(pr.stop)}s (${(frac * 100).toFixed(0)} %), ${pr.steps} steps · ` : ""}${el.toFixed ? el.toFixed(0) : el} s elapsed${eta !== null ? `, about ${eta < 90 ? eta.toFixed(0) + " s" : (eta / 60).toFixed(1) + " min"} left` : ""}</span>
    <button class="btn bad" id="cancelrun" style="margin-left:auto">Cancel run</button></div></div>`;
}
function runSettings(){
  const r = M.run || {};
  const F = [["stop", "Stop time (s)", "auto"], ["reltol", "Relative tolerance", "1e-3"], ["max_step", "Largest step (s)", "none"],
    ["method", "Integration (trap or gear2)", "trap"], ["abstol_v", "Voltage tolerance (V)", "1e-6"], ["abstol_i", "Current tolerance (A)", "1e-9"]];
  return `<div class="card"><b>Run settings</b><p class="note">The <span class="mono">[run]</span> table of quirket.toml, used by every run of this project. Blank uses the default shown.${M.boards[0]?.stop_auto ? ` Auto stop is ${fmt(M.boards[0].stop_auto)}s.` : ""}</p>
    <table class="form">${F.map(([k, l, d]) => `<tr><td class="sub">${l}</td><td><input class="txt" data-rs="${k}" value="${esc(raw(r[k]))}" placeholder="${d}" size="12"></td></tr>`).join("")}</table>
    <div class="row"><button class="btn pri" id="rssave">Save run settings</button><button class="btn" id="tomlopen2">Stimulus and more: edit quirket.toml</button></div><p class="note err" id="rserr"></p></div>`;
}
let benchSel = null, benchRows = null;  // the bench being edited and its drive rows
function benchCard(){
  const B = M.benches || {default: "", list: {}}, names = Object.keys(B.list);
  if (benchSel === null) benchSel = B.default || names[0] || "";
  const b = B.list[benchSel] || {doc: "", drive: {}, settle: 20e-6, stop: null, params: {}, fixtures: 0, stimulus: []};
  if (benchRows === null) benchRows = Object.entries(b.drive).map(([n, v]) => [n, typeof v === "number" ? String(v) : tomlInline(v)]);
  const extra = [Object.keys(b.params || {}).length ? `part settings for ${Object.keys(b.params).join(", ")}` : "",
    b.fixtures ? `${b.fixtures} fixture${b.fixtures > 1 ? "s" : ""}` : "", (b.stimulus || []).length ? `stimulus for ${b.stimulus.join(", ")}` : ""].filter(Boolean);
  return `<div class="card"><b>Test benches</b><p class="note">A test bench is the stimulus and starting state a test runs the board in, like a VHDL test bench: what drives which nets, how long the board settles before a frequency-domain test reads its state, and part settings or fixtures for the run. Every test above picks one. Drives: volts (<span class="mono">3.3</span>), or a table: <span class="mono">{ pwl = [[0, 0], [1e-6, 3.3]] }</span>, <span class="mono">{ clock = 10e6, high = 3.3 }</span>, <span class="mono">{ bits = "1011", rate = 1e6, high = 3.3 }</span>, <span class="mono">{ uart = "48 69", baud = 115200, high = 3.3 }</span> (or <span class="mono">prbs = 16</span>); options <span class="mono">low, delay, rise, duty</span>.</p>
    <div class="row"><select class="txt" id="bsel">${names.map(n => `<option value="${esc(n)}"${n === benchSel ? " selected" : ""}>${esc(n)}${n === B.default ? " (default)" : ""}</option>`).join("")}<option value=""${!names.includes(benchSel) ? " selected" : ""}>New bench…</option></select></div>
    <table class="form"><tr><td class="sub">Name</td><td><input class="txt" id="bname" value="${esc(benchSel)}" placeholder="e.g. band_L" size="18"></td></tr>
      <tr><td class="sub">What it does</td><td><input class="txt" id="bdoc" value="${esc(b.doc || "")}" size="40"></td></tr>
      <tr><td class="sub">Settle time (s)</td><td><input class="txt" id="bsettle" value="${esc(raw(b.settle))}" placeholder="20e-6" size="12"></td></tr>
      <tr><td class="sub">Stop time (s)</td><td><input class="txt" id="bstop" value="${esc(raw(b.stop))}" placeholder="the run's" size="12"></td></tr>
      <tr><td class="sub">Default</td><td><label><input type="checkbox" id="bdef"${benchSel && benchSel === B.default ? " checked" : ""}> Tests that name no bench use this one</label></td></tr></table>
    <table class="form" id="bdrives"><tr><td class="sub">Net</td><td class="sub">Drive</td><td></td></tr>${benchRows.map(([n, v], i) => `<tr><td><input class="txt" data-bnet="${i}" value="${esc(n)}" list="netlist" size="14"></td><td><input class="txt mono" data-bval="${i}" value="${esc(v)}" size="34"></td><td><button class="btn" data-bdel="${i}" title="Remove this drive">×</button></td></tr>`).join("")}</table>
    <div class="row"><button class="btn" id="badd">Add a drive</button><button class="btn pri" id="bsave">Save bench</button></div>
    ${extra.length ? `<p class="note">Also in this bench: ${esc(extra.join("; "))}. Edit those in quirket.toml.</p>` : ""}<p class="note err" id="berr"></p></div>`;
}
function tomlInline(v){
  if (Array.isArray(v)) return "[" + v.map(tomlInline).join(", ") + "]";
  if (v && typeof v === "object") return "{ " + Object.entries(v).map(([k, x]) => `${k} = ${tomlInline(x)}`).join(", ") + " }";
  return typeof v === "string" ? JSON.stringify(v) : String(v);
}
function mountBench(){
  if (!$("bsel")) return;
  $("bsel").onchange = () => { benchSel = $("bsel").value; benchRows = null; render(); };
  const keep = () => document.querySelectorAll("[data-bnet]").forEach(i => { benchRows[+i.dataset.bnet] = [i.value, document.querySelector(`[data-bval="${i.dataset.bnet}"]`).value]; });
  $("badd").onclick = () => { keep(); benchRows.push(["", ""]); render(); };
  document.querySelectorAll("[data-bdel]").forEach(b => b.onclick = () => { keep(); benchRows.splice(+b.dataset.bdel, 1); render(); });
  $("bsave").onclick = async () => {
    keep();
    const name = $("bname").value.trim(), old = (M.benches?.list || {})[name]?.drive || {}, drive = {};
    for (const n of Object.keys(old)) drive[n] = "";  // removed rows go
    for (const [n, v] of benchRows) if (n.trim()) drive[n.trim()] = v.trim();
    try {
      await api("set_bench", {name, values: {doc: $("bdoc").value.trim(), settle: $("bsettle").value.trim(), stop: $("bstop").value.trim()}, drive, default: $("bdef").checked});
      benchSel = name; benchRows = null; toast(`Test bench ${name} saved to quirket.toml`, true); await reload();
    } catch (e) { $("berr").textContent = e.message; }
  };
}
function testsPage(){
  if (M.kind === "none" || !M.boards.length) return `<div class="page"><h2>Tests</h2><p class="note">Open a workspace with at least one board first.</p></div>`;
  if (!TESTS) return `<div class="page"><h2>Tests</h2><p class="note">Loading…</p></div>`;
  const busy = RUNS.find(r => r.status === "running");
  return `<div class="page"><h2>Tests</h2><p class="sub">Run a test on ${esc(M.name)}. Each run is saved in <span class="mono">runs/</span> beside quirket.toml with a manifest (what, when, which Quirket), and listed on the Results step.</p>
    ${busy ? runCard(busy) : ""}
    ${M.error ? `<p class="err">The project does not build: ${esc(M.error)}</p>` : ""}
    <div class="cards" style="margin-top:10px">${testOrder().map(([k, t, why]) => `<div class="card"${why ? ' style="opacity:.55"' : ""}><b>${esc(t.title)}</b><p class="note">${esc(t.doc)}</p>
      ${why ? `<p class="note" style="color:var(--k-needs)">${esc(why)}</p>` : ""}
      <table>${Object.entries(t.params).map(([pk, p]) => `<tr><td class="sub">${esc(p.label)}</td><td><div class="row" style="margin:0;flex-wrap:nowrap">${p.choices ? `<select class="txt" id="tp-${k}-${pk}" data-tp="${k}.${pk}">${Object.entries(choicesOf(p)).map(([v, l]) => `<option value="${esc(v)}"${(testVals[k + "." + pk] ?? testDefault(k, pk, p)) === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>` : `<input class="txt" id="tp-${k}-${pk}" data-tp="${k}.${pk}" value="${esc(testVals[k + "." + pk] ?? testDefault(k, pk, p))}" size="18"${pk === "ports" || pk === "nets" ? ` list="netlist" placeholder="${esc(netHint())}"` : pk.startsWith("run_") ? ' list="runlist" placeholder="a transient run id"' : ""}>`}${pk === "reference" ? `<button class="btn" data-browse="tp-${k}-${pk}">Browse…</button>` : ""}</div></td></tr>`).join("")}</table>
      <div class="row"><button class="btn pri" data-run="${k}"${busy || M.error || why ? " disabled" : ""}${busy ? ' title="One run at a time: wait for the run in progress or cancel it"' : ""}>Run</button></div></div>`).join("")}
      ${benchCard()}${runSettings()}</div>
    <datalist id="runlist">${RUNS.filter(r => (r.files || []).includes("result.qres")).map(r => `<option value="${esc(r.id)}">`).join("")}</datalist>
    <datalist id="netlist">${allNets().slice(0, 400).map(n => `<option value="${esc(n)}">`).join("")}</datalist></div>`;
}
function allNets(){
  const s = new Set();
  for (const b of M.boards){
    const pre = M.kind === "system" ? b.name + "/" : "";
    b.parts.forEach(p => Object.values(p.pins).forEach(n => n && !n.startsWith("unconnected") && s.add(n === "GND" ? n : pre + n)));
  }
  return [...s].sort(nat);
}
function netHint(){ const n = allNets().filter(x => !isRail(x.split("/").pop())); return n.length > 1 ? `e.g. ${n[0]}, ${n[1]}` : "net names"; }
function mountTests(){
  mountBench();
  if (rfFocus){ rfFocus = false; const el = $("tp-sparams-at"); if (el){ el.scrollIntoView({block: "center"}); el.focus(); } }
  document.querySelectorAll("[data-tp]").forEach(i => i.oninput = i.onchange = () => testVals[i.dataset.tp] = i.value);
  if ($("cancelrun")) $("cancelrun").onclick = cancelRun;
  document.querySelectorAll("#view [data-browse]").forEach(b => b.onclick = () => browse(b.dataset.browse, false));
  if ($("tomlopen2")) $("tomlopen2").onclick = () => tomlEditor();
  if ($("rssave")) $("rssave").onclick = async () => {
    const values = {}, r = M.run || {};
    document.querySelectorAll("[data-rs]").forEach(i => { if (i.value.trim() !== raw(r[i.dataset.rs])) values[i.dataset.rs] = i.value.trim(); });
    if (!Object.keys(values).length){ toast("No changes", true); return; }
    try { await api("set_run", {values}); toast("Run settings saved to quirket.toml", true); await reload(); }
    catch (e) { $("rserr").textContent = e.message; }
  };
  document.querySelectorAll("[data-run]").forEach(b => b.onclick = async () => {
    const k = b.dataset.run, params = {};
    document.querySelectorAll(`[data-tp^="${k}."]`).forEach(i => params[i.dataset.tp.slice(k.length + 1)] = i.value.trim());
    try { const m = await api("run", {test: k, params}); toast(`Started ${m.title}`, true); await loadRuns(); render(); poll(m.id); }
    catch (e) { toast(e.message); }
  });
}
async function cancelRun(){
  const busy = RUNS.find(r => r.status === "running"); if (!busy) return;
  $("status").textContent = "cancelling…";
  try { await api("cancel", {id: busy.id}); } catch (e) { toast(e.message); }
}
function poll(id){
  clearInterval(polling);
  polling = setInterval(async () => {
    let m; try { m = await api("run?id=" + encodeURIComponent(id)); } catch (e) { return; }
    if (m.status === "running"){
      const pr = m.progress, pct = pr && pr.stop ? ` ${Math.min(100, 100 * pr.t / pr.stop).toFixed(0)} %` : "";
      $("status").innerHTML = `${esc(m.title)}${pct}, ${Math.round(m.elapsed || 0)} s <button class="btn" id="stcancel">Cancel</button>`;
      $("stcancel").onclick = cancelRun;
      const i = RUNS.findIndex(r => r.id === m.id); if (i >= 0) RUNS[i] = m;
      if (tab === "Tests" && $("runcard")) $("runcard").outerHTML = runCard(m), $("cancelrun").onclick = cancelRun;
      return;
    }
    $("status").textContent = "";
    clearInterval(polling); polling = null;
    await loadRuns();
    if (m.status === "done") toast(`${m.title} finished in ${m.seconds} s`, true);
    else if (m.status === "cancelled"){ toast(`${m.title} cancelled after ${m.seconds} s`, true); render(); return; }
    else toast(`${m.title} failed: ${m.error}`);
    selRun = m.id; tab = "Results"; render();
  }, 1000);
}
function fmtA(a){ return fmt(a) + "A"; }
let stateSel = {};  // run id -> the board state shown
function stateHead(s){
  if (!s.bench) return "";
  const st = Object.entries(s.state || {}).map(([k, v]) => `${esc(k)} ${esc(v)}`).join(", ");
  return `<p class="note">Board state from test bench <b>${esc(s.bench)}</b> at ${fmt(s.t_s)}s${st ? `: ${st}` : ""}.</p>
    ${(s.changing || []).length ? `<p class="note" style="color:var(--k-needs)">Still switching at this time: ${s.changing.map(esc).join(", ")}. The result uses a part-way state; mark a later time for a settled one.</p>` : ""}`;
}
function runSummary(r){
  const S0 = r.summary || {};
  if (r.status === "done" && S0.states && S0.states.length > 1){
    const k = Math.min(stateSel[r.id] ?? 0, S0.states.length - 1);
    const row = `<div class="row">${S0.states.map((x, i) => `<button class="btn${i === k ? " pri" : ""}" data-state="${r.id}:${i}"${(x.changing || []).length ? ' title="A part was still switching at this time"' : ""}>${fmt(x.t_s)}s${(x.changing || []).length ? " ⚠" : ""}</button>`).join("")}<span class="note">One result per board state marked in the bench's run.</span></div>`;
    return row + stateHead(S0.states[k]) + runSummary1({...r, summary: S0.states[k], files: [r.files[k]]});
  }
  return (r.status === "done" ? stateHead(S0) : "") + runSummary1(r);
}
function heldNote(s){
  if (!s.held) return "";
  const parts = Object.entries(s.held).map(([b, [lo, hi]]) => `${esc(b)} (data ${fmt(lo)}Hz to ${fmt(hi)}Hz)`).join(", ");
  const unk = Object.entries(s.unknown || {}).filter(([, v]) => v.some(Boolean)).map(([k, v]) => `${k} at ${v.filter(Boolean).length} of ${v.length} points`);
  return `<p class="note" style="color:var(--k-needs)">Past their data, ${parts} were held at their edge values. ${unk.length ? `Results that depend on that: ${esc(unk.join("; "))}${s.rows ? "; those points are not judged" : ""}.` : "No result here depends on the held values."}</p>`;
}
function runSummary1(r){
  if (r.status === "running") return `<p class="note">Still running…</p>`;
  if (r.status === "failed") return `<p class="err">${esc(r.error)}</p>`;
  if (r.status === "cancelled") return `<p class="note">Cancelled after ${r.seconds} s; nothing was saved.</p>`;
  const s = r.summary || {};
  if (r.test === "transient") return `<p class="sub">${s.steps} steps to ${fmt(s.stop_s)}s, ${s.nets} signals saved, ${r.seconds} s to run.</p>
    ${s.layout ? `<p class="note">Board copper in the circuit: ${plural(s.layout.nets, "signal net")} as routed traces, ${plural(s.layout.power, "power net")} as plane resistance, ${plural(s.layout.skipped, "net")} left as single nodes. In the board view, pick <b>Signals along the routes</b> or <b>Plane voltage drop</b>.</p>` : ""}
    <div class="row"><button class="btn pri" id="openview">Open waveforms and board</button><span class="note">Signals, the board coloured by net, analysis and export.</span></div><div id="viewer"></div>
    ${s.sources.length ? `<h3>Sources</h3><table><tr><th>Source</th><th>Average</th><th>Peak</th></tr>${s.sources.map(x => `<tr><td>${esc(x.name)}</td><td class="num">${fmtA(x.avg_a)}</td><td class="num">${fmtA(x.peak_a)}</td></tr>`).join("")}</table>` : ""}
    ${s.uart_received.length ? `<h3>UART bytes received</h3><table><tr><th>Receiver</th><th>Bytes</th><th>First bytes</th></tr>${s.uart_received.map(x => `<tr><td>${esc(x.name)}</td><td class="num">${x.bytes}</td><td class="mono">${esc(x.hex)}</td></tr>`).join("")}</table>` : ""}
    ${s.uart_sent.length ? `<h3>UART bytes sent</h3><table><tr><th>Sender</th><th>Bytes</th><th>First bytes</th></tr>${s.uart_sent.map(x => `<tr><td>${esc(x.name)}</td><td class="num">${x.bytes}</td><td class="mono">${esc(x.hex)}</td></tr>`).join("")}</table>` : ""}
`;
  if (r.test === "verify") return `<p class="sub">Against ${esc(s.reference)}: each net within ${(s.tol_rel * 100).toFixed(3)} % of the reference peak-to-peak, after letting the run slide up to ±${fmt(s.slide_s)}s (tube error).</p>
    <p style="font-size:15px;font-weight:600;color:${s.pass ? "var(--k-library)" : "var(--bad)"}">${s.pass ? "Pass" : "Fail"}</p>
    <table><tr><th>Net</th><th>Reference p-p</th><th>Tube error</th><th>% of p-p</th><th></th></tr>${s.nets.map(x => `<tr><td>${esc(x.net)}</td><td class="num">${fmt(x.pp_V)}V</td><td class="num">${fmt(x.tube_err_V)}V</td><td class="num">${(x.tube_err_rel * 100).toFixed(3)}</td><td style="color:${x.pass ? "var(--k-library)" : "var(--bad)"}">${x.pass ? "pass" : "FAIL"}</td></tr>`).join("")}</table>
    <h3>${esc(s.chart.net)}</h3>${timeChart(s.chart.series)}
    <div class="row" style="margin-top:10px"><button class="btn" id="openview">Open this run's waveforms and board</button></div><div id="viewer"></div>`;
  if (r.test === "compare") return `<p class="sub">Run A ${esc(s.run_a)} and run B ${esc(s.run_b)}.</p>
    <table><tr><th>Net</th><th>Largest difference</th><th>With ±${fmt(s.slide_s)}s slide</th></tr>${s.nets.map(x => `<tr><td>${esc(x.net)}</td><td class="num">${fmt(x.max_abs_V)}V</td><td class="num">${fmt(x.tube_err_V)}V</td></tr>`).join("")}</table>
    <h3>${esc(s.chart.net)}</h3>${timeChart(s.chart.series)}`;
  if (r.test === "verify_sparams") return `<p class="sub">Against ${esc(s.reference)}, ${esc((s.terms || []).join(", ") || "every Sij")} within ${s.tol_db} dB at ${s.bands && s.bands.length ? `the file's ${s.points_judged} frequencies in ${s.bands.map(([lo, hi]) => `${fmt(lo)}Hz to ${fmt(hi)}Hz`).join(", ")}` : `the file's ${s.freqs.length} frequencies`}.</p>
    <p style="font-size:15px;font-weight:600;color:${s.pass ? "var(--k-library)" : "var(--bad)"}">${s.pass ? "Pass" : "Fail"} (worst ${s.worst_db.toFixed(3)} dB)</p>
    ${heldNote(s)}<table><tr><th>Term</th><th>Largest difference (dB)</th><th></th></tr>${s.rows.map(x => `<tr><td>${x.s}</td><td class="num">${x.max_db.toFixed(4)}</td>${x.judged === false ? '<td class="sub">not judged</td>' : `<td style="color:${x.pass ? "var(--k-library)" : "var(--bad)"}">${x.pass ? "pass" : "FAIL"}</td>`}</tr>`).join("")}</table>${dbChart(s)}`;
  if (r.test === "ber"){
    const db = v => `${(Math.round(v * 100) / 100 + 0).toFixed(2)} dB`;
    return `<p class="sub">${esc(s.modulation.toUpperCase())} from ${esc(s.ports[0])} to ${esc(s.ports[1])}, band ${fmt(s.band[0])}Hz to ${fmt(s.band[1])}Hz, receiver noise figure ${s.nf_db} dB. Eb/N0 to reach BER ${s.target}; an ideal channel needs ${s.ideal_ebn0_db.toFixed(2)} dB.</p>
    <table style="max-width:1100px"><tr><th>Rate</th><th>Carrier</th><th>fc</th><th>|S21|</th><th>EVM, no noise</th><th>Eb/N0</th><th>Filtering (ISI) loss</th><th>Noise-figure loss</th><th>Total loss</th><th></th></tr>${s.rows.map(x => `<tr><td class="num">${fmt(x.rate)}sym/s</td><td>${esc(x.position)}</td><td class="num">${fmt(x.fc)}Hz</td><td class="num">${db(x.gain_db)}</td><td class="num">${x.evm_db.toFixed(1)} dB</td><td class="num"><b>${Number.isFinite(x.ebn0_db) ? db(x.ebn0_db) : "not reached"}</b></td><td class="num">${db(x.isi_loss_db)}</td><td class="num">${db(x.nf_loss_db)}</td><td class="num">${db(x.total_loss_db)}</td><td class="sub"${x.unknown_data ? ' title="The signal reaches past the S-parameter data, where the files are held flat; this row depends on that"' : ""}>${x.unknown_data ? "past the data" : ""}</td></tr>`).join("")}</table>
    ${s.rows.some(x => x.unknown_data) ? '<p class="note">Rows marked "past the data" use frequencies outside an S-parameter file; there the file is held at its edge value, so treat those rows as estimates.</p>' : ""}
    ${berChart(s)}`;
  }
  if (r.test === "layout_effect"){
    const top = s.pins.slice(0, 12), skippedN = Object.keys(s.skipped || {}).length;
    return `<p class="sub">${esc({traces: "Signal traces", "traces+power": "Signal traces and power planes"}[s.layout] || s.layout)}: ${plural(s.modelled.length, "net")} with routed traces${s.power_nets.length ? `, power ${s.power_nets.map(esc).join(", ")} as plane resistance` : ""}; ${plural(skippedN, "net")} left as single nodes. Ideal wires took ${s.seconds_off.toFixed(0)} s (${s.steps_off} steps), board copper ${s.seconds_on.toFixed(0)} s (${s.steps_on} steps).</p>
    <h3>Signal pins, largest change first</h3>
    ${top.length ? `<table><tr><th>Pin</th><th>Net</th><th>Largest difference</th><th>After the trace delay</th><th>Net p-p</th></tr>${top.map(x => `<tr><td>${esc(x.pin)}</td><td>${esc(x.net)}</td><td class="num">${fmt(x.max_dV)}V</td><td class="num" title="Difference left after letting the copper run slide up to ±${fmt(x.slide_s)}s, the net's trace delay">${fmt(x.tube_dV)}V</td><td class="num">${fmt(x.pp_V)}V</td></tr>`).join("")}</table>${s.pins.length > top.length ? `<p class="note">${s.pins.length - top.length} more pins in the report.</p>` : ""}` : '<p class="note">No pin of a modelled net to compare.</p>'}
    ${s.power.length ? `<h3>Supply at the power pins</h3><table><tr><th>Pin</th><th>Net</th><th>Copper resistance</th><th>Lowest</th><th>Average</th><th>Largest drop</th></tr>${s.power.slice(0, 12).map(x => `<tr><td>${esc(x.pin)}</td><td>${esc(x.net)}</td><td class="num"${x.R_ohm === null ? ' title="The copper of this net comes in pieces and this pin is not on the piece the net starts from"' : ""}>${x.R_ohm === null ? "not joined in copper" : (x.R_ohm * 1e3).toFixed(2) + " mΩ"}</td><td class="num">${x.min_V.toFixed(4)} V</td><td class="num">${x.mean_V.toFixed(4)} V</td><td class="num">${x.drop_max_V === null ? "–" : (x.drop_max_V * 1e3).toFixed(2) + " mV"}</td></tr>`).join("")}</table>` : ""}
    ${s.chart ? `<h3>${esc(s.chart.net)}</h3>${timeChart(s.chart.series)}` : ""}
    <div class="row" style="margin-top:10px"><button class="btn pri" id="openview">Open the board-copper run</button><span class="note">Waveforms and the board; pick Signals along the routes or Plane voltage drop in Board.</span></div><div id="viewer"></div>`;
  }
  if (r.test === "sparams") return `<p class="sub">Ports ${s.ports.map(esc).join(", ")}, z0 ${s.z0} Ω, ${s.freqs.length} points; saved as <span class="mono">${esc(r.files[0])}</span>.</p>${heldNote(s)}${dbChart(s)}`;
  return "";
}
/* hover readout: each chart keeps its series in pixels and values; the nearest point per series is shown */
const CHARTS = {};
let chartN = 0;
function chartWrap(id, svg, legend){
  return `${legend}<div class="chartwrap" data-chart="${id}">${svg}<div class="readout" hidden></div></div>`;
}
function mountCharts(){
  document.querySelectorAll("[data-chart]").forEach(w => {
    const c = CHARTS[w.dataset.chart], svg = w.querySelector("svg"), ro = w.querySelector(".readout");
    if (!c || !svg) return;
    const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
    line.setAttribute("stroke", "var(--quiet)"); line.setAttribute("stroke-dasharray", "3 3"); line.setAttribute("y1", c.T); line.setAttribute("y2", c.Hc - c.B);
    line.style.display = "none"; svg.appendChild(line);
    svg.onmousemove = e => {
      const r = svg.getBoundingClientRect(), x = (e.clientX - r.left) * c.W / r.width;
      if (x < c.L || x > c.W - c.R){ ro.hidden = true; line.style.display = "none"; return; }
      const xv = c.inv(x);
      let rows = "";
      c.series.forEach(sr => {
        let k = 0, best = Infinity;
        sr.x.forEach((v, i) => { const d = Math.abs(v - xv); if (d < best){ best = d; k = i; } });
        rows += `<div><span class="dot" style="background:${sr.c}"></span>${esc(sr.name)} <b>${c.fy(sr.y[k])}</b></div>`;
      });
      line.setAttribute("x1", x); line.setAttribute("x2", x); line.style.display = "";
      ro.innerHTML = `<div class="sub">${c.fx(xv)}</div>${rows}`; ro.hidden = false;
      const px = (e.clientX - r.left), w2 = ro.offsetWidth;
      ro.style.left = (px + 14 + w2 > r.width ? px - w2 - 14 : px + 14) + "px"; ro.style.top = Math.max(0, e.clientY - r.top - 20) + "px";
    };
    svg.onmouseleave = () => { ro.hidden = true; line.style.display = "none"; };
  });
}
const SCOL = ["#5aa9ff", "#4cc38a", "#e7b54a", "#b48cf2", "#ef6b6b", "#5ad1d1", "#c9a06a", "#8b919c"];
function dbChart(s){
  const W = 760, Hc = 340, L = 56, R = 16, T = 14, B = 40, f = s.freqs, logx = f[f.length - 1] / f[0] > 20;
  const X = v => L + (logx ? Math.log10(v / f[0]) / Math.log10(f[f.length - 1] / f[0]) : (v - f[0]) / (f[f.length - 1] - f[0])) * (W - L - R);
  const all = Object.values(s.db).flat().filter(Number.isFinite);
  let y1 = Math.max(0, Math.ceil(Math.max(...all) / 10) * 10), y0 = Math.max(-100, Math.floor(Math.min(...all) / 10) * 10);
  if (y1 - y0 < 20) y0 = y1 - 20;
  const Y = v => T + (y1 - Math.max(y0, Math.min(y1, v))) / (y1 - y0) * (Hc - T - B);
  let g = "";
  const dy = y1 - y0 <= 60 ? 10 : 20;
  for (let v = y0; v <= y1; v += dy) g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" fill="var(--quiet)" font-size="11">${Math.round(v)}</text>`;
  const ticks = logx ? [] : [0, .25, .5, .75, 1].map(k => f[0] + k * (f[f.length - 1] - f[0]));
  if (logx) for (let e = Math.ceil(Math.log10(f[0])); e <= Math.log10(f[f.length - 1]); e++) ticks.push(10 ** e);
  for (const v of ticks) g += `<line x1="${X(v)}" x2="${X(v)}" y1="${T}" y2="${Hc - B}" stroke="var(--line)"/><text x="${X(v)}" y="${Hc - B + 16}" text-anchor="middle" fill="var(--quiet)" font-size="11">${fmt(v)}Hz</text>`;
  let k = 0, leg = "";
  const id = "c" + chartN++, series = [];
  for (const [name, ys] of Object.entries(s.db)){
    const c = SCOL[k++ % SCOL.length];
    g += `<path fill="none" stroke="${c}" stroke-width="1.6" d="${ys.map((y, i) => (i ? "L" : "M") + X(f[i]).toFixed(1) + " " + Y(y).toFixed(1)).join("")}"><title>${name}</title></path>`;
    leg += `<span><span class="dot" style="background:${c}"></span>${name}</span>`;
    series.push({name, c, x: f, y: ys});
  }
  const inv = px => { const u = (px - L) / (W - L - R); return logx ? f[0] * (f[f.length - 1] / f[0]) ** u : f[0] + u * (f[f.length - 1] - f[0]); };
  CHARTS[id] = {W, Hc, L, R, T, B, inv, series, fx: v => fmt(+v.toPrecision(4)) + "Hz", fy: v => v.toFixed(2) + " dB"};
  return chartWrap(id, `<svg viewBox="0 0 ${W} ${Hc}" style="width:100%;max-width:${W}px;background:var(--panel);border:1px solid var(--line);border-radius:8px">${g}<text x="12" y="${Hc / 2}" fill="var(--quiet)" font-size="11" transform="rotate(-90 12 ${Hc / 2})" text-anchor="middle">dB</text></svg>`, `<div class="legend" style="margin:8px 0">${leg}</div>`);
}
function berChart(s){
  const W = 760, Hc = 340, L = 56, R = 16, T = 14, B = 40, e = s.ebn0_db, lo = -12;
  const X = v => L + (v - e[0]) / (e[e.length - 1] - e[0]) * (W - L - R);
  const Y = v => T + (0 - Math.max(lo, Math.log10(v))) / (0 - lo) * (Hc - T - B);
  let g = "";
  for (let k = 0; k >= lo; k -= 2) g += `<line x1="${L}" x2="${W - R}" y1="${Y(10 ** k)}" y2="${Y(10 ** k)}" stroke="var(--line)"/><text x="${L - 6}" y="${Y(10 ** k) + 4}" text-anchor="end" fill="var(--quiet)" font-size="11">1e${k}</text>`;
  for (let v = Math.ceil(e[0] / 5) * 5; v <= e[e.length - 1]; v += 5) g += `<line x1="${X(v)}" x2="${X(v)}" y1="${T}" y2="${Hc - B}" stroke="var(--line)"/><text x="${X(v)}" y="${Hc - B + 16}" text-anchor="middle" fill="var(--quiet)" font-size="11">${v} dB</text>`;
  let k = 0, leg = "";
  const id = "c" + chartN++, sr = [];
  for (const [name, ys] of Object.entries(s.ber)){
    const c = name === "ideal" ? "#8b919c" : SCOL[k++ % SCOL.length];
    const pts = ys.map((y, i) => [e[i], y]).filter(p => p[1] > 10 ** lo);
    g += `<path fill="none" stroke="${c}" stroke-width="${name === "ideal" ? 1.2 : 1.8}"${name === "ideal" ? ' stroke-dasharray="5 4"' : ""} d="${pts.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join("")}"><title>${esc(name)}</title></path>`;
    leg += `<span><span class="dot" style="background:${c}"></span>${esc(name)}</span>`;
    sr.push({name, c, x: e, y: ys});
  }
  CHARTS[id] = {W, Hc, L, R, T, B, inv: px => e[0] + (px - L) / (W - L - R) * (e[e.length - 1] - e[0]), series: sr,
    fx: v => v.toFixed(2) + " dB", fy: v => v.toExponential(2)};
  return chartWrap(id, `<svg viewBox="0 0 ${W} ${Hc}" style="width:100%;max-width:${W}px;background:var(--panel);border:1px solid var(--line);border-radius:8px">${g}<text x="12" y="${Hc / 2}" fill="var(--quiet)" font-size="11" transform="rotate(-90 12 ${Hc / 2})" text-anchor="middle">BER</text><text x="${(L + W - R) / 2}" y="${Hc - 6}" fill="var(--quiet)" font-size="11" text-anchor="middle">Eb/N0</text></svg>`, `<div class="legend" style="margin:8px 0">${leg}</div>`);
}
function timeChart(series){
  const W = 760, Hc = 300, L = 56, R = 16, T = 14, B = 40;
  const pts = Object.values(series).flat();
  if (!pts.length) return "";
  let x0 = Math.min(...pts.map(p => p[0])), x1 = Math.max(...pts.map(p => p[0]));
  let y0 = Math.min(...pts.map(p => p[1])), y1 = Math.max(...pts.map(p => p[1]));
  const pad = (y1 - y0) * 0.08 || 1; y0 -= pad; y1 += pad; if (x1 === x0) x1 = x0 + 1;
  const X = v => L + (v - x0) / (x1 - x0) * (W - L - R), Y = v => T + (y1 - v) / (y1 - y0) * (Hc - T - B);
  let g = "";
  for (let k = 0; k <= 4; k++){ const v = y0 + k * (y1 - y0) / 4, u = x0 + k * (x1 - x0) / 4;
    g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" fill="var(--quiet)" font-size="11">${fmt(+v.toPrecision(3))}</text>`
      + `<text x="${X(u)}" y="${Hc - B + 16}" text-anchor="middle" fill="var(--quiet)" font-size="11">${fmt(+u.toPrecision(3))}s</text>`; }
  let k = 0, leg = "";
  const id = "c" + chartN++, sr = [];
  for (const [name, ps] of Object.entries(series)){
    const c = SCOL[k++ % SCOL.length];
    g += `<path fill="none" stroke="${c}" stroke-width="${k === 1 ? 2.2 : 1.2}" opacity=".9" d="${ps.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join("")}"><title>${esc(name)}</title></path>`;
    leg += `<span><span class="dot" style="background:${c}"></span>${esc(name)}</span>`;
    sr.push({name, c, x: ps.map(p => p[0]), y: ps.map(p => p[1])});
  }
  CHARTS[id] = {W, Hc, L, R, T, B, inv: px => x0 + (px - L) / (W - L - R) * (x1 - x0), series: sr,
    fx: v => fmt(+v.toPrecision(5)) + "s", fy: v => fmt(+v.toPrecision(4)) + "V"};
  return chartWrap(id, `<svg viewBox="0 0 ${W} ${Hc}" style="width:100%;max-width:${W}px;background:var(--panel);border:1px solid var(--line);border-radius:8px">${g}<text x="12" y="${Hc / 2}" fill="var(--quiet)" font-size="11" transform="rotate(-90 12 ${Hc / 2})" text-anchor="middle">V</text></svg>`, `<div class="legend" style="margin:8px 0">${leg}</div>`);
}
function resultsPage(){
  if (M.kind === "none") return `<div class="page"><h2>Results</h2><p class="note">Open a workspace first.</p></div>`;
  const r = RUNS.find(x => x.id === selRun) || RUNS[0];
  if (r) selRun = r.id;
  return `<div class="page" style="max-width:none"><h2>Results</h2>
    ${RUNS.length ? `<table style="max-width:1100px"><tr><th>Run</th><th>Test</th><th>Status</th><th>Took</th><th>Quirket</th></tr>${RUNS.slice(0, 30).map(x => `<tr class="rowsel${x.id === selRun ? " on" : ""}" data-run-id="${esc(x.id)}"><td class="mono">${esc(x.id)}</td><td>${esc(x.title)}</td><td style="color:${x.status === "done" ? "var(--k-library)" : x.status === "failed" ? "var(--bad)" : x.status === "cancelled" ? "var(--quiet)" : "var(--k-needs)"}">${esc(x.status)}</td><td class="num">${x.seconds ?? ""} s</td><td class="mono sub">${esc(x.quirket)}</td></tr>`).join("")}</table>
      ${r ? `<h3>${esc(r.title)} · ${esc(r.id)}</h3>${runSummary(r)}` : ""}` : '<p class="note">No runs yet. Start one on the Tests step.</p>'}</div>`;
}
async function makeReport(){
  const r = RUNS.find(x => x.id === selRun); if (!r) return;
  const w = window.open("", "_blank");  // opened now, while the click still counts as the user's
  try {
    const j = await api("report", {id: r.id});
    if (w){ w.document.open(); w.document.write(j.html); w.document.close(); }
    toast(`Saved ${shortPath(j.file)}`, true);
  } catch (e) { if (w) w.close(); toast(e.message); }
}
function mountResults(){
  mountCharts();
  document.querySelectorAll("[data-state]").forEach(b => b.onclick = () => { const [id, i] = b.dataset.state.split(":"); stateSel[id] = +i; render(); });
  document.querySelectorAll("[data-run-id]").forEach(e => e.onclick = () => { selRun = e.dataset.runId; viewerRun = null; render(); });
  if ($("openview")) $("openview").onclick = () => openViewer(RUNS.find(x => x.id === selRun));
  if (viewerRun === selRun) showViewer();
}
async function openViewer(r){
  try {
    const res = await fetch("/api/load", {method: "POST", headers: {...H, "Content-Type": "application/json"}, body: JSON.stringify({path: r.dir + "/result.qres"})});
    const j = await res.json(); if (j.error) throw new Error(j.error);
    for (let i = 0; i < 120; i++){
      const st = await (await fetch("/api/status")).json();
      if (st.state === "ready") break;
      if (st.state === "error") throw new Error(st.message);
      await new Promise(ok => setTimeout(ok, 250));
    }
    viewerRun = r.id; showViewer();
  } catch (e) { toast(e.message); }
}
/* "Frequency-domain test at A" in a transient run's viewer: the run's bench, the time marked */
const RF_TESTS = ["sparams", "verify_sparams", "ber"];
window.addEventListener("message", e => {
  if (e.origin !== location.origin || !e.data || e.data.type !== "quirket-rf-test-at") return;
  const r = RUNS.find(x => x.id === e.data.run), bench = r?.summary?.bench;
  if (!bench){ toast("This run used no test bench: give it one (Tests, Test bench) and run it again, then mark the time"); return; }
  const t = String(+Number(e.data.t).toPrecision(6));
  for (const k of RF_TESTS){
    testVals[k + ".bench"] = bench;
    const cur = (testVals[k + ".at"] ?? "").split(",").map(x => x.trim()).filter(Boolean);
    if (!cur.includes(t)) cur.push(t);
    testVals[k + ".at"] = cur.sort((a, b) => +a - +b).join(", ");
  }
  rfFocus = true; tab = "Tests"; render();
  toast(`Board state at ${t} s of bench ${bench} marked on the frequency-domain tests`, true);
});
let rfFocus = false;
function showViewer(){
  const v = $("viewer"); if (!v) return;
  v.innerHTML = `<iframe src="/?run=${encodeURIComponent(viewerRun)}" title="Waveform and board viewer" style="width:100%;height:78vh;border:1px solid var(--line);border-radius:8px;margin-top:10px;background:var(--bg)"></iframe>`;
}
function runInspector(){
  const r = RUNS.find(x => x.id === selRun);
  if (!r) return sideHelp();
  return `<h2>${esc(r.title)}</h2><table><tr><td class="sub">Run</td><td class="mono">${esc(r.id)}</td></tr><tr><td class="sub">Status</td><td>${esc(r.status)}</td></tr>
    <tr><td class="sub">Started</td><td title="${esc(r.started)}">${esc(r.started ? new Date(r.started).toLocaleString() : "")}</td></tr><tr><td class="sub">Took</td><td>${r.seconds ?? "–"} s</td></tr>
    <tr><td class="sub">Quirket</td><td class="mono">${esc(r.quirket)}</td></tr><tr><td class="sub">Project</td><td class="mono" style="word-break:break-all" title="${esc(r.project)}">${esc(shortPath(r.project))}</td></tr>
    <tr><td class="sub">Folder</td><td class="mono" style="word-break:break-all" title="${esc(r.dir)}">${esc(shortPath(r.dir))}</td></tr></table>
    <h3>Parameters</h3>${Object.keys(r.params || {}).length ? pinTable(r.params, ["Name", "Value"]) : '<p class="note">Defaults.</p>'}
    <h3>Files</h3>${(r.files || []).map(f => `<p class="mono">${esc(f)}</p>`).join("") || '<p class="note">None.</p>'}
    ${r.status !== "running" ? `<h3>Report</h3><p class="note">One page with what was run and its results, saved as report.html in the run's folder; print it to PDF from the browser.</p><div class="row"><button class="btn pri" id="mkreport">Make the report</button></div>` : ""}`;
}

/* ================================================================ render */
function stepBadge(s){
  if (M.kind === "none" || M.kind === "error") return "";
  const b = (t, cls, title) => `<span class="badge${cls ? " " + cls : ""}" title="${esc(title)}">${esc(t)}</span>`;
  if (s === "Import") return M.boards.length ? b(M.boards.length, "ok", plural(M.boards.length, "board")) : b("start here", "warn", "Add a board");
  if (s === "Parts"){ const n = M.boards.reduce((k, x) => k + x.parts.filter(p => p.kind === "needs").length, 0);
    return n ? b(n, "warn", `${plural(n, "part")} without a model`) : ""; }
  if (s === "System" && M.kind === "system" && M.boards.length > 1) return b(plural(M.links.length, "link"), M.links.length ? "" : "warn", "Links between boards");
  if (s === "Tests" && RUNS.some(r => r.status === "running")) return b("running", "warn", "A run is in progress");
  if (s === "Results" && RUNS.length) return b(RUNS.length, "", plural(RUNS.length, "run"));
  return "";
}
function render(){
  $("steps").innerHTML = STEPS.map((s, i) => `<button class="step${s === tab ? " on" : ""}" data-s="${s}"><span class="n">${i + 1}</span>${s}${stepBadge(s)}</button>`).join("");
  $("tomlbtn").hidden = !(M.kind === "system" || M.kind === "project");
  document.querySelectorAll(".step").forEach(e => e.onclick = () => { tab = e.dataset.s; if (tab !== "System" && sel && sel.t !== "part") sel = null; render(); });
  const v = $("view");
  window.onmousemove = window.onmouseup = null;
  if (tab === "System"){
    if (M.kind === "none"){ v.innerHTML = `<div class="page"><p class="note">Open a workspace on the Import step.</p></div>`; }
    else systemPage();
  } else if (tab === "Import"){ v.innerHTML = importPage(); mountImport(); }
  else if (tab === "Parts"){ v.innerHTML = partsPage(); mountParts(); }
  else if (tab === "Tests"){ v.innerHTML = testsPage(); mountTests(); }
  else { v.innerHTML = resultsPage(); mountResults(); }
  inspector();
}

document.addEventListener("keydown", e => {
  if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "z") return;
  if (e.target.closest && e.target.closest("input, textarea, select, .cm-editor")) return;  // the editor has its own undo
  if (!$("modal").hidden) return;
  e.preventDefault(); undoRedo(e.shiftKey ? "redo" : "undo");
});
$("undo").onclick = () => undoRedo("undo");
$("redo").onclick = () => undoRedo("redo");
$("tomlbtn").onclick = () => tomlEditor();
(async () => {
  try { TESTS = await api("tests"); } catch (e) { TESTS = {}; }
  try { START = await api("start"); } catch (e) { /* no recent list */ }
  try { setHistory(await api("history")); } catch (e) { /* no workspace */ }
  await reload(); await loadRuns();
  const busy = RUNS.find(r => r.status === "running"); if (busy) poll(busy.id);
  if (M.boards.length) { tab = "System"; render(); }
})();

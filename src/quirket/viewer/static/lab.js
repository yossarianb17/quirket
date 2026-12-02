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
  return j;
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
  fixture: "Fixture", port: "Board port", needs: "Needs a block", skipped: "Not simulated"};
const KDESC = {
  library: "Matched in Quirket's part library; its parameters cite a datasheet revision.",
  passive: "Filled in from the schematic value.",
  project: "Given a block from this project's own files (the [blocks] table).",
  fixture: "A part that quirket.toml replaces with a fixture (for example a header the Mega plugs into).",
  port: "A connector: link it to a port on another board, directly or through a cable.",
  needs: "No model found. Write a block for it or import a block file; until then it is left out of the simulation.",
  skipped: "Left out on purpose (excluded in KiCad, mechanical, or a crystal the IC model covers)."};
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
  $("pname").textContent = M.kind === "none" ? "no project open" : `${M.name || ""} · ${M.path || ""}`;
  if (M.kind === "project" && level.k === "system") level = {k: "board", b: M.boards[0]?.name};
  if (level.b && !board(level.b)) level = {k: "system"};
  render();
}

/* ================================================================ layout helpers */
function partSize(p){
  const n = Object.keys(p.pins || {}).length;
  if (n <= 2) return [38, 24];
  const r = p.ref.replace(/\d.*/, "");
  if (r === "J" || r === "P" || r === "CN") return [56, Math.min(200, Math.max(34, n * 6))];
  return [Math.min(130, 64 + n), Math.min(170, Math.max(44, n * 5))];
}
const TYPES = [["ICs", /^U|^IC/], ["Connectors", /^J|^P\d|^CN/], ["Resistors", /^R/], ["Capacitors", /^C\d/],
  ["Inductors", /^L|^FB/], ["Diodes and LEDs", /^D|^LED/], ["Transistors", /^Q/], ["Other", /./]];

/* node = something drawn at board level: a part, or a block the board adds (fixture, Python board) */
function boardNodes(b){
  const nodes = [];
  for (const p of b.parts) nodes.push({id: "p:" + p.ref, ref: p.ref, kind: p.kind, label: [p.ref, (p.value || "").slice(0, 16)],
    nets: Object.values(p.pins), size: partSize(p), p, drill: p.blocks.length > 1 || p.kind === "library" || p.kind === "project"});
  for (const a of b.attached) nodes.push({id: "a:" + a.name, ref: a.name, kind: "fixture", label: [a.name, a.cls],
    nets: Object.values(a.nets), size: [Math.max(90, a.cls.length * 7 + 20), 40], a});
  return nodes;
}
function placeBoard(b){
  const nodes = boardNodes(b), pos = {}, under = [], heads = [];
  let note = "", W = 900, Hh = 600;
  const withPcb = nodes.filter(n => n.p && n.p.pcb), withSch = nodes.filter(n => n.p && n.p.sch);
  let mode = arrange;
  if (mode === "pcb" && !withPcb.length) mode = withSch.length ? "sch" : "type";
  if (mode === "sch" && !withSch.length) mode = "type";
  const extra = nodes.filter(n => !(mode === "pcb" ? n.p?.pcb : mode === "sch" ? n.p?.sch : true));
  if (mode === "pcb" || mode === "sch"){
    const pts = mode === "pcb" ? withPcb : withSch;
    const xy = n => mode === "pcb" ? n.p.pcb : n.p.sch;
    const xs = pts.map(n => xy(n)[0]), ys = pts.map(n => xy(n)[1]);
    const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const span = Math.max(x1 - x0, y1 - y0, 1), S = Math.min(40, Math.max(3, 1200 / span));
    const ox = (extra.length ? 260 : 80), oy = 90;
    for (const n of pts){
      const [cx, cy, sx = 0, sy = 0] = xy(n);
      if (mode === "pcb" && (sx > 0.5 * (x1 - x0) || sy > 0.5 * (y1 - y0)) && pts.length > 3){
        const u = {n, x: ox + (cx - sx / 2 - x0) * S - 14, y: oy + (cy - sy / 2 - y0) * S - 14, w: sx * S + 28, h: sy * S + 28};
        under.push(u); pos[n.id] = {x: u.x, y: u.y + u.h / 2, w: 0, h: 0}; continue;
      }
      pos[n.id] = {x: ox + (cx - x0) * S, y: oy + (cy - y0) * S, w: n.size[0], h: n.size[1]};
    }
    W = ox + (x1 - x0) * S + 160; Hh = oy + (y1 - y0) * S + 140;
    note = mode === "pcb" ? "Placed as on the PCB (pad centres, top view)." : "Placed as on the schematic.";
    if (mode !== arrange) note += " (No " + (arrange === "pcb" ? "PCB" : "schematic") + " positions for this board.)";
  }
  const rest = mode === "type" ? nodes : extra;
  if (rest.length){
    let x = 40;
    const groups = mode === "type" ? TYPES.map(([name, re]) => [name, re]) : [["Added by the project", /./]];
    const used = new Set();
    let Hc = 0;
    for (const [name, re] of groups){
      const items = rest.filter(n => !used.has(n.id) && (n.a ? name === "Added by the project" || (mode === "type" && name === "Other") : re.test(n.ref)));
      if (mode === "type" && name !== "Other") items.splice(0, items.length, ...items.filter(n => !n.a));
      if (!items.length) continue;
      items.sort((a, c) => nat(a.ref, c.ref)); items.forEach(n => used.add(n.id));
      const w = Math.max(110, ...items.map(n => n.size[0])), hmax = Math.max(...items.map(n => n.size[1]));
      const per = Math.max(1, Math.floor(700 / (hmax + 16))), ncol = Math.ceil(items.length / per);
      items.forEach((n, k) => { pos[n.id] = {x: x + Math.floor(k / per) * (w + 16) + w / 2, y: 90 + (k % per) * (hmax + 16) + hmax / 2, w: n.size[0], h: n.size[1]}; });
      heads.push({name, x}); x += ncol * (w + 16) + 40; Hc = Math.max(Hc, 90 + Math.min(items.length, per) * (hmax + 16));
    }
    if (mode === "type"){ W = x; Hh = Hc + 60; note = "Grouped by block type; lines are still the real nets."; }
    else Hh = Math.max(Hh, Hc + 60);
  }
  return {nodes, pos, under, heads, note, W: Math.max(W, 400), H: Math.max(Hh, 300)};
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
  let s = `<g data-id="${esc(id)}" data-drill="${esc(opt.drill || "")}" style="cursor:pointer"><rect x="${x}" y="${y}" width="${w}" height="${h}" rx="${opt.rx ?? 6}" fill="${opt.fill || "var(--panel2)"}" stroke="${on ? "var(--acc)" : col(k)}" stroke-width="${on ? 2.5 : 1.3}"${dash}/>`;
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
  return {board: "board:" + sel.b, part: "p:" + sel.ref, block: "a:" + sel.name, sub: "s:" + sel.name,
    port: "port:" + sel.b + "." + sel.port, link: "link:" + sel.i}[sel.t];
}

/* ---------------------------------------------------------------- system level */
function systemLayout(){
  const names = M.boards.map(b => b.name), col_ = {}, adj = {};
  names.forEach(n => adj[n] = []);
  M.links.forEach(l => { const a = l.from.split(".")[0], b = l.to.split(".")[0]; adj[a]?.push(b); adj[b]?.push(a); });
  for (const start of names){ if (start in col_) continue; col_[start] = 0; const q = [start];
    while (q.length){ const n = q.shift(); for (const m of adj[n]) if (!(m in col_)){ col_[m] = col_[n] + 1; q.push(m); } } }
  const cols = {}; names.forEach(n => (cols[col_[n]] ??= []).push(n));
  const L = {}, CW = 300, GAP = 260;
  let H = 0;
  for (const [c, list] of Object.entries(cols)){
    let y = 60;
    for (const n of list){
      const b = board(n), np = Object.keys(b.ports || {}).length;
      const h = Math.max(130, 64 + np * 26);
      L[n] = {x: 60 + c * (CW + GAP), y, w: CW, h, c: +c};
      y += h + 40;
    }
    H = Math.max(H, y);
  }
  const W = 60 + Object.keys(cols).length * (CW + GAP);
  // which side each port sits on: towards the board it links to
  const side = {};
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
function drawSystem(){
  if (!M.boards.length) return {svg: `<text x="40" y="60" fill="var(--quiet)" font-size="14">No boards yet. Import one on the Import step.</text>`, w: 700, h: 200};
  const {L, ports, W, H} = systemLayout();
  let s = "";
  for (const b of M.boards){
    const B = L[b.name];
    let mini = "";
    const pts = b.parts.filter(p => p.pcb && p.kind !== "skipped");
    if (pts.length){
      const xs = pts.map(p => p.pcb[0]), ys = pts.map(p => p.pcb[1]);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const S = Math.min((B.w - 80) / Math.max(x1 - x0, 1), (B.h - 70) / Math.max(y1 - y0, 1));
      for (const p of pts){ const n = Object.keys(p.pins).length, z = n > 4 ? 9 : 5;
        mini += `<rect x="${B.x + 40 + (p.pcb[0] - x0) * S - z / 2}" y="${B.y + 46 + (p.pcb[1] - y0) * S - z / 2}" width="${z}" height="${z}" rx="1.5" fill="${col(p.kind)}" opacity=".75"><title>${esc(p.ref)}</title></rect>`; }
    } else {
      const items = b.parts.length ? b.parts : b.attached;
      items.slice(0, 48).forEach((it, i) => { const k = it.kind || "library";
        mini += `<rect x="${B.x + 30 + (i % 12) * 19}" y="${B.y + 50 + Math.floor(i / 12) * 19}" width="13" height="13" rx="2" fill="${col(k)}" opacity=".7"><title>${esc(it.ref || it.name)} ${esc(it.cls || "")}</title></rect>`; });
    }
    const n = b.parts.length ? plural(b.parts.length, "part") : plural(b.attached.length, "block");
    const needs = b.parts.filter(p => p.kind === "needs").length;
    s += box("board:" + b.name, B.x, B.y, B.w, B.h, needs ? "needs" : "board",
      [b.name, `${b.kind} · ${n}${needs ? ` · ${needs} need a block` : ""}`],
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
  const sid = selId();
  for (const u of Lb.under){ const on = sid === u.n.id;
    s += `<g data-id="${esc(u.n.id)}" style="cursor:pointer"><rect x="${u.x}" y="${u.y}" width="${u.w}" height="${u.h}" rx="14" fill="none" stroke="${on ? "var(--acc)" : col(u.n.kind)}" stroke-width="${on ? 2.5 : 1.5}" stroke-dasharray="7 5"/><text x="${u.x + 12}" y="${u.y - 8}" fill="${col(u.n.kind)}" font-size="12" font-weight="600">${esc(u.n.ref)} ${esc(u.n.p?.value || "")} (spans the board; drawn behind)</text></g>`; }
  Lb.heads.forEach(c => { s += `<text x="${c.x}" y="62" fill="var(--quiet)" font-size="13" font-weight="600">${esc(c.name)}</text>`; });
  const selNode = Lb.nodes.find(n => n.id === sid);
  const selNets = new Set(selNode ? selNode.nets : []);
  for (const e of netEdges(Lb.nodes, pos)) s += wire(pos[e.a], pos[e.b], e.net, selNets.has(e.net), !!selNode);
  for (const n of Lb.nodes){ const q = pos[n.id]; if (!q || !q.w) continue;
    const small = q.w < 50;
    s += box(n.id, q.x - q.w / 2, q.y - q.h / 2, q.w, q.h, n.kind, small ? [n.ref] : n.label,
      {drill: n.p && n.p.blocks.length ? "part:" + n.ref : "", fs: small ? 10 : 12, dash: n.kind === "needs" || n.kind === "skipped", lh: 16}); }
  s += `<text x="20" y="28" fill="var(--faint)" font-size="12">${esc(Lb.note)} Lines join parts on the same signal net (supply and ground nets left out).</text>`;
  return {svg: s, w: Lb.W, h: Lb.H};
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
  const key = JSON.stringify(level) + arrange;
  if (!vb || vb.key !== key) vb = {key, x: 0, y: 0, w: r.w, h: r.h};
  const kinds = level.k === "system" ? ["board", "needs", "port", "link"] : ["library", "passive", "project", "fixture", "port", "needs", "skipped"];
  const legend = kinds.map(k => `<span><span class="dot" style="background:${col(k)}"></span>${esc({board: "Board", link: "Link"}[k] || KIND[k])}</span>`).join("");
  v.innerHTML = (M.error ? `<div class="bar err">Could not build the project: ${esc(M.error)}</div>` : "") + `<div class="bar">${crumbs.map((c, i) => `<span class="crumb${i === crumbs.length - 1 ? " last" : ""}" data-i="${i}">${esc(c[0])}</span>`).join(' <span class="sub">›</span> ')}
    <button class="btn" id="fit" title="Show everything at this level">Fit</button>
    ${level.k === "board" ? `<span class="sub" style="margin-left:8px">Arrange:</span>${[["pcb", "Board position"], ["sch", "Schematic"], ["type", "By block type"]].map(([m, l]) => `<button class="btn${arrange === m ? " pri" : ""}" data-lm="${m}">${l}</button>`).join("")}` : ""}
    ${crumbs.length > 1 ? '<button class="btn" id="out">Zoom out a level</button>' : ""}<div class="legend">${legend}</div></div>
    <div class="canvaswrap"><svg id="canvas" viewBox="${vb.x} ${vb.y} ${vb.w} ${vb.h}">${r.svg}</svg>
    <div class="hint">Wheel to zoom, drag to pan, click to inspect, double-click a board or part to go inside.</div></div>`;
  v.querySelectorAll(".crumb").forEach(e => e.onclick = () => { level = crumbs[+e.dataset.i][1]; sel = null; render(); });
  $("fit").onclick = () => { vb = null; render(); };
  v.querySelectorAll("[data-lm]").forEach(e => e.onclick = () => { arrange = e.dataset.lm; vb = null; render(); });
  if ($("out")) $("out").onclick = () => { level = crumbs[crumbs.length - 2][1]; sel = null; render(); };
  const svg = $("canvas");
  svg.addEventListener("wheel", e => { e.preventDefault(); const r0 = svg.getBoundingClientRect(); const f = e.deltaY > 0 ? 1.15 : 1 / 1.15;
    const ar = Math.max(vb.w / r0.width, vb.h / r0.height);
    const mx = vb.x + (e.clientX - r0.left) * ar, my = vb.y + (e.clientY - r0.top) * ar;
    vb.x = mx - (mx - vb.x) * f; vb.y = my - (my - vb.y) * f; vb.w *= f; vb.h *= f;
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); }, {passive: false});
  let drag = null;
  svg.onmousedown = e => { drag = {x: e.clientX, y: e.clientY, vx: vb.x, vy: vb.y, moved: false}; };
  window.onmousemove = e => { if (!drag) return; const r0 = svg.getBoundingClientRect(); const ar = Math.max(vb.w / r0.width, vb.h / r0.height);
    if (Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 3) drag.moved = true;
    vb.x = drag.vx - (e.clientX - drag.x) * ar; vb.y = drag.vy - (e.clientY - drag.y) * ar;
    svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`); };
  window.onmouseup = e => { const d = drag; drag = null; if (!d || d.moved) return;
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
  if (t === "a") return {t: "block", b: level.b, name: rest};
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
function classSection(clsName, inst){
  const c = M.classes[clsName]; if (!c) return "";
  return `<h3>${esc(c.name)}</h3>${c.doc ? `<p class="note">${esc(c.doc)}</p>` : ""}<h3>Parameters</h3>${paramTable(c, inst)}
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
  if (tab === "Results"){ el.innerHTML = runInspector(); return; }
  if (tab === "Import" || tab === "Tests"){ el.innerHTML = sideHelp(); return; }
  if (!sel){
    if (M.kind === "none" || !M.boards.length){ el.innerHTML = sideHelp(); return; }
    if (level.k === "system" && tab === "System"){
      h = `<h2>${esc(M.name)}</h2><p class="sub">${plural(M.boards.length, "board")}, ${plural(M.links.length, "link")}. Click a board, a port or a link; double-click a board to go inside.</p>
        <h3>Boards</h3><table>${M.boards.map(b => `<tr class="rowsel" data-b="${esc(b.name)}"><td>${esc(b.name)}</td><td class="sub">${esc(b.kind)}</td><td class="num">${plural(Object.keys(b.ports || {}).length, "port")}</td></tr>`).join("")}</table>`;
    } else {
      const b = board(level.b) || M.boards[0];
      h = boardSummary(b) + '<p class="note">Click a part or block to inspect it.</p>';
    }
    el.innerHTML = h;
    el.querySelectorAll("[data-b]").forEach(e => e.onclick = () => { sel = {t: "board", b: e.dataset.b}; render(); });
    return;
  }
  if (sel.t === "board"){ h = boardSummary(board(sel.b)) + `<div class="row"><button class="btn pri" id="goin">Open this board</button></div>`; }
  else if (sel.t === "part"){
    const p = part(sel.b, sel.ref); if (!p){ sel = null; return inspector(); }
    h = `<h2>${esc(p.ref)} <span class="sub" style="font-weight:400">${esc(p.value)}</span></h2>${chip(p.kind)}
      <p class="note">${esc(KDESC[p.kind] || "")}</p>
      <table><tr><td class="sub">Board</td><td>${esc(sel.b)}</td></tr><tr><td class="sub">Footprint</td><td>${esc(p.footprint)}</td></tr>
      ${p.mpn ? `<tr><td class="sub">MPN</td><td>${esc(p.mpn)}</td></tr>` : ""}
      ${p.datasheet && p.datasheet !== "~" ? `<tr><td class="sub">Datasheet</td><td class="mono" style="word-break:break-all">${esc(p.datasheet)}</td></tr>` : ""}
      <tr><td class="sub">Mapping rule</td><td>${esc(p.rule || "none")}</td></tr>
      ${p.flag ? `<tr><td class="sub">Note</td><td>${esc(p.flag)}</td></tr>` : ""}
      ${p.blocks.length ? `<tr><td class="sub">Blocks</td><td>${p.blocks.map(b => esc(b.name) + " (" + esc(b.cls) + ")").join(", ")}</td></tr>` : ""}</table>`;
    if (p.kind === "needs" || p.kind === "fixture"){ h += needsPanel(p); mounts.push(() => mountNeeds(p)); }
    if (p.kind === "port"){ h += connectPanel(sel.b, p.ref); mounts.push(() => mountConnect(sel.b, p.ref)); }
    h += `<h3>Pins</h3>${pinTable(p.pins)}`;
    if (p.blocks.length === 1){ h += classSection(p.blocks[0].cls, p.blocks[0]); mounts.push(() => mountClass(p.blocks[0].cls)); }
    else if (p.blocks.length > 1) h += `<p class="note">${p.blocks.length} blocks: double-click the part to see each one and its code.</p>`;
  } else if (sel.t === "block" || sel.t === "sub"){
    const b = board(sel.b);
    const blk = sel.t === "block" ? b.attached.find(a => a.name === sel.name) : part(sel.b, sel.ref)?.blocks.find(x => x.name === sel.name);
    if (!blk){ sel = null; return inspector(); }
    h = `<h2>${esc(blk.name)}</h2>${chip(sel.t === "block" ? "fixture" : "library")}
      <p class="note">${sel.t === "block" ? "A block the project adds to this board (a fixture, or a block of a Python board)." : `One of the blocks of ${esc(sel.ref)}.`}</p>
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
  if ($("goin")) $("goin").onclick = () => { level = {k: "board", b: sel.b}; sel = null; tab = "System"; render(); };
  if ($("unlink")) $("unlink").onclick = async () => { try { await api("remove_link", {index: sel.i}); sel = null; toast("Link removed", true); await reload(); } catch (e) { toast(e.message); } };
  mounts.forEach(f => f());
}
function boardSummary(b){
  if (!b) return "";
  const cnt = {}; b.parts.forEach(p => cnt[p.kind] = (cnt[p.kind] || 0) + 1);
  return `<h2>${esc(b.name)}</h2><p class="sub">${esc(b.kind)} board${b.source ? ` · <span class="mono">${esc(b.source)}</span>` : ""}</p>
    ${b.parts.length ? `<h3>Parts by how they were filled</h3><table>${Object.entries(cnt).map(([k, v]) => `<tr><td>${chip(k)}</td><td class="num">${v}</td></tr>`).join("")}</table>` : ""}
    ${b.attached.length ? `<h3>Blocks the project adds</h3><table>${b.attached.map(a => `<tr><td>${esc(a.name)}</td><td class="sub">${esc(a.cls)}</td></tr>`).join("")}</table>` : ""}
    <h3>Ports</h3>${Object.keys(b.ports || {}).length ? `<table>${Object.entries(b.ports).sort((a, c) => nat(a[0], c[0])).map(([k, v]) => `<tr><td>${esc(k)}</td><td class="sub">${plural(Object.keys(v).length, "pin")}</td></tr>`).join("")}</table>` : '<p class="note">None.</p>'}
    ${b.pcb ? `<h3>Files</h3><p class="mono">${esc(b.pcb)}</p>${b.sch ? `<p class="mono">${esc(b.sch)}</p>` : ""}` : ""}`;
}

/* ---------------------------------------------------------------- give a part a block */
let needsTab = "write";
function needsPanel(p){
  return `<h3>Give this part a block</h3>
    <div class="tabs2"><button data-nt="write" class="${needsTab === "write" ? "on" : ""}">Write a block</button><button data-nt="file" class="${needsTab === "file" ? "on" : ""}">Import a block file</button></div>
    <p class="note">${needsTab === "write" ? `A template from the part's pins. Fill in <code>build</code> (analog insides) and <code>process</code> (digital behaviour); cite the datasheet revision for every Param.` : "Pick a .py file that defines a Block class; it is copied into the project's blocks/ folder."}</p>
    ${needsTab === "file" ? '<div class="row"><input type="file" id="pyfile" accept=".py"></div>' : ""}
    <div class="row"><span class="sub">File</span><input class="txt grow" id="bfile"><span class="sub">Class</span><input class="txt" id="bcls" size="16"></div>
    <div class="editor short" id="ed-new"></div>
    <div class="row"><button class="btn pri" id="bsave">Save and map ${esc(p.ref)} to it</button></div><p class="note err" id="berr"></p>`;
}
async function mountNeeds(p){
  const b = sel.b;
  document.querySelectorAll("[data-nt]").forEach(e => e.onclick = () => { needsTab = e.dataset.nt; inspector(); });
  let text = "";
  try {
    const t = await api(`template?board=${encodeURIComponent(b)}&ref=${encodeURIComponent(p.ref)}`);
    $("bfile").value = t.file; $("bcls").value = t.cls; text = needsTab === "write" ? t.code : "";
  } catch (e) { $("berr").textContent = e.message; }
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
    } catch (e) { $("berr").textContent = e.message; }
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
  fillPorts();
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
function importPage(){
  const open = M.kind !== "none";
  return `<div class="page"><h2>Import</h2>
    <p class="sub">A workspace is a folder with a quirket.toml that lists its boards and the links between them. Open one, or pick an empty folder to start one.</p>
    <div class="row"><input class="txt grow" id="wpath" placeholder="Workspace folder" value="${esc(open ? M.root : "")}"><button class="btn" data-browse="wpath" data-dirs="1">Browse…</button><button class="btn pri" id="wopen">Open</button><button class="btn" id="wnew" title="Create the folder if it does not exist">New</button></div>
    ${M.error ? `<p class="err">Could not build the project: ${esc(M.error)}</p><p class="note">Fix or remove the board below; the files are unchanged.</p>` : ""}
    ${open ? `<h3>Add a board</h3>
    <div class="drop" id="drop">Drop a KiCad project folder (or its files), a .net netlist or a Touchstone .sNp here.<br><span class="note">Dropped files are copied into this workspace under imports/.</span></div>
    <div class="row"><input class="txt grow" id="bpath" placeholder="Or a path: project folder, quirket.toml, .kicad_pro, .net or .sNp"><button class="btn" data-browse="bpath">Browse…</button><input class="txt" id="bname" placeholder="Name (optional)" size="14"><button class="btn pri" id="badd">Add board</button></div>
    ${M.kind === "project" ? '<p class="note">This folder is a single-board project. Boards are combined in a workspace folder of their own; each board keeps its folder.</p>' : ""}
    <h3>Boards</h3>
    ${M.boards.length ? `<div class="cards">${M.boards.map(b => {
      const needs = b.parts.filter(p => p.kind === "needs").length;
      return `<div class="card"><b>${esc(b.name)}</b> <span class="sub">${esc(b.kind)}</span><p class="note mono" style="word-break:break-all">${esc(b.source || "")}</p>
        <p class="note">${b.parts.length ? plural(b.parts.length, "part") : plural(b.attached.length, "block")} · ${plural(Object.keys(b.ports || {}).length, "port")}${needs ? ` · <span style="color:var(--k-needs)">${needs} need a block</span>` : ""}</p>
        <div class="row"><button class="btn" data-goto="${esc(b.name)}">Show</button>${M.kind === "system" ? `<button class="btn bad" data-rm="${esc(b.name)}">Remove</button>` : ""}</div></div>`; }).join("")}</div>` : '<p class="note">None yet.</p>'}
    ${M.kind === "system" ? `<h3>Links</h3>${M.links.length ? `<table>${M.links.map((l, i) => `<tr><td>${esc(l.from)}</td><td class="sub">→</td><td>${esc(l.to)}</td><td class="sub">${l.via ? esc(l.via.block || "S-parameters") : "direct"}</td><td><button class="btn bad" data-unlink="${i}">Remove</button></td></tr>`).join("")}</table>` : '<p class="note">None yet. Link ports on the System step: click a port, pick the other board and port.</p>'}` : ""}` : ""}
    </div>`;
}
function mountImport(){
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
  try { await api("open", {path: $("wpath").value, create}); sel = null; level = {k: "system"}; vb = null; await reload(); }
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
function testsPage(){
  if (M.kind === "none" || !M.boards.length) return `<div class="page"><h2>Tests</h2><p class="note">Open a workspace with at least one board first.</p></div>`;
  if (!TESTS) return `<div class="page"><h2>Tests</h2><p class="note">Loading…</p></div>`;
  const busy = RUNS.find(r => r.status === "running");
  return `<div class="page"><h2>Tests</h2><p class="sub">Run a test on ${esc(M.name)}. Each run is saved in <span class="mono">runs/</span> beside quirket.toml with a manifest (what, when, which Quirket), and listed on the Results step.</p>
    ${busy ? `<p class="note">Running <b>${esc(busy.title)}</b> (${esc(busy.id)})…</p>` : ""}
    ${M.error ? `<p class="err">The project does not build: ${esc(M.error)}</p>` : ""}
    <div class="cards">${Object.entries(TESTS).map(([k, t]) => `<div class="card"><b>${esc(t.title)}</b><p class="note">${esc(t.doc)}</p>
      <table>${Object.entries(t.params).map(([pk, p]) => `<tr><td class="sub">${esc(p.label)}</td><td><input class="txt" data-tp="${k}.${pk}" value="${esc(p.default)}" size="18"${pk === "ports" || pk === "nets" ? ` list="netlist" placeholder="${esc(netHint())}"` : pk.startsWith("run_") ? ' list="runlist" placeholder="a transient run id"' : ""}></td></tr>`).join("")}</table>
      <div class="row"><button class="btn pri" data-run="${k}"${busy || M.error ? " disabled" : ""}>Run</button></div></div>`).join("")}</div>
    <datalist id="runlist">${RUNS.filter(r => (r.files || []).includes("result.qres")).map(r => `<option value="${esc(r.id)}">`).join("")}</datalist>
    <datalist id="netlist">${allNets().slice(0, 400).map(n => `<option value="${esc(n)}">`).join("")}</datalist></div>`;
}
function allNets(){
  const s = new Set();
  for (const b of M.boards){
    const pre = M.kind === "system" ? b.name + "/" : "";
    b.parts.forEach(p => Object.values(p.pins).forEach(n => n && !n.startsWith("unconnected") && s.add(n === "GND" ? n : pre + n)));
    b.attached.forEach(a => Object.values(a.nets).forEach(n => s.add(n === "GND" || n.includes("/") ? n : pre + n)));
  }
  return [...s].sort(nat);
}
function netHint(){ const n = allNets().filter(x => !isRail(x.split("/").pop())); return n.length > 1 ? `e.g. ${n[0]}, ${n[1]}` : "net names"; }
function mountTests(){
  document.querySelectorAll("[data-run]").forEach(b => b.onclick = async () => {
    const k = b.dataset.run, params = {};
    document.querySelectorAll(`[data-tp^="${k}."]`).forEach(i => params[i.dataset.tp.slice(k.length + 1)] = i.value.trim());
    try { const m = await api("run", {test: k, params}); toast(`Started ${m.title}`, true); await loadRuns(); render(); poll(m.id); }
    catch (e) { toast(e.message); }
  });
}
function poll(id){
  clearInterval(polling);
  const t0 = Date.now();
  polling = setInterval(async () => {
    let m; try { m = await api("run?id=" + encodeURIComponent(id)); } catch (e) { return; }
    $("status").textContent = m.status === "running" ? `running ${m.title}, ${Math.round((Date.now() - t0) / 1000)} s` : "";
    if (m.status === "running") return;
    clearInterval(polling); polling = null;
    await loadRuns();
    if (m.status === "done") toast(`${m.title} finished in ${m.seconds} s`, true); else toast(`${m.title} failed: ${m.error}`);
    selRun = m.id; tab = "Results"; render();
  }, 1000);
}
function fmtA(a){ return fmt(a) + "A"; }
function runSummary(r){
  if (r.status === "running") return `<p class="note">Still running…</p>`;
  if (r.status === "failed") return `<p class="err">${esc(r.error)}</p>`;
  const s = r.summary || {};
  if (r.test === "transient") return `<p class="sub">${s.steps} steps to ${fmt(s.stop_s)}s, ${s.nets} signals saved, ${r.seconds} s to run.</p>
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
  if (r.test === "verify_sparams") return `<p class="sub">Against ${esc(s.reference)}, every Sij within ${s.tol_db} dB at the file's ${s.freqs.length} frequencies.</p>
    <p style="font-size:15px;font-weight:600;color:${s.pass ? "var(--k-library)" : "var(--bad)"}">${s.pass ? "Pass" : "Fail"} (worst ${s.worst_db.toFixed(3)} dB)</p>
    <table><tr><th>Term</th><th>Largest difference (dB)</th><th></th></tr>${s.rows.map(x => `<tr><td>${x.s}</td><td class="num">${x.max_db.toFixed(4)}</td><td style="color:${x.pass ? "var(--k-library)" : "var(--bad)"}">${x.pass ? "pass" : "FAIL"}</td></tr>`).join("")}</table>${dbChart(s)}`;
  if (r.test === "sparams") return `<p class="sub">Ports ${s.ports.map(esc).join(", ")}, z0 ${s.z0} Ω, ${s.freqs.length} points; saved as <span class="mono">${esc(r.files[0])}</span>.</p>${dbChart(s)}`;
  return "";
}
const SCOL = ["#5aa9ff", "#4cc38a", "#e7b54a", "#b48cf2", "#ef6b6b", "#5ad1d1", "#c9a06a", "#8b919c"];
function dbChart(s){
  const W = 760, Hc = 340, L = 56, R = 16, T = 14, B = 40, f = s.freqs, logx = f[f.length - 1] / f[0] > 20;
  const X = v => L + (logx ? Math.log10(v / f[0]) / Math.log10(f[f.length - 1] / f[0]) : (v - f[0]) / (f[f.length - 1] - f[0])) * (W - L - R);
  const all = Object.values(s.db).flat().filter(Number.isFinite);
  let y1 = Math.min(10, Math.ceil(Math.max(...all) / 10) * 10), y0 = Math.max(-100, Math.floor(Math.min(...all) / 10) * 10);
  if (y1 - y0 < 20) y0 = y1 - 20;
  const Y = v => T + (y1 - Math.max(y0, Math.min(y1, v))) / (y1 - y0) * (Hc - T - B);
  let g = "";
  for (let v = y0; v <= y1; v += (y1 - y0) / 5) g += `<line x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--line)"/><text x="${L - 6}" y="${Y(v) + 4}" text-anchor="end" fill="var(--quiet)" font-size="11">${Math.round(v)}</text>`;
  const ticks = logx ? [] : [0, .25, .5, .75, 1].map(k => f[0] + k * (f[f.length - 1] - f[0]));
  if (logx) for (let e = Math.ceil(Math.log10(f[0])); e <= Math.log10(f[f.length - 1]); e++) ticks.push(10 ** e);
  for (const v of ticks) g += `<line x1="${X(v)}" x2="${X(v)}" y1="${T}" y2="${Hc - B}" stroke="var(--line)"/><text x="${X(v)}" y="${Hc - B + 16}" text-anchor="middle" fill="var(--quiet)" font-size="11">${fmt(v)}Hz</text>`;
  let k = 0, leg = "";
  for (const [name, ys] of Object.entries(s.db)){
    const c = SCOL[k++ % SCOL.length];
    g += `<path fill="none" stroke="${c}" stroke-width="1.6" d="${ys.map((y, i) => (i ? "L" : "M") + X(f[i]).toFixed(1) + " " + Y(y).toFixed(1)).join("")}"><title>${name}</title></path>`;
    leg += `<span><span class="dot" style="background:${c}"></span>${name}</span>`;
  }
  return `<div class="legend" style="margin:8px 0">${leg}</div><svg viewBox="0 0 ${W} ${Hc}" style="width:100%;max-width:${W}px;background:var(--panel);border:1px solid var(--line);border-radius:8px">${g}<text x="12" y="${Hc / 2}" fill="var(--quiet)" font-size="11" transform="rotate(-90 12 ${Hc / 2})" text-anchor="middle">dB</text></svg>`;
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
  for (const [name, ps] of Object.entries(series)){
    const c = SCOL[k++ % SCOL.length];
    g += `<path fill="none" stroke="${c}" stroke-width="${k === 1 ? 2.2 : 1.2}" opacity=".9" d="${ps.map((p, i) => (i ? "L" : "M") + X(p[0]).toFixed(1) + " " + Y(p[1]).toFixed(1)).join("")}"><title>${esc(name)}</title></path>`;
    leg += `<span><span class="dot" style="background:${c}"></span>${esc(name)}</span>`;
  }
  return `<div class="legend" style="margin:8px 0">${leg}</div><svg viewBox="0 0 ${W} ${Hc}" style="width:100%;max-width:${W}px;background:var(--panel);border:1px solid var(--line);border-radius:8px">${g}<text x="12" y="${Hc / 2}" fill="var(--quiet)" font-size="11" transform="rotate(-90 12 ${Hc / 2})" text-anchor="middle">V</text></svg>`;
}
function resultsPage(){
  if (M.kind === "none") return `<div class="page"><h2>Results</h2><p class="note">Open a workspace first.</p></div>`;
  const r = RUNS.find(x => x.id === selRun) || RUNS[0];
  if (r) selRun = r.id;
  return `<div class="page" style="max-width:none"><h2>Results</h2>
    ${RUNS.length ? `<table style="max-width:1100px"><tr><th>Run</th><th>Test</th><th>Status</th><th>Took</th><th>Quirket</th></tr>${RUNS.slice(0, 30).map(x => `<tr class="rowsel${x.id === selRun ? " on" : ""}" data-run-id="${esc(x.id)}"><td class="mono">${esc(x.id)}</td><td>${esc(x.title)}</td><td style="color:${x.status === "done" ? "var(--k-library)" : x.status === "failed" ? "var(--bad)" : "var(--k-needs)"}">${esc(x.status)}</td><td class="num">${x.seconds ?? ""} s</td><td class="mono sub">${esc(x.quirket)}</td></tr>`).join("")}</table>
      ${r ? `<h3>${esc(r.title)} · ${esc(r.id)}</h3>${runSummary(r)}` : ""}` : '<p class="note">No runs yet. Start one on the Tests step.</p>'}</div>`;
}
function mountResults(){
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
function showViewer(){
  const v = $("viewer"); if (!v) return;
  v.innerHTML = `<iframe src="/?run=${encodeURIComponent(viewerRun)}" title="Waveform and board viewer" style="width:100%;height:78vh;border:1px solid var(--line);border-radius:8px;margin-top:10px;background:var(--bg)"></iframe>`;
}
function runInspector(){
  const r = RUNS.find(x => x.id === selRun);
  if (!r) return sideHelp();
  return `<h2>${esc(r.title)}</h2><table><tr><td class="sub">Run</td><td class="mono">${esc(r.id)}</td></tr><tr><td class="sub">Status</td><td>${esc(r.status)}</td></tr>
    <tr><td class="sub">Started</td><td>${esc(r.started)}</td></tr><tr><td class="sub">Took</td><td>${r.seconds ?? "–"} s</td></tr>
    <tr><td class="sub">Quirket</td><td class="mono">${esc(r.quirket)}</td></tr><tr><td class="sub">Project</td><td class="mono" style="word-break:break-all">${esc(r.project)}</td></tr>
    <tr><td class="sub">Folder</td><td class="mono" style="word-break:break-all">${esc(r.dir)}</td></tr></table>
    <h3>Parameters</h3>${Object.keys(r.params || {}).length ? pinTable(r.params, ["Name", "Value"]) : '<p class="note">Defaults.</p>'}
    <h3>Files</h3>${(r.files || []).map(f => `<p class="mono">${esc(f)}</p>`).join("") || '<p class="note">None.</p>'}`;
}

/* ================================================================ render */
function render(){
  $("steps").innerHTML = STEPS.map((s, i) => `<button class="step${s === tab ? " on" : ""}" data-s="${s}"><span class="n">${i + 1}</span>${s}</button>`).join("");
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

(async () => {
  try { TESTS = await api("tests"); } catch (e) { TESTS = {}; }
  await reload(); await loadRuns();
  const busy = RUNS.find(r => r.status === "running"); if (busy) poll(busy.id);
  if (M.boards.length) { tab = "System"; render(); }
})();

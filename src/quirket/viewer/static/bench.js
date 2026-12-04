/* Quirket app (M7): the Test benches page (step 4).
   A test bench is what drives which nets, how long the board settles, part settings and
   fixtures, and the tests that run on it ([[bench.NAME.test]]). The page edits one bench at a
   time as a form or as its TOML; both are views of the same [bench.NAME] tables, which the
   server checks (/api/app/bench_preview) and writes (save_bench). Uses lab.js's globals. */
"use strict";

/* ---------------------------------------------------------------- state */
const BS = {sel: null, drafts: {}, mode: "form", pv: {}, menu: false, openTest: null, queue: [], delArm: false};
const KINDS = {
  dc: {label: "DC", fields: [["dc", "Level", "V"]], make: () => ({dc: 3.3})},
  step: {label: "Step", fields: [["from", "From", "V"], ["to", "To", "V"], ["at", "At", "s"], ["rise", "Rise", "s"]],
    make: () => ({from: 0, to: 3.3, at: 10e-6, rise: 1e-9})},
  pwl: {label: "PWL", fields: [["pwl", "Points: t, V; t, V", ""]], make: () => ({pwl: [[0, 0], [10e-6, 0], [20e-6, 3.3]]})},
  clock: {label: "Clock", fields: [["clock", "Frequency", "Hz"], ["high", "High", "V"], ["low", "Low", "V"], ["duty", "Duty", ""], ["delay", "Delay", "s"]],
    make: () => ({clock: 1e6, high: 3.3})},
  bits: {label: "Bits", fields: [["bits", "Bits (or prbs N)", ""], ["rate", "Rate", "bit/s"], ["high", "High", "V"], ["delay", "Delay", "s"]],
    make: () => ({bits: "10110010", rate: 1e6, high: 3.3})},
  uart: {label: "UART", fields: [["uart", "Bytes, hex (or prbs N)", ""], ["baud", "Baud", ""], ["high", "High", "V"], ["delay", "Delay", "s"]],
    make: () => ({uart: "48 69", baud: 115200, high: 3.3, delay: 5e-6})},
  rf: {label: "RF signal", fields: [["rf", "Carrier", "Hz"], ["dbm", "Power, dBm (or t, dBm; t, dBm)", ""], ["z0", "Source ohms", ""]],
    make: () => ({rf: 1e9, dbm: -30})},
  load: {label: "RF load", fields: [["load", "Ohms", ""]], make: () => ({load: 50})},
  i2c: {label: "I2C", fields: [["i2c", "Script: 38: 01 00; 50 / 2; wait 1m", ""], ["sda", "SDA net", ""], ["rate", "Rate", "Hz"], ["delay", "Delay", "s"]],
    make: () => ({i2c: "50: 00 00 / 2", sda: firstNet(1), rate: 100e3, delay: 10e-6})},
  // a drive the Form has no fields for (from the TOML): shown, kept as it is, edited as TOML
  other: {label: "Other", fields: [], make: null}};
const TEXT_FIELDS = new Set(["bits", "uart", "pwl", "dbm", "i2c", "sda"]);
const NET_FIELDS = new Set(["sda"]);
const clone = x => JSON.parse(JSON.stringify(x ?? null));

/* numbers as people type them: 10u, 10 µs, 1.5k, 2 MHz, 3.3 V, 1e-6 */
function parseSI(s){
  const m = String(s).trim().replace(/,/g, "").match(/^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*([pnuµmkMG]?)([a-zA-Z/]*)$/);
  if (!m) return NaN;
  let [, n, p, unit] = m;
  if (!p && /^[pnumkMG]/.test(unit) && unit.length > 1 && !/^(bit|baud)/i.test(unit)){ p = unit[0]; }
  // rounded to 12 digits: 20u is 2e-05 in the TOML, not 1.9999999999999998e-05
  return +(+n * ({p: 1e-12, n: 1e-9, u: 1e-6, "µ": 1e-6, m: 1e-3, "": 1, k: 1e3, M: 1e6, G: 1e9}[p] ?? 1)).toPrecision(12);
}
const si = (v, unit) => typeof v === "number" ? (v === 0 ? "0 " : fmt(v)) + (unit || "") : String(v ?? "");
const siT = v => fmt(v).replace(" ", "") || "0";
const ntxt = v => String(+Number(v).toPrecision(6));  // a number as a test setting

/* ---------------------------------------------------------------- drives as rows */
function kindOf(spec){
  if (typeof spec === "number") return "dc";
  if (!spec || typeof spec !== "object") return "other";
  if (Array.isArray(spec.pwl) && spec.pwl.length === 3 && Object.keys(spec).length === 1){
    const [a, b, c] = spec.pwl;
    if (+a[0] === 0 && +a[1] === +b[1] && +c[0] > +b[0]) return "step";
  }
  // a kind the Form has no fields for (sine, r, ...) is kept whole as "other", never read as DC
  return ["dc", "pwl", "clock", "bits", "uart", "rf", "load", "i2c"].find(k => k in spec) || "other";
}
function rowOf(net, spec){
  const kind = kindOf(spec);
  if (kind === "step"){ const [, b, c] = spec.pwl; return {net, kind, spec: {from: +b[1], to: +c[1], at: +b[0], rise: c[0] - b[0]}}; }
  if (typeof spec === "number") return {net, kind, spec: {dc: spec}};
  return {net, kind, spec: clone(spec)};
}
function driveOf(row){
  const s = row.spec;
  if (row.kind === "step") return {pwl: [[0, s.from], [s.at, s.from], [s.at + (s.rise || 1e-9), s.to]]};
  if (row.kind === "other") return clone(s);
  if (row.kind === "dc" && Object.keys(s).length === 1) return s.dc;
  return clone(s);
}

/* ---------------------------------------------------------------- the bench being edited */
function benchList(){ return (M.benches || {list: {}}).list; }
function draft(){ return BS.drafts[BS.sel] || null; }
function openBench(name){
  if (!BS.drafts[name]){
    const b = benchList()[name]; if (!b) return;
    BS.drafts[name] = {old: name, name, b: clone(b.raw), rows: null, dirty: false, src: "file", text: null,
      def: (M.benches.default || "") === name};
  }
  BS.sel = name; BS.delArm = false; BS.openTest = null;
  preview();
}
function rows(d){
  if (!d.rows) d.rows = Object.entries(d.b.drive || {}).map(([n, s]) => rowOf(n, s));
  return d.rows;
}
function syncDrive(d){
  const out = {};
  for (const r of rows(d)) if (r.net.trim()) out[r.net.trim()] = driveOf(r);
  if (Object.keys(out).length || d.b.drive) d.b.drive = out;
}
function touched(d, src = "form"){
  d.dirty = true; d.src = src;
  if (src === "form"){ syncDrive(d); d.text = null; }
  const save = $("bt-save"); if (save) save.disabled = false;
  const r = document.querySelector(`[data-bt-pick="${CSS.escape(BS.sel)}"] .dirty`); if (r) r.hidden = false;
}
/* the server's view of the bench: its TOML, the stop time, lanes for the timeline, the first error */
let pvTimer = null, pvSeq = 0;
function preview(fromText){
  clearTimeout(pvTimer);
  pvTimer = setTimeout(async () => {
    const d = draft(); if (!d) return;
    const seq = ++pvSeq, key = BS.sel;
    let p;
    try { p = await api("bench_preview", fromText ? {text: d.text} : {spec: {name: d.name, bench: d.b}}); }
    catch (e) { p = {error: e.message}; }
    if (seq !== pvSeq) return;
    BS.pv[key] = p;
    if (fromText && !p.error && p.bench){
      d.b = p.bench; d.name = p.name; d.rows = null;
      const n = $("bt-name"); if (n && document.activeElement !== n) n.value = d.name;
    }
    if (tab !== "Tests" || BS.sel !== key) return;
    drawTimeline(); drawChecks(); drawSparks();
    if (!document.activeElement || !document.activeElement.closest("#insp")) inspector();
  }, fromText ? 350 : 150);
}
function uniqueName(base){
  const L = benchList(); let n = base, k = 2;
  while (L[n] || BS.drafts[n]) n = `${base}_${k++}`;
  return n;
}
function firstNet(skip = 0){
  const n = allNets().filter(x => !isRail(x.split("/").pop()));
  return n[skip] || n[0] || "NET";
}
/* outlines for a new bench: a starting point with the fields a kind of test needs filled */
function outlines(){
  const ports = openPorts(), t = {type: "sparams", at: [5e-6, 15e-6]};
  if (ports.length >= 2) t.ports = ports.join(", ");
  return [
    ["blank", "Blank", "Settle time only; add drives yourself.", () => ({doc: "", settle: 20e-6})],
    ["static", "Static levels", "Fixed voltages on a few nets: enables, mode pins, a bias.", () => ({doc: "Static levels", settle: 20e-6, drive: {[firstNet()]: 3.3}})],
    ["link", "Digital link", "A clock and a bit pattern into a digital input.", () => ({doc: "Clock and data", settle: 5e-6,
      drive: {[firstNet()]: {clock: 1e6, high: 3.3}, [firstNet(1)]: {bits: "10110010", rate: 1e6, high: 3.3, delay: 2e-6}}})],
    ["uart", "UART", "Bytes into a serial input, with byte labels on the timeline.", () => ({doc: "UART bytes", settle: 5e-6,
      drive: {[firstNet()]: {uart: "48 69", baud: 115200, high: 3.3, delay: 5e-6}}})],
    ["rf", "Board states for RF", "A control net that switches; a frequency-domain test reads the board at marked times.", () => ({doc: "Board states for RF", settle: 5e-6,
      drive: {[firstNet()]: {pwl: [[0, 0], [10e-6, 0], [10.001e-6, 3.3]]}}, test: [t]})]];
}
function newBench(key){
  let b, name;
  if (key === "copy"){ const d = draft(); if (!d) return; b = clone(d.b); name = uniqueName(d.name + "_copy"); }
  else { const o = outlines().find(x => x[0] === key); b = o[3](); name = uniqueName(key === "blank" ? "bench" : key); }
  BS.drafts[name] = {old: "", name, b, rows: null, dirty: true, src: "form", text: null, def: false};
  BS.sel = name; BS.menu = false; BS.mode = "form"; BS.openTest = null;
  render(); preview();
}

/* ---------------------------------------------------------------- page */
function testsPage(){
  if (M.kind === "none" || !M.boards.length) return `<div class="page"><h2>Test benches</h2><p class="note">Open a workspace with at least one board first.</p></div>`;
  if (!TESTS) return `<div class="page"><h2>Test benches</h2><p class="note">Loading…</p></div>`;
  const L = benchList(), names = Object.keys(L).sort(nat);
  forThisProject();
  const special = k => k === "__start" || k === "__run" || k.startsWith("test:") || k.startsWith("quick:");
  if (BS.sel === null || (!special(BS.sel) && !BS.drafts[BS.sel] && !L[BS.sel])) BS.sel = M.benches.default || names[0] || "__start";
  if (!special(BS.sel) && !BS.drafts[BS.sel]) openBench(BS.sel);
  const drafts = Object.values(BS.drafts).filter(d => !d.old);
  const busy = RUNS.find(r => r.status === "running");
  const pick = (k, label, extra = "", dirty = false) => `<div class="tbpick${BS.sel === k ? " on" : ""}" data-bt-pick="${esc(k)}">${label}${extra}<span class="dirty" title="Unsaved changes"${dirty ? "" : " hidden"}>●</span></div>`;
  const rail = `<div class="tbrail"><div class="tbhead">Test benches</div>
    ${names.map(n => pick(n, esc(n), (n === M.benches.default ? ' <span class="tag">default</span>' : "") + (L[n].tests.length ? ` <span class="tag">${L[n].tests.length}</span>` : ""), BS.drafts[n]?.dirty)).join("")}
    ${drafts.map(d => pick(d.name, esc(d.name), ' <span class="tag">new</span>', true)).join("")}
    ${!names.length && !drafts.length ? '<p class="note" style="padding:0 10px">No benches yet.</p>' : ""}
    <div class="tbnew"><button class="btn pri" id="bt-new">+ New bench</button>
      ${BS.menu ? `<div class="tbmenu">${outlines().map(([k, l, doc]) => `<div data-bt-outline="${k}"><b>${esc(l)}</b><span class="note">${esc(doc)}</span></div>`).join("")}
        ${draft() ? `<div data-bt-outline="copy"><b>Copy of ${esc(draft().name)}</b><span class="note">The bench open now, under a new name.</span></div>` : ""}</div>` : ""}</div>
    ${testsRail(pick)}${pick("__run", "Run settings")}</div>`;
  let main;
  if (BS.sel === "__start") main = startPage();
  else if (isTestSel()) main = testMain();
  else if (BS.sel.startsWith("quick:")) main = quickTest(busy);
  else if (BS.sel === "__run") main = `<div class="tbmain"><h2>Run settings</h2>${runSettings()}</div>`;
  else main = benchMain(busy);
  return `<div class="tb">${rail}${main}</div>
    <datalist id="runlist">${RUNS.filter(r => (r.files || []).includes("result.qres")).map(r => `<option value="${esc(r.id)}">`).join("")}</datalist>
    <datalist id="netlist">${allNets().slice(0, 400).map(n => `<option value="${esc(n)}">`).join("")}</datalist>`;
}
/* one of Quirket's own tests, run once with settings typed here */
function quickTest(busy){
  const [k, t, why] = testOrder().find(x => x[0] === BS.sel.slice(6)) || [];
  if (!t) return '<div class="tbmain"><p class="note">Pick a quick test.</p></div>';
  const field = ([pk, p]) => `<tr><td class="sub" title="${esc(p.label)}">${esc(p.label.split(" (")[0])}</td><td><div class="row" style="margin:0;flex-wrap:nowrap">${p.choices ? `<select class="txt" id="tp-${k}-${pk}" data-tp="${k}.${pk}">${Object.entries(choicesOf(p)).map(([v, l]) => `<option value="${esc(v)}"${(testVals[k + "." + pk] ?? testDefault(k, pk, p)) === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>` : `<input class="txt" id="tp-${k}-${pk}" data-tp="${k}.${pk}" value="${esc(testVals[k + "." + pk] ?? testDefault(k, pk, p))}" size="18"${pk === "ports" || pk === "nets" ? ` list="netlist" placeholder="${esc(netHint())}"` : pk.startsWith("run_") ? ' list="runlist" placeholder="a transient run id"' : ""}>`}${pk === "reference" ? `<button class="btn" data-browse="tp-${k}-${pk}">Browse…</button>` : ""}</div></td></tr>`;
  return `<div class="tbmain"><h2>Quick test: ${esc(t.title)}</h2><p class="sub">${esc(t.doc)}</p>
    ${busy ? runCard(busy) : ""}${M.error ? `<p class="err">The project does not build: ${esc(M.error)}</p>` : ""}
    <div class="card" style="max-width:520px">${why ? `<p class="note warn">${esc(why)}</p>` : ""}
      <table>${Object.entries(t.params).map(field).join("")}</table>
      <div class="row"><button class="btn pri" data-run="${esc(k)}"${busy || M.error || why ? " disabled" : ""}>Run</button></div></div></div>`;
}
function benchMain(busy){
  const d = draft(); if (!d) return '<div class="tbmain"><p class="note">Pick a bench, or make one with + New bench.</p></div>';
  const pv = BS.pv[BS.sel] || {}, b = d.b;
  return `<div class="tbmain">${busy ? runCard(busy) : ""}
    <div class="tbtop"><input class="txt tbname" id="bt-name" value="${esc(d.name)}" title="Name: letters, digits, _ and -" spellcheck="false">
      <input class="txt grow" id="bt-doc" value="${esc(b.doc || "")}" placeholder="What this bench does">
      <label class="note"><input type="checkbox" id="bt-def"${d.def ? " checked" : ""}> Default</label>
      <button class="btn" id="bt-dup" title="A copy of this bench under a new name">Duplicate</button>
      <button class="btn bad" id="bt-del">${BS.delArm ? "Confirm delete" : "Delete"}</button>
      <button class="btn pri" id="bt-save"${d.dirty ? "" : " disabled"}>Save</button></div>
    <div class="row note"><span>Settle</span><input class="txt small" data-bt-top="settle" value="${esc(si(b.settle ?? 20e-6, "s"))}" title="How long the board runs before a frequency-domain test reads its state">
      <span>Stop</span><input class="txt small" data-bt-top="stop" value="${esc(b.stop == null ? "" : si(b.stop, "s"))}" placeholder="auto" title="Blank: the run's stop time, or long enough to show every change and mark">
      <span id="bt-stopnote">${pv.stop && b.stop == null ? `auto: ${esc(si(pv.stop, "s"))}` : ""}</span>
      ${Object.keys(b.params || {}).length || (b.fixture || []).length || Object.keys(b.stimulus || {}).length ? `<span>· also ${esc([Object.keys(b.params || {}).length ? `part settings for ${Object.keys(b.params).join(", ")}` : "", (b.fixture || []).length ? plural(b.fixture.length, "fixture") : "", Object.keys(b.stimulus || {}).length ? `stimulus for ${Object.keys(b.stimulus).join(", ")}` : ""].filter(Boolean).join(", "))} (TOML tab)</span>` : ""}</div>
    <h3>Stimulus</h3><div id="bt-tl" class="tbtl"></div>
    <p class="note">Drag a red mark to move the time a frequency-domain test reads the board; click empty time to add one, double-click a mark to remove it.</p>
    <div class="tabs2"><button data-bt-mode="form"${BS.mode === "form" ? ' class="on"' : ""}>Form</button><button data-bt-mode="toml"${BS.mode === "toml" ? ' class="on"' : ""}>TOML</button></div>
    ${BS.mode === "form" ? driveForm(d) : `<div class="editor" id="bt-ed"></div><p class="note">This bench's tables as quirket.toml has them, comments kept. Saving from here writes the text as it is.</p>`}
    <p class="note err" id="bt-err"></p></div>`;
}
function driveForm(d){
  const rs = rows(d);
  return `<table class="tbdrives"><tr><th>Net</th><th>Kind</th><th>Settings</th><th>Shape</th><th></th></tr>
    ${rs.map((r, i) => `<tr><td><input class="txt" data-bt-net="${i}" value="${esc(r.net)}" list="netlist" size="14" spellcheck="false"></td>
      <td><select class="txt" data-bt-kind="${i}">${Object.entries(KINDS).filter(([k]) => k !== "other" || r.kind === "other").map(([k, x]) => `<option value="${k}"${k === r.kind ? " selected" : ""}>${x.label}</option>`).join("")}</select></td>
      <td><div class="tbfields">${r.kind === "other" ? `<span class="note" data-bt-other="${i}">${esc(tomlish(r.spec))}: kept as written; edit it in TOML.</span>` : KINDS[r.kind].fields.map(([f, l, u]) => `<label><span>${esc(l)}</span><input class="txt" data-bt-f="${i}.${f}" value="${esc(fieldText(r, f, u))}" size="${TEXT_FIELDS.has(f) ? 18 : 7}"${NET_FIELDS.has(f) ? ' list="netlist"' : ""} spellcheck="false"></label>`).join("")}</div></td>
      <td><svg class="spark" data-spark="${i}" width="120" height="26"></svg></td>
      <td><button class="btn" data-bt-rm="${i}" title="Remove this drive">×</button></td></tr>`).join("")}</table>
    <div class="row"><button class="btn" id="bt-add">+ Add drive</button><span class="note">Nets in a system are board/NET. A drive on a net whose pins are all digital becomes a logic pattern; on any other net, an ideal voltage source.</span></div>`;
}
function tomlish(v){
  if (Array.isArray(v)) return `[${v.map(tomlish).join(", ")}]`;
  if (v && typeof v === "object") return `{ ${Object.entries(v).map(([k, x]) => `${k} = ${tomlish(x)}`).join(", ")} }`;
  return typeof v === "string" ? JSON.stringify(v) : String(v);
}
function fieldText(r, f, unit){
  const s = r.spec;
  if (f === "pwl") return (s.pwl || []).map(([t, v]) => `${siT(t)}, ${+(+v).toPrecision(6)}`).join("; ");
  if (f === "dbm") return Array.isArray(s.dbm) ? s.dbm.map(([t, v]) => `${siT(t)}, ${v}`).join("; ") : String(s.dbm ?? "");
  if (f === "rf" && Array.isArray(s.rf)) return s.rf.map(x => si(x, "Hz")).join(", ");
  if ((f === "bits" || f === "uart") && "prbs" in s) return `prbs ${s.prbs}`;
  if (s[f] === undefined) return "";
  return TEXT_FIELDS.has(f) ? String(s[f]) : si(s[f], unit);
}
function setField(r, f, txt){
  const s = r.spec; txt = txt.trim();
  if (f === "pwl"){
    const pts = txt.split(";").map(x => x.trim()).filter(Boolean).map(x => x.split(/[,\s]+/).filter(Boolean).map(parseSI));
    if (!pts.length || pts.some(p => p.length !== 2 || p.some(isNaN))) return false;
    s.pwl = pts; return true;
  }
  if (f === "dbm"){
    const one = parseSI(txt);
    if (!isNaN(one)){ s.dbm = one; return true; }
    const pts = txt.split(";").map(x => x.trim()).filter(Boolean).map(x => x.split(/[,\s]+/).filter(Boolean).map(parseSI));
    if (!pts.length || pts.some(p => p.length !== 2 || p.some(isNaN))) return false;
    s.dbm = pts; return true;
  }
  if (f === "rf" && txt.includes(",")){
    const fs = txt.split(",").map(parseSI); if (fs.some(isNaN)) return false;
    s.rf = fs; return true;
  }
  if (f === "i2c" || f === "sda"){ if (!txt) return false; s[f] = txt; return true; }
  if (f === "bits" || f === "uart"){
    const m = txt.match(/^prbs\s*(\d+)$/i);
    if (m){ s.prbs = +m[1]; if (!(f in s)) s[f] = ""; }  // the kind's key stays: it names the kind
    else { delete s.prbs; s[f] = txt; }
    return true;
  }
  if (!txt){ if (["dc", "clock", "rate", "baud", "from", "to", "at", "rf", "load"].includes(f)) return false; delete s[f]; return true; }
  const v = parseSI(txt); if (isNaN(v)) return false;
  s[f] = v; return true;
}

/* ---------------------------------------------------------------- timeline */
function marksOf(d){
  const out = [];
  (d.b.test || []).forEach((t, ti) => {
    const at = Array.isArray(t.at) ? t.at : String(t.at ?? "").split(/[,\s]+/).filter(Boolean);
    at.forEach((x, k) => { const v = typeof x === "number" ? x : parseSI(x); if (!isNaN(v)) out.push({ti, k, t: v}); });
  });
  return out;
}
const RF_TYPES = () => Object.entries(TESTS).filter(([, t]) => "at" in t.params).map(([k]) => k);
function niceTicks(stop){
  const raw0 = stop / 6, p = 10 ** Math.floor(Math.log10(raw0)), step = [1, 2, 5, 10].map(m => m * p).find(s => s >= raw0);
  const out = []; for (let t = 0; t <= stop * 1.0001; t += step) out.push(t); return out;
}
function drawTimeline(d = draft(), pv = BS.pv[BS.sel] || {}, readOnly = false){
  const el = $("bt-tl"); if (!el || !d) return;
  const lanes = pv.lanes || [], stop = pv.stop || +d.b.stop || 1e-4;
  const settle = +(d.b.settle ?? 20e-6), marks = marksOf(d);
  const W = Math.max(400, el.clientWidth), L = 150, R = 14, LH = 38, top = 22, H = top + Math.max(1, lanes.length) * LH + 22;
  const x = t => L + (t / stop) * (W - L - R);
  let s = `<svg width="${W}" height="${H}" id="bt-svg">`;
  for (const t of niceTicks(stop)){ const X = x(t);
    s += `<line x1="${X}" y1="${top - 4}" x2="${X}" y2="${H - 18}" class="grid"/><text x="${X}" y="${H - 5}" text-anchor="middle" class="ax">${esc(siT(t))}s</text>`; }
  if (!lanes.length) s += `<text x="${L}" y="${top + 22}" class="ax">No drives: the board runs as built (supplies only).</text>`;
  lanes.forEach((ln, i) => {
    const y0 = top + i * LH, y1 = y0 + LH - 10;
    s += `<text x="8" y="${y0 + 13}" class="lname">${esc(ln.net.length > 20 ? "…" + ln.net.slice(-19) : ln.net)}</text><text x="8" y="${y0 + 26}" class="ax">${esc((KINDS[kindOf((d.b.drive || {})[ln.net])] || {}).label || ln.kind)}</text>`;
    s += `<line x1="${L}" y1="${y1}" x2="${W - R}" y2="${y1}" class="base"/>`;
    if (ln.error){ s += `<text x="${L + 4}" y="${y0 + 18}" class="lerr">${esc(ln.error)}</text>`; return; }
    if (ln.dense){
      const yv = v => y1 - (ln.hi === ln.lo ? 0 : (v - Math.min(0, ln.lo)) / (ln.hi - Math.min(0, ln.lo)) * (y1 - y0 - 4));
      s += `<line x1="${L}" y1="${yv(ln.lo)}" x2="${x(ln.t0)}" y2="${yv(ln.lo)}" class="wave"/><rect x="${x(ln.t0)}" y="${yv(ln.hi)}" width="${Math.max(1, W - R - x(ln.t0))}" height="${Math.max(1, yv(ln.lo) - yv(ln.hi))}" class="dense"/>`;
      return;
    }
    if (ln.unit === "ohm"){ s += `<text x="${L + 4}" y="${y0 + 18}" class="ax">${esc(ln.pts[0][1])} ohm to ground</text>`; return; }
    if (ln.bus){  // transfers on a bus: boxes with what each sends, no voltage (the pull-ups set it)
      let lastX = -1e9;
      for (const [a, b, lab] of ln.bus){ if (a > stop) continue; const X = x(a);
        s += `<rect x="${X}" y="${y0 + 12}" width="${Math.max(2, x(Math.min(b, stop)) - X)}" height="${y1 - y0 - 14}" class="dense" data-bus="${esc(lab)}"/>`;
        if (X - lastX >= 60){ lastX = X; s += `<text x="${X + 2}" y="${y0 + 8}" class="blab">${esc(lab)}</text>`; } }
      return;
    }
    const pts = ln.pts || [], vs = pts.map(p => p[1]), lo = ln.unit ? Math.min(...vs) - 10 : Math.min(0, ...vs), hi = Math.max(...vs, lo + 1e-12);
    const yv = v => y1 - (v - lo) / (hi - lo) * (y1 - y0 - 4);
    const xy = pts.filter(p => p[0] <= stop).map(p => `${x(p[0]).toFixed(1)},${yv(p[1]).toFixed(1)}`);
    const last = pts.filter(p => p[0] <= stop).pop() || pts[0];
    if (last) xy.push(`${x(stop).toFixed(1)},${yv(last[1]).toFixed(1)}`);
    s += `<polyline points="${xy.join(" ")}" class="wave"/><text x="${W - R - 2}" y="${y0 + 8}" text-anchor="end" class="ax">${esc(ln.unit ? `${hi} ${ln.unit}` : si(hi, "V"))}</text>`;
    let lastX = -1e9;
    for (const [t, lab] of ln.labels || []){ const X = x(t); if (t > stop || X - lastX < 34) continue; lastX = X;
      s += `<text x="${X + 2}" y="${y0 + 8}" class="blab">${esc(lab)}</text>`; }
  });
  const Xs = x(Math.min(settle, stop));
  s += `<rect x="${L}" y="${top - 4}" width="${Xs - L}" height="${H - top - 14}" class="settlebg"/><line x1="${Xs}" y1="${top - 8}" x2="${Xs}" y2="${H - 18}" class="settle"/><text x="${Xs - 4}" y="${top - 10}" text-anchor="end" class="ax">settle ${esc(siT(settle))}s</text>`;
  for (const m of marks){ const X = x(Math.min(m.t, stop));
    s += `<g class="mark" data-mark="${m.ti}.${m.k}"><line x1="${X}" y1="${top - 8}" x2="${X}" y2="${H - 18}"/><circle cx="${X}" cy="${top - 8}" r="5"/><rect x="${X - 6}" y="${top - 14}" width="12" height="${H - top - 2}" fill="transparent"/>
      <text x="${X + 7}" y="${H - 20}">${esc(siT(m.t))}s</text></g>`; }
  s += `<line id="bt-cur" x1="0" y1="${top - 4}" x2="0" y2="${H - 18}" class="cur" visibility="hidden"/><text id="bt-curt" x="0" y="${top + 2}" class="ax" visibility="hidden"></text></svg>`;
  el.innerHTML = s;
  const svg = $("bt-svg"), tOf = ev => { const r = svg.getBoundingClientRect(); return Math.max(0, Math.min(stop, (ev.clientX - r.left - L) / (W - L - R) * stop)); };
  svg.onmousemove = ev => {
    const r = svg.getBoundingClientRect(), X = ev.clientX - r.left, on = X >= L && X <= W - R;
    const c = $("bt-cur"), ct = $("bt-curt"); c.setAttribute("visibility", on ? "visible" : "hidden"); ct.setAttribute("visibility", on ? "visible" : "hidden");
    if (!on) return;
    c.setAttribute("x1", X); c.setAttribute("x2", X); ct.setAttribute("x", X + 4); ct.textContent = siT(tOf(ev)) + "s";
  };
  svg.onmouseleave = () => { $("bt-cur").setAttribute("visibility", "hidden"); $("bt-curt").setAttribute("visibility", "hidden"); };
  if (readOnly) return;
  svg.onclick = ev => {
    if (ev.target.closest(".mark") || ev.clientX - svg.getBoundingClientRect().left < L) return;
    addMark(+tOf(ev).toPrecision(3));
  };
  svg.querySelectorAll(".mark").forEach(g => {
    const [ti, k] = g.dataset.mark.split(".").map(Number);
    g.ondblclick = ev => { ev.stopPropagation(); const t = d.b.test[ti]; t.at = atList(t).filter((_, j) => j !== k); if (!t.at.length) delete t.at; touched(d); drawTimeline(); preview(); };
    g.onmousedown = ev => {
      ev.preventDefault(); ev.stopPropagation();
      const t = d.b.test[ti]; t.at = atList(t);
      window.onmousemove = e2 => { t.at[k] = +tOf(e2).toPrecision(3); touched(d); drawTimeline(); };
      window.onmouseup = () => { window.onmousemove = window.onmouseup = null; t.at.sort((a, b2) => a - b2); preview(); };
    };
  });
}
const atList = t => (Array.isArray(t.at) ? t.at : String(t.at ?? "").split(/[,\s]+/).filter(Boolean)).map(v => typeof v === "number" ? v : parseSI(v)).filter(v => !isNaN(v));
function addMark(t){
  const d = draft(); if (!d) return;
  const rf = RF_TYPES(), ti = (d.b.test || []).findIndex(x => rf.includes(x.type));
  if (ti < 0){ toast(`Add a frequency-domain test to this bench first (${rf.map(k => TESTS[k].title).join(", ")}); its marks are the times it reads the board.`); return; }
  const tt = d.b.test[ti], at = atList(tt);
  if (!at.includes(t)) at.push(t);
  tt.at = at.sort((a, b) => a - b); touched(d); drawTimeline(); preview();
}
function drawSparks(){
  const d = draft(), pv = BS.pv[BS.sel] || {}; if (!d) return;
  const byNet = Object.fromEntries((pv.lanes || []).map(l => [l.net, l])), stop = pv.stop || 1;
  document.querySelectorAll("[data-spark]").forEach(svg => {
    const r = rows(d)[+svg.dataset.spark], ln = r && byNet[r.net.trim()];
    if (!ln){ svg.innerHTML = ""; return; }
    if (ln.error){ svg.innerHTML = `<text x="2" y="16" class="lerr">error</text>`; return; }
    if (ln.dense){ svg.innerHTML = `<rect x="${2 + ln.t0 / stop * 116}" y="4" width="${116 - ln.t0 / stop * 116}" height="18" class="dense"/>`; return; }
    if (ln.unit === "ohm"){ svg.innerHTML = ""; return; }
    if (ln.bus){ svg.innerHTML = ln.bus.filter(([a]) => a <= stop).map(([a, b]) => `<rect x="${(2 + a / stop * 116).toFixed(1)}" y="6" width="${Math.max(1, (Math.min(b, stop) - a) / stop * 116).toFixed(1)}" height="14" class="dense"/>`).join(""); return; }
    const vs = ln.pts.map(p => p[1]), lo = ln.unit ? Math.min(...vs) - 10 : Math.min(0, ...vs), hi = Math.max(...vs, lo + 1e-12);
    const pts = ln.pts.filter(p => p[0] <= stop).map(p => `${(2 + p[0] / stop * 116).toFixed(1)},${(23 - (p[1] - lo) / (hi - lo) * 19).toFixed(1)}`);
    const last = ln.pts.filter(p => p[0] <= stop).pop(); if (last) pts.push(`118,${(23 - (last[1] - lo) / (hi - lo) * 19).toFixed(1)}`);
    svg.innerHTML = `<polyline points="${pts.join(" ")}" class="wave"/>`;
  });
}

/* ---------------------------------------------------------------- checks before running */
/* every connected part pin as a drive can name it: REF.PIN (board/REF.PIN in a system) */
function allPins(){
  const s = new Set();
  for (const b of M.boards){
    const pre = M.kind === "system" ? b.name + "/" : "";
    for (const p of b.parts) for (const [pin, n] of Object.entries(p.pins || {})) if (n && !n.startsWith("unconnected")) s.add(`${pre}${p.ref}.${pin}`);
  }
  return s;
}
function checks(){
  const d = draft(); if (!d) return [];
  const pv = BS.pv[BS.sel] || {}, out = [], nets = new Set([...allNets(), ...allPins()]), settle = +(d.b.settle ?? 20e-6);
  if (pv.error) out.push(["bad", pv.error]);
  const unknown = n => out.push(["warn", `${n} is not a net or a part's pin (REF.PIN) of this project${M.kind === "system" ? " (in a system, nets are board/NET)" : ""}.`]);
  for (const r of rows(d)){
    if (r.net.trim() && !nets.has(r.net.trim())) unknown(r.net.trim());
    for (const f of NET_FIELDS) if (r.spec && typeof r.spec[f] === "string" && r.spec[f].trim() && !nets.has(r.spec[f].trim())) unknown(r.spec[f].trim());
  }
  if (rows(d).some(r => !r.net.trim())) out.push(["warn", "A drive has no net; it is left out until it has one."]);
  for (const m of marksOf(d)){
    if (m.t < settle) out.push(["warn", `Mark at ${siT(m.t)}s is before the settle time (${siT(settle)}s): the board may still be starting up.`]);
    if (d.b.stop != null && m.t > +d.b.stop) out.push(["bad", `Mark at ${siT(m.t)}s is after the stop time.`]);
  }
  (d.b.test || []).forEach(t => {
    const T = TESTS[t.type]; if (!T) return;
    if ("ports" in T.params && !String(t.ports || "").trim() && openPorts().length < 2) out.push(["warn", `${T.title} has no ports and the project has no two unlinked ports to use.`]);
    if ("nets" in T.params && !String(t.nets || "").trim()) out.push(["warn", `${T.title} names no nets.`]);
  });
  if (!(d.b.test || []).length) out.push(["note", "No tests on this bench yet: add one on the right."]);
  if (d.dirty) out.push(["note", d.old ? "Unsaved changes: Run saves them first." : "Not saved yet: Run saves it first."]);
  if (!out.some(o => o[0] !== "note")) out.unshift(["ok", "Drives build, nets exist, marks fall after settle."]);
  return out;
}
function drawChecks(){
  const el = $("bt-checks"); if (el) el.innerHTML = checksHtml();
  const e = $("bt-err"), pv = BS.pv[BS.sel] || {}; if (e) e.textContent = pv.error || "";
  const sn = $("bt-stopnote"), d = draft(); if (sn && d) sn.textContent = pv.stop && d.b.stop == null ? `auto: ${si(pv.stop, "s")}` : "";
}
const checksHtml = () => checks().map(([k, m]) => `<div class="chk ${k}"><span>${{ok: "✓", warn: "!", bad: "✗", note: "·"}[k]}</span>${esc(m)}</div>`).join("");

/* ---------------------------------------------------------------- tests on the bench (inspector) */
function runParams(name, t){
  const p = {bench: name};
  for (const [k, v] of Object.entries(t)) if (k !== "type" && k !== "name") p[k] = Array.isArray(v) ? v.map(x => typeof x === "number" ? ntxt(x) : String(x)).join(", ") : typeof v === "number" ? ntxt(v) : String(v);
  return p;
}
function lastRun(name, t){
  const want = runParams(name, t);
  return RUNS.find(r => r.test === t.type && (r.params || {}).bench === name && Object.entries(want).every(([k, v]) => String((r.params || {})[k] ?? "") === v));
}
function pill(r){
  if (!r) return '<span class="pill">not run</span>';
  const sm = r.summary || {};
  const [cls, txt] = r.status === "running" ? ["warn", "running"] : r.status === "failed" ? ["bad", "failed"] : r.status === "cancelled" ? ["", "cancelled"]
    : sm.pass === true ? ["ok", "pass"] : sm.pass === false ? ["bad", "fail"] : ["ok", "done"];
  const when = r.started ? new Date(r.started).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"}) : "";
  return `<span class="pill ${cls}" title="${esc(r.id)}">${txt}${when ? ` · ${esc(when)}` : ""}</span>`;
}
function testLine(t){
  const T = TESTS[t.type] || {params: {}};
  return Object.entries(t).filter(([k]) => k !== "type" && k !== "name").map(([k, v]) =>
    `${((T.params[k] || {}).label || k).split(" (")[0]}: ${k === "at" ? atList(t).map(x => siT(x) + "s").join(", ") : Array.isArray(v) ? v.join(", ") : v}`).join(" · ") || "default settings";
}
function benchInspector(){
  if (isTestSel()) return testInspector();
  if (!draft()) return sideHelp();
  const d = draft(), busy = RUNS.find(r => r.status === "running"), tests = d.b.test || [];
  const avail = Object.entries(TESTS).filter(([, t]) => "bench" in t.params || t.error), broken = avail.filter(([, t]) => t.error);
  const opts = own => avail.filter(([, t]) => !!t.user === own).map(([k, t]) => `<option value="${esc(k)}"${t.error ? " disabled" : ""}>${esc(t.title)}${t.error ? " (has an error)" : ""}</option>`).join("");
  return `<h2>${esc(d.name)}</h2><p class="sub">${esc(d.b.doc || "")}</p>
    <h3>Tests on this bench</h3>
    ${tests.length ? tests.map((t, i) => { const T = TESTS[t.type], r = lastRun(d.name, t);
      return `<div class="tbtest${BS.openTest === i ? " open" : ""}"><div class="row" style="margin:0"><b>${esc(t.name || T?.title || t.type)}</b>${pill(r)}</div>
        <div class="note">${esc(testLine(t))}</div>
        <div class="row"><button class="btn pri" data-bt-run="${i}"${busy || M.error || !T ? " disabled" : ""}>Run</button>
          <button class="btn" data-bt-edit="${i}">${BS.openTest === i ? "Done" : "Edit"}</button>
          ${T?.user ? `<button class="btn" data-bt-code="${esc(T.file)}">Code</button>` : ""}
          ${r ? `<button class="btn" data-bt-res="${esc(r.id)}">Results →</button>` : ""}
          <button class="btn" data-bt-trm="${i}" title="Remove this test from the bench" style="margin-left:auto">×</button></div>
        ${BS.openTest === i && T ? testForm(t, T, i) : ""}</div>`; }).join("") : '<p class="note">None yet. A test saved here runs on this bench\'s drives and settle time.</p>'}
    <div class="row"><select class="txt" id="bt-addtest"><option value="">+ Add a test…</option><optgroup label="Your tests">${opts(true) || "<option disabled>None yet</option>"}</optgroup><optgroup label="Quick tests">${opts(false)}</optgroup></select>
      <button class="btn" id="bt-write" title="Start a test that runs on this bench">Write a test…</button>
      <button class="btn pri" id="bt-runall"${!tests.length || busy || M.error ? " disabled" : ""}>Run all on this bench</button></div>
    ${broken.map(([, t]) => `<p class="note err">${esc(t.error)}</p>`).join("")}
    ${BS.queue.length ? `<p class="note">${plural(BS.queue.length, "test")} waiting to run.</p>` : ""}
    <h3>Checks before running</h3><div id="bt-checks">${checksHtml()}</div>`;
}
function testForm(t, T, i){
  return `<table class="form">${Object.entries(T.params).filter(([pk]) => pk !== "bench").map(([pk, p]) => {
    const cur = pk === "at" ? atList(t).map(x => siT(x)).join(", ") : t[pk] === undefined ? "" : Array.isArray(t[pk]) ? t[pk].join(", ") : String(t[pk]);
    const ph = testDefault(t.type, pk, p) ?? "";
    return `<tr><td class="sub" title="${esc(p.label)}">${esc(p.label.split(" (")[0])}</td><td>${p.choices ? `<select class="txt" data-bt-tp="${i}.${pk}"><option value=""${cur === "" ? " selected" : ""}>(default${p.default ? ": " + esc(choicesOf(p)[p.default] ?? p.default) : ""})</option>${Object.entries(choicesOf(p)).map(([v, l]) => `<option value="${esc(v)}"${cur === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`
      : `<input class="txt" data-bt-tp="${i}.${pk}" value="${esc(cur)}" placeholder="${esc(pk === "at" ? "times, e.g. 12u, 32u" : ph)}" size="18"${pk === "ports" || pk === "nets" ? ' list="netlist"' : ""}>`}</td></tr>`; }).join("")}
    <tr><td class="sub">Name</td><td><input class="txt" data-bt-tp="${i}.name" value="${esc(t.name || "")}" placeholder="${esc(T.title)}" size="18"></td></tr></table>`;
}
function mountBenchInspector(){
  if (isTestSel()) return mountTestInspector();
  const d = draft(); if (!d) return;
  document.querySelectorAll("[data-bt-code]").forEach(b => b.onclick = () => openTest(b.dataset.btCode));
  if ($("bt-write")) $("bt-write").onclick = () => newTestFor(d.old || "");
  document.querySelectorAll("[data-bt-edit]").forEach(b => b.onclick = () => { const i = +b.dataset.btEdit; BS.openTest = BS.openTest === i ? null : i; inspector(); });
  document.querySelectorAll("[data-bt-trm]").forEach(b => b.onclick = () => { d.b.test.splice(+b.dataset.btTrm, 1); if (!d.b.test.length) delete d.b.test; BS.openTest = null; touched(d); drawTimeline(); inspector(); preview(); });
  document.querySelectorAll("[data-bt-res]").forEach(b => b.onclick = () => { selRun = b.dataset.btRes; viewerRun = null; tab = "Results"; render(); });
  document.querySelectorAll("[data-bt-tp]").forEach(inp => inp.oninput = inp.onchange = () => {
    const [i, pk] = inp.dataset.btTp.split("."), t = d.b.test[+i], v = inp.value.trim();
    if (pk === "at"){
      const at = v.split(/[,\s]+/).filter(Boolean).map(parseSI);
      inp.classList.toggle("bad", at.some(isNaN)); if (at.some(isNaN)) return;
      if (at.length) t.at = at; else delete t.at;
    } else if (v === "") delete t[pk]; else t[pk] = v;
    touched(d); drawTimeline(); preview();
  });
  if ($("bt-addtest")) $("bt-addtest").onchange = () => {
    const k = $("bt-addtest").value; if (!k) return;
    const t = {type: k}, p = TESTS[k].params;
    if ("ports" in p){ const dp = testDefault(k, "ports", p.ports); if (dp) t.ports = dp; }
    if ("at" in p) t.at = [+(Math.max(+(d.b.settle ?? 20e-6), (BS.pv[BS.sel] || {}).stop * 0.5 || 0)).toPrecision(3)];
    (d.b.test = d.b.test || []).push(t); BS.openTest = d.b.test.length - 1;
    touched(d); drawTimeline(); inspector(); preview();
  };
  document.querySelectorAll("[data-bt-run]").forEach(b => b.onclick = () => runOnBench([+b.dataset.btRun]));
  if ($("bt-runall")) $("bt-runall").onclick = () => runOnBench((d.b.test || []).map((_, i) => i));
}
/* run tests of the open bench: saved first, so the run and quirket.toml agree; several run one after another */
async function runOnBench(idx){
  const d = draft(); if (!d) return;
  if (d.dirty && !(await saveBench())) return;
  const dd = draft(), name = dd.name;
  BS.queue = idx.map(i => ({test: dd.b.test[i].type, params: runParams(name, dd.b.test[i])}));
  nextInQueue();
}
async function nextInQueue(){
  const job = BS.queue.shift(); if (!job) return false;
  try { const m = await api("run", job); toast(`Started ${m.title}${BS.queue.length ? ` (${BS.queue.length} more after it)` : ""}`, true); await loadRuns(); render(); poll(m.id); return true; }
  catch (e) { BS.queue = []; toast(e.message); return false; }
}

/* ---------------------------------------------------------------- save, delete */
async function saveBench(){
  const d = draft(); if (!d) return false;
  let text = d.text;
  try {
    if (d.src !== "toml"){
      syncDrive(d);
      const p = await api("bench_preview", {spec: {name: d.name, bench: d.b}});
      if (p.error) throw new Error(p.error);
      text = p.text;
    }
    const def = d.def !== ((M.benches.default || "") === d.old && !!d.old) ? d.def : null;
    const r = await api("save_bench", {text, old: d.old, default: def});
    delete BS.drafts[BS.sel]; BS.sel = r.bench;
    toast(`Test bench ${r.bench} saved to quirket.toml`, true);
    await reload(); return true;
  } catch (e) { const el = $("bt-err"); if (el) el.textContent = e.message; toast(e.message); return false; }
}
async function deleteBench(){
  const d = draft(); if (!d) return;
  if (!BS.delArm){ BS.delArm = true; render(); return; }
  try {
    if (d.old){ await api("delete_bench", {name: d.old}); toast(`Removed test bench ${d.old}`, true); }
    delete BS.drafts[BS.sel]; BS.sel = null; BS.delArm = false; await reload();
  } catch (e) { toast(e.message); }
}

/* ---------------------------------------------------------------- wiring */
function mountTests(){
  document.querySelectorAll("[data-bt-pick]").forEach(e => e.onclick = () => {
    const k = e.dataset.btPick; BS.menu = TS.menu = TS.delArm = false;
    if (k.startsWith("test:")) return openTest(k.slice(5));
    if (k === "__run" || BS.drafts[k]){ BS.sel = k; BS.delArm = false; BS.openTest = null; render(); if (BS.drafts[k]) preview(); }
    else { openBench(k); render(); }
  });
  if ($("bt-new")) $("bt-new").onclick = () => { BS.menu = !BS.menu; TS.menu = false; render(); };
  mountTestsRail();
  document.querySelectorAll("[data-bt-outline]").forEach(e => e.onclick = () => newBench(e.dataset.btOutline));
  if ($("cancelrun")) $("cancelrun").onclick = cancelRun;
  // quick tests and run settings
  document.querySelectorAll("[data-tp]").forEach(i => i.oninput = i.onchange = () => testVals[i.dataset.tp] = i.value);
  document.querySelectorAll("#view [data-browse]").forEach(b => b.onclick = () => browse(b.dataset.browse, false));
  if ($("tomlopen2")) $("tomlopen2").onclick = () => tomlEditor();
  if (rfFocus){ rfFocus = false; const el = document.querySelector(".mark"); if (el) el.scrollIntoView({block: "center"}); }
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
  if (isTestSel()) return mountTestEditor();
  const d = draft(); if (!d) return;
  // header
  $("bt-name").oninput = () => { d.name = $("bt-name").value.trim(); touched(d); preview(); };
  $("bt-doc").oninput = () => { const v = $("bt-doc").value; if (v) d.b.doc = v; else delete d.b.doc; touched(d); preview(); };
  $("bt-def").onchange = () => { d.def = $("bt-def").checked; d.dirty = true; $("bt-save").disabled = false; };
  $("bt-dup").onclick = () => newBench("copy");
  $("bt-del").onclick = deleteBench;
  $("bt-save").onclick = saveBench;
  document.querySelectorAll("[data-bt-top]").forEach(inp => inp.oninput = () => {
    const k = inp.dataset.btTop, v = inp.value.trim(), n = parseSI(v);
    if (!v && k === "stop"){ delete d.b.stop; inp.classList.remove("bad"); }
    else { inp.classList.toggle("bad", isNaN(n) || n <= 0); if (isNaN(n) || n <= 0) return; d.b[k] = n; }
    touched(d); drawTimeline(); preview();
  });
  document.querySelectorAll("[data-bt-mode]").forEach(b => b.onclick = async () => {
    const m = b.dataset.btMode; if (m === BS.mode) return;
    if (m === "form" && (BS.pv[BS.sel] || {}).error && d.src === "toml"){ toast("Fix the TOML first: " + BS.pv[BS.sel].error); return; }
    BS.mode = m; render();
  });
  // form
  if (BS.mode === "form"){
    const rs = rows(d);
    document.querySelectorAll("[data-bt-net]").forEach(inp => inp.oninput = () => { rs[+inp.dataset.btNet].net = inp.value; touched(d); preview(); });
    document.querySelectorAll("[data-bt-kind]").forEach(sel => sel.onchange = () => {
      const r = rs[+sel.dataset.btKind]; r.kind = sel.value; r.spec = KINDS[r.kind].make(); touched(d); render(); preview(); });
    document.querySelectorAll("[data-bt-f]").forEach(inp => inp.oninput = () => {
      const [i, f] = inp.dataset.btF.split("."), ok = setField(rs[+i], f, inp.value);
      inp.classList.toggle("bad", !ok); if (ok){ touched(d); preview(); }
    });
    document.querySelectorAll("[data-bt-rm]").forEach(b => b.onclick = () => { rs.splice(+b.dataset.btRm, 1); touched(d); render(); preview(); });
    $("bt-add").onclick = () => { rs.push({net: "", kind: "dc", spec: KINDS.dc.make()}); touched(d); render();
      const ins = document.querySelectorAll("[data-bt-net]"); ins[ins.length - 1]?.focus(); };
  } else {
    (async () => {
      let text = d.text;
      if (text === null){
        if (!d.dirty && d.old){ try { text = (await api("bench_text", {name: d.old})).text; } catch (e) { text = ""; } }
        if (!text){ syncDrive(d); try { text = (await api("bench_preview", {spec: {name: d.name, bench: d.b}})).text; } catch (e) { text = ""; } }
        d.text = text;
      }
      editor("bt-ed", text, false, t => { d.text = t; d.rows = null; touched(d, "toml"); preview(true); });
    })();
  }
  requestAnimationFrame(() => { drawTimeline(); drawSparks(); drawChecks(); });
}
window.addEventListener("resize", () => { if (tab === "Tests") isTestSel() ? testStimulus() : drawTimeline(); });

/* "Frequency-domain test at A" in a transient run's viewer: mark that time on the run's bench */
window.addEventListener("message", e => {
  if (e.origin !== location.origin || !e.data || e.data.type !== "quirket-rf-test-at") return;
  const r = RUNS.find(x => x.id === e.data.run), bench = r?.summary?.bench;
  if (!bench || !benchList()[bench]) return;  // lab.js's handler has said why
  if (!BS.drafts[bench]) openBench(bench);
  BS.sel = bench; BS.mode = "form";
  addMark(+Number(e.data.t).toPrecision(6));
  render();
});

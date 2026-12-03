/* Quirket app (M7): writing a test on the Test benches page.
   The code of one tests/NAME.py, under the stimulus of the bench it runs on and beside its settings,
   its last results and what there is to use. The form follows the code as it is typed: the server
   reads the text (/api/app/test_check) and runs nothing. Uses lab.js's and bench.js's globals. */
"use strict";

const TS = {root: null, files: {}, menu: false, starts: null, ed: null, pv: {}, stay: null, delArm: false, forBench: null};
const isTestSel = () => typeof BS.sel === "string" && BS.sel.startsWith("test:");
const testFile = () => isTestSel() ? TS.files[BS.sel.slice(5)] : null;
/* the project's test files, as {file: [[key, test]]} */
function testFiles(){
  const out = {};
  for (const [k, t] of Object.entries(TESTS || {})) if (t.user) (out[t.file] = out[t.file] || []).push([k, t]);
  return out;
}
function forThisProject(){  // another project was opened: its tests are not these
  if (TS.root === M.root) return;
  Object.assign(TS, {root: M.root, files: {}, menu: false, pv: {}, stay: null, delArm: false, forBench: null});
  if (isTestSel() || (BS.sel || "").startsWith("quick:")) BS.sel = null;
}

/* ---------------------------------------------------------------- the rail */
function testsRail(pick){
  const saved = testFiles(), news = Object.values(TS.files).filter(f => f.base === null && !saved[f.file]);
  const quick = Object.entries(TESTS).filter(([, t]) => !t.user);
  return `<div class="tbsep"></div><div class="tbhead">Your tests</div>
    ${Object.entries(saved).map(([f, ts]) => pick("test:" + f, esc(f.slice(6, -3)), ts.some(([, t]) => t.error) ? ' <span class="tag bad">error</span>' : ts.length > 1 ? ` <span class="tag">${ts.length}</span>` : "", TS.files[f]?.dirty)).join("")}
    ${news.map(f => pick("test:" + f.file, esc(f.file.slice(6, -3)), ' <span class="tag">new</span>', true)).join("")}
    ${!Object.keys(saved).length && !news.length ? '<p class="note" style="padding:0 12px">No tests yet.</p>' : ""}
    <div class="tbnew"><button class="btn pri" id="ts-new">+ New test</button>
      ${TS.menu && TS.starts ? `<div class="tbmenu">${TS.starts.skeletons.map(s => `<div data-ts-start="${s.key}"><b>${esc(s.title)}</b><span class="note">${esc(s.doc)}</span></div>`).join("")}</div>` : ""}</div>
    <div class="tbsep"></div>
    <div class="tbnew"><select class="txt" id="bt-quick" title="Ready-made runs, for a quick look" style="width:100%"><option value="">Quick test…</option>${quick.map(([k, t]) => `<option value="${esc(k)}"${BS.sel === "quick:" + k ? " selected" : ""}>${esc(t.title)}</option>`).join("")}</select></div>`;
}
function startPage(){
  return `<div class="tbmain"><h2>Test this project</h2>
    <ol class="steps3"><li><b>Make a bench.</b> What drives the board: levels, clocks, data, and how long it settles. <span class="note">+ New bench</span></li>
      <li><b>Write a test.</b> A short Python function that reads the board and says what it found. Start from a skeleton. <span class="note">+ New test</span></li>
      <li><b>Run it.</b> Results show beside the code. Save the test on a bench to run it again with the rest.</li></ol></div>`;
}

/* ---------------------------------------------------------------- opening and starting a test */
async function loadStarts(){
  if (!TS.starts) try { TS.starts = await api("test_starts"); } catch (e) { toast(e.message); }
  return TS.starts;
}
async function openTest(file){
  BS.sel = "test:" + file; BS.menu = TS.menu = TS.delArm = false;
  await loadStarts();
  if (!TS.files[file]){
    try { const r = await api("test_source?file=" + encodeURIComponent(file)); TS.files[file] = {file, text: r.code, base: r.code, dirty: false, defs: null, fn: null}; }
    catch (e) { toast(e.message); BS.sel = null; }
  }
  render();
  checkTest();
}
function newTest(key){
  const s = TS.starts.skeletons.find(x => x.key === key), used = {...testFiles(), ...TS.files};
  const base = key === "blank" ? "my_test" : key + "_test";
  let n = base, k = 2;
  while (used[`tests/${n}.py`]) n = `${base}_${k++}`;
  const file = `tests/${n}.py`;
  TS.files[file] = {file, text: s.code.replace("NAME", n), base: null, dirty: true, defs: null, fn: null};
  if (TS.forBench !== null){ testVals[`${file}:${n}.bench`] = TS.forBench; TS.forBench = null; }
  openTest(file);
}
/* what the text defines, read by the server; the form and the problems follow it */
let tcTimer = null, tcSeq = 0;
function checkTest(){
  clearTimeout(tcTimer);
  tcTimer = setTimeout(async () => {
    const f = testFile(); if (!f) return;
    const seq = ++tcSeq; let r;
    try { r = await api("test_check", {file: f.file, code: f.text}); } catch (e) { r = {tests: {[f.file]: {title: f.file, params: {}, error: e.message}}}; }
    if (seq !== tcSeq) return;
    const before = JSON.stringify(f.defs); f.defs = r.tests;
    if (testFile() !== f || tab !== "Tests") return;
    drawProblem(f);
    if (before !== JSON.stringify(f.defs) && !document.activeElement?.closest("#insp")) inspector();
    testStimulus();
  }, 250);
}
function runnable(f){ return Object.entries(f.defs || {}).filter(([k, t]) => k.includes(":") && !t.error); }
function current(f){
  const ok = runnable(f);
  return ok.find(([k]) => k === f.fn) || ok[0] || null;
}
function problem(f){
  const bad = Object.values(f.defs || {}).find(t => t.error);
  if (bad) return [bad.error, bad.line];
  if (f.defs && !runnable(f).length) return ["No test here yet: write a function whose first argument is t.", null];
  return null;
}
function drawProblem(f){
  const el = $("ts-err"); if (!el) return;
  const p = problem(f);
  el.innerHTML = p ? `${esc(p[0])}${p[1] ? ` <button class="btn" id="ts-goerr">Go to line ${p[1]}</button>` : ""}` : "";
  if ($("ts-goerr")) $("ts-goerr").onclick = () => goLine(p[1]);
}
function goLine(n){ if (TS.ed && n) window.QuirketCM.gotoLine(TS.ed, n); }

/* files changed on disk by Undo or Redo: read again when next shown (unsaved text is kept) */
function forgetCleanTests(){ for (const f of Object.values(TS.files)) if (!f.dirty) delete TS.files[f.file]; }

/* ---------------------------------------------------------------- the page */
function testMain(){
  const f = testFile(); if (!f) return '<div class="tbmain"><p class="note">Loading…</p></div>';
  return `<div class="tbmain tsmain">
    <div class="tbtop"><span class="mono">tests/</span><input class="txt tbname" id="ts-name" value="${esc(f.file.slice(6, -3))}"${f.base === null ? "" : " readonly"} title="File name: letters, digits and _" spellcheck="false"><span class="mono">.py</span>
      <span class="grow"></span><button class="btn" id="ts-reload"${f.base === null ? " hidden" : ""} title="Drop the changes here and read the file again">Reload</button><button class="btn bad" id="ts-del">${TS.delArm ? "Confirm delete" : "Delete"}</button>
      <button class="btn" id="ts-save"${f.dirty ? "" : " disabled"}>Save</button><button class="btn pri" id="ts-run">Run</button></div>
    <h3 id="ts-blabel">Stimulus</h3><div id="bt-tl" class="tbtl"></div>
    <h3>Code</h3><div class="editor tsed" id="ts-ed"></div><p class="note err" id="ts-err"></p></div>`;
}
/* the bench the test runs on, drawn as on its own page; nothing to drag here */
function testStimulus(){
  const f = testFile(), el = $("bt-tl"); if (!f || !el) return;
  const cur = current(f), want = cur ? testVals[cur[0] + ".bench"] ?? "" : "", name = want || M.benches?.default || "";
  const b = benchList()[name], lab = $("ts-blabel");
  lab.innerHTML = b ? `Stimulus: bench ${esc(name)} <button class="btn" id="ts-gobench">Edit bench</button>${BS.drafts[name]?.dirty ? ' <span class="note">(unsaved changes there are not used)</span>' : ""}` : "Stimulus";
  if (!b){ el.innerHTML = `<p class="note" style="padding:4px 10px">No bench: the board runs as built (supplies only). ${Object.keys(benchList()).length ? "Pick one on the right." : "Make one with + New bench."}</p>`; return; }
  $("ts-gobench").onclick = () => { openBench(name); render(); };
  const raw0 = {...b.raw}; delete raw0.test;
  const pvKey = JSON.stringify([name, raw0]);
  if (TS.pv[pvKey]){ drawTimeline({b: raw0}, TS.pv[pvKey], true); return; }
  api("bench_preview", {spec: {name, bench: raw0}}).then(p => {
    TS.pv[pvKey] = p;
    if (testFile() === f && tab === "Tests") drawTimeline({b: raw0}, p, true);
  }).catch(e => { el.innerHTML = `<p class="note err">${esc(e.message)}</p>`; });
}
function mountTestEditor(){
  const f = testFile(); if (!f){ openTest(BS.sel.slice(5)); return; }
  TS.ed = editor("ts-ed", f.text, false, t => {
    f.text = t; f.dirty = true;
    $("ts-save").disabled = false;
    const r = document.querySelector(`[data-bt-pick="${CSS.escape(BS.sel)}"] .dirty`); if (r) r.hidden = false;
    checkTest();
  });
  $("ts-name").onchange = () => {
    const n = $("ts-name").value.trim(), file = `tests/${n}.py`;
    if (f.base !== null || file === f.file) return;
    if (!/^[A-Za-z]\w*$/.test(n)){ toast("A test's file name is letters, digits and _"); $("ts-name").value = f.file.slice(6, -3); return; }
    if (TS.files[file] || testFiles()[file]){ toast(`${file} already exists`); $("ts-name").value = f.file.slice(6, -3); return; }
    const from = f.file + ":";
    for (const k of Object.keys(testVals)) if (k.startsWith(from)){ testVals[file + ":" + k.slice(from.length)] = testVals[k]; delete testVals[k]; }
    delete TS.files[f.file]; f.file = file; f.defs = null; f.fn = null; TS.files[file] = f; BS.sel = "test:" + file;
    render(); checkTest();
  };
  $("ts-save").onclick = () => saveTest(f);
  $("ts-run").onclick = () => runTest(f);
  $("ts-reload").onclick = () => { delete TS.files[f.file]; openTest(f.file); };
  $("ts-del").onclick = async () => {
    if (!TS.delArm){ TS.delArm = true; $("ts-del").textContent = "Confirm delete"; return; }
    try { if (f.base !== null){ await trusted(() => api("delete_test", {file: f.file})); toast(`Removed ${f.file}`, true); } }
    catch (e) { toast(e.message); return; }
    delete TS.files[f.file]; BS.sel = null; TS.delArm = false; await reload();
  };
  drawProblem(f);
  requestAnimationFrame(testStimulus);
}
/* do something that needs the folder to be trusted, asking first when it is not */
async function trusted(fn){
  try { return await fn(); }
  catch (e) { if (e.trust && await askTrust(e.trust)) return fn(); throw e; }
}
async function saveTest(f){
  try {
    const text = f.text;
    await trusted(() => api("save_test", {file: f.file, code: text, base: f.base}));
    f.base = text; f.dirty = f.text !== text;
    TESTS = await api("tests");
    if (testFile() === f && tab === "Tests"){  // the editor stays as it is: cursor, scroll, its own undo
      $("ts-save").disabled = !f.dirty; $("ts-name").readOnly = true; $("ts-reload").hidden = false;
      const r = document.querySelector(`[data-bt-pick="${CSS.escape(BS.sel)}"]`);
      if (r){ r.querySelector(".dirty").hidden = !f.dirty; r.querySelector(".tag")?.remove(); }
    }
    toast(`Saved ${f.file}`, true); return true;
  } catch (e) { toast(e.message); return false; }
}
async function runTest(f){
  if (f.dirty && !(await saveTest(f))) return;
  f.defs = (await api("test_check", {file: f.file, code: f.text})).tests;
  const cur = current(f); drawProblem(f);
  if (!cur){ toast(problem(f)?.[0] || "Nothing to run"); return; }
  const [key, t] = cur, params = {};
  for (const pk of Object.keys(t.params)){ const v = testVals[`${key}.${pk}`]; if (v !== undefined && v !== "") params[pk] = v; }
  try {
    const m = await trusted(() => api("run", {test: key, params}));
    TS.stay = m.id; await loadRuns(); inspector(); poll(m.id);
  } catch (e) { toast(e.message); }
}
/* a run started here has ended: its results show here (poll, lab.js). Returns whether they did. */
function testFinished(m){
  if (TS.stay !== m.id) return false;
  TS.stay = null;
  if (tab !== "Tests" || !isTestSel()) return false;
  inspector(); return true;
}

/* ---------------------------------------------------------------- inspector: settings, results, tools */
function testInspector(){
  const f = testFile(); if (!f) return "";
  const cur = current(f), busy = RUNS.find(r => r.status === "running"), ok = runnable(f);
  if (!cur) return `<h2>${esc(f.file)}</h2><p class="note">${f.defs ? esc(problem(f)?.[0] || "") : "Reading…"}</p>${toolsHtml()}`;
  const [key, t] = cur, r = RUNS.find(x => x.test === key);
  return `<h2>${esc(t.title)}</h2><p class="sub">${esc(t.doc)}</p>
    ${ok.length > 1 ? `<div class="row"><span class="note">Test</span><select class="txt" id="ts-fn">${ok.map(([k, x]) => `<option value="${esc(k)}"${k === key ? " selected" : ""}>${esc(x.title)}</option>`).join("")}</select></div>` : ""}
    <h3>Settings</h3><table class="form">${Object.entries(t.params).map(([pk, p]) => {
      const v = testVals[`${key}.${pk}`] ?? "";
      const all = p.choices ? choicesOf(p) : null;
      return `<tr><td class="sub">${esc(p.label.split(" (")[0])}</td><td>${all ? `<select class="txt" data-ts-v="${esc(pk)}">${"" in all ? "" : `<option value="">${p.default ? `${esc(all[p.default] ?? p.default)} (default)` : "choose…"}</option>`}${Object.entries(all).map(([k, l]) => `<option value="${esc(k)}"${v === k ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`
        : `<input class="txt" data-ts-v="${esc(pk)}" value="${esc(v)}" placeholder="${esc(p.default || (p.required ? p.kind === "str" ? "needed: text or a net" : "needed: a number" : ""))}" size="20"${p.kind === "str" ? ' list="netlist"' : ""} spellcheck="false">`}</td></tr>`; }).join("")}</table>
    <div class="row"><button class="btn" id="ts-tobench"${Object.keys(benchList()).length ? "" : " disabled"} title="Keep this test and these settings on the bench, to run with its others">Add to bench</button></div>
    ${busy ? runCard(busy) : ""}
    <h3>Last result ${r ? pill(r) : ""}</h3>${r ? (r.status === "failed" ? `<p class="err">${esc(r.error)}</p>${r.line ? `<button class="btn" id="ts-goline">Go to line ${r.line}</button>` : ""}` : r.status === "running" ? "" : runSummary(r)) : '<p class="note">Not run yet.</p>'}
    ${toolsHtml()}`;
}
function toolsHtml(){
  if (!TS.starts) return "";
  return `<h3>Insert at the cursor</h3><div class="row"><input class="txt" id="ts-net" list="netlist" placeholder="a net of this project" size="22" spellcheck="false"><button class="btn" id="ts-netgo">Insert net</button></div>
    ${TS.starts.tools.map(g => `<details class="tools"><summary>${esc(g.title)}</summary>${g.items.map(i => `<div class="tool" data-ts-ins="${esc(i.code)}"><code>${esc(i.code)}</code><span class="note">${esc(i.doc)}</span></div>`).join("")}</details>`).join("")}`;
}
function insertCode(text){
  if (!TS.ed) return;
  TS.ed.dispatch(TS.ed.state.replaceSelection(text)); TS.ed.focus();
}
function mountTestInspector(){
  const f = testFile(); if (!f) return;
  document.querySelectorAll("[data-ts-ins]").forEach(e => e.onclick = () => insertCode(e.dataset.tsIns));
  if ($("ts-netgo")) $("ts-netgo").onclick = () => { const n = $("ts-net").value.trim(); if (n) insertCode(JSON.stringify(n)); };
  if ($("cancelrun")) $("cancelrun").onclick = cancelRun;
  const cur = current(f); if (!cur) return;
  const [key] = cur, r = RUNS.find(x => x.test === key);
  if ($("ts-fn")) $("ts-fn").onchange = () => { f.fn = $("ts-fn").value; inspector(); testStimulus(); };
  document.querySelectorAll("[data-ts-v]").forEach(i => i.oninput = i.onchange = () => {
    testVals[`${key}.${i.dataset.tsV}`] = i.value.trim();
    if (i.dataset.tsV === "bench") testStimulus();
  });
  $("ts-tobench").onclick = async () => {
    if (f.dirty && !(await saveTest(f))) return;
    const name = testVals[key + ".bench"] || M.benches.default || Object.keys(benchList())[0];
    openBench(name);
    const t = {type: key};
    for (const pk of Object.keys(cur[1].params)){ const v = testVals[`${key}.${pk}`]; if (pk !== "bench" && v !== undefined && v !== "") t[pk] = v; }
    const d = draft(); (d.b.test = d.b.test || []).push(t);
    touched(d); render(); toast(`Added to ${name}: press Save to keep it`, true);
  };
  if ($("ts-goline")) $("ts-goline").onclick = () => goLine(r.line);
  if ($("openview")) $("openview").onclick = () => { selRun = r.id; viewerRun = null; tab = "Results"; render(); openViewer(r); };
  document.querySelectorAll("#insp [data-state]").forEach(b => b.onclick = () => { const [id, i] = b.dataset.state.split(":"); stateSel[id] = +i; inspector(); });
  mountCharts();
}

/* ---------------------------------------------------------------- wiring of the rail */
function mountTestsRail(){
  if ($("ts-new")) $("ts-new").onclick = async () => { await loadStarts(); TS.menu = !TS.menu; BS.menu = false; TS.forBench = null; render(); };
  document.querySelectorAll("[data-ts-start]").forEach(e => e.onclick = () => newTest(e.dataset.tsStart));
  if ($("bt-quick")) $("bt-quick").onchange = () => { const k = $("bt-quick").value; if (k){ BS.sel = "quick:" + k; render(); } };
}
async function newTestFor(bench){ await loadStarts(); TS.forBench = bench; TS.menu = true; BS.menu = false; render(); document.querySelector("[data-ts-start]")?.scrollIntoView({block: "nearest"}); }

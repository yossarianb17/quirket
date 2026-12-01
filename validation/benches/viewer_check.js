// Browser half of validation/m4_checks.py: drives the viewer page in headless Chromium.
// For each net: add it as the only waveform row, then read the board canvas pixel inside every
// pad of the board and count pads drawn in the row's colour. Also times full redraws.
// Usage: node viewer_check.js URL NETS_JSON OUT_JSON [SCREENSHOT_PNG]
const { chromium } = require("playwright");
const fs = require("fs");

(async () => {
  const [url, netsFile, outFile, shot] = process.argv.slice(2);
  const nets = JSON.parse(fs.readFileSync(netsFile, "utf8"));
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1500, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto(url);
  await page.waitForFunction(() => window.__quirket && window.__quirket.S.board && window.__quirket.S.view);
  const results = [];
  for (const net of nets) {
    const r = await page.evaluate(async (net) => {
      const Q = window.__quirket, S = Q.S;
      S.rows.length = 0; S.colorIdx = 0; S.vcolor = false; S.showRefs = false;
      await Q.addRow(net);
      Q.drawBoard();
      const row = S.rows[0];
      const hex = row.color, want = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
      const cv = document.getElementById("boardcanvas"), ctx = cv.getContext("2d");
      const dpr = window.devicePixelRatio || 1, w = cv.clientWidth, h = cv.clientHeight;
      const simOf = (bn) => S.board.board_to_sim[bn];
      let litOwn = 0, own = 0, litOther = 0, other = 0;
      const missed = [], wrong = [];
      for (const f of S.board.footprints) {
        for (const p of f.pads) {
          // a point inside the copper: along the pad's long axis, clear of a drill or via hole
          const a = (p.a * Math.PI) / 180, along = p.w >= p.h;
          // midway across the copper ring of a drilled pad, else 30 % of the long side
          const off = p.drill > 0 ? (Math.min(p.w, p.h) / 2 + p.drill / 2) / 2 : 0.3 * Math.max(p.w, p.h);
          const dx = along ? Math.cos(a) * off : Math.sin(a) * off;
          const dy = along ? -Math.sin(a) * off : Math.cos(a) * off;
          const [sx, sy] = Q.toScreen(p.x + dx, p.y + dy, w, h);
          if (sx < 0 || sy < 0 || sx >= w || sy >= h) continue;
          const d = ctx.getImageData(Math.round(sx * dpr), Math.round(sy * dpr), 1, 1).data;
          const lit = Math.abs(d[0] - want[0]) <= 3 && Math.abs(d[1] - want[1]) <= 3 && Math.abs(d[2] - want[2]) <= 3;
          if (simOf(p.net) === net) { own++; if (lit) litOwn++; else missed.push(`${f.ref}.${p.n}`); }
          else { other++; if (lit) { litOther++; wrong.push(`${f.ref}.${p.n}`); } }
        }
      }
      return { net, own, litOwn, other, litOther, missed: missed.slice(0, 5), wrong: wrong.slice(0, 5) };
    }, net);
    results.push(r);
  }
  // timing: the 16 channel pair nets in the waveform view, redraw both panes
  const timing = await page.evaluate(async () => {
    const Q = window.__quirket, S = Q.S;
    S.rows.length = 0; S.colorIdx = 0;
    const pairs = S.info.nets.map((n) => n.name).filter((n) => /^(TX|RX)\d+_(A|P)$/.test(n)).slice(0, 16);
    for (const n of pairs) await Q.addRow(n);
    const t = { waves: [], board: [] };
    for (let i = 0; i < 15; i++) {
      let a = performance.now(); Q.drawWaves(); t.waves.push(performance.now() - a);
      a = performance.now(); Q.drawBoard(); t.board.push(performance.now() - a);
    }
    const med = (xs) => xs.sort((x, y) => x - y)[Math.floor(xs.length / 2)];
    return { rows: S.rows.length, waves_ms: med(t.waves), board_ms: med(t.board) };
  });
  if (shot) await page.screenshot({ path: shot });
  fs.writeFileSync(outFile, JSON.stringify({ results, timing, errors }, null, 1));
  await browser.close();
})();

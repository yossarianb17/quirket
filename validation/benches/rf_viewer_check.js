// Browser half of check B5 in validation/m6b_checks.py: open a self-contained viewer page in
// headless Chromium and read back, through the page's own request handler, the RF snapshot at
// each time and the dBm trace of each RF net; also take a screenshot.
// Usage: node rf_viewer_check.js PAGE_HTML QUERY_JSON OUT_JSON [SCREENSHOT_PNG]
const { chromium } = require("playwright");
const fs = require("fs");

(async () => {
  const [page_, queryFile, outFile, shot] = process.argv.slice(2);
  const q = JSON.parse(fs.readFileSync(queryFile, "utf8"));
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1600, height: 900 }, deviceScaleFactor: 1 });
  const errors = [];
  page.on("pageerror", (e) => errors.push(String(e)));
  page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
  await page.goto("file://" + page_);
  await page.waitForFunction(() => window.__quirket && window.__quirket.S.info);
  const out = await page.evaluate(async (q) => {
    const snaps = [];
    for (const t of q.times) snaps.push(await staticApi(`/api/snap?t=${t}`));
    const waves = {};
    for (const n of q.nets) waves[n] = await staticApi(`/api/wave?net=${encodeURIComponent(n)}&t0=${q.t0}&t1=${q.t1}&px=8000`);
    const pane = !document.getElementById("rfsnap").hidden;
    return { snaps, waves, pane, rows: window.__quirket.S.rows.map((r) => r.net) };
  }, q);
  await page.waitForTimeout(500);
  if (shot) await page.screenshot({ path: shot });
  out.errors = errors;
  fs.writeFileSync(outFile, JSON.stringify(out));
  await browser.close();
})();

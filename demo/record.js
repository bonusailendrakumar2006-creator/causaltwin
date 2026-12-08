// Drives the running app through the demo path and records it, one segment per narration line.
//   node demo/record.js        -> demo/out/frames/*.jpg + demo/out/marks.json + demo/out/facts.json
// Needs a freshly started server (uvicorn server.app:app --port 8765) and demo/out/durations.json
// from narrate.py. Frames come from the DevTools screencast, each with its own timestamp.
const { chromium } = require("playwright");
const fs = require("fs"), path = require("path");
const W = 1600, H = 900, URL = "http://localhost:8765/", GAP = 0.45;
const OUT = path.join(__dirname, "out"), FR = path.join(OUT, "frames");
const DUR = JSON.parse(fs.readFileSync(path.join(OUT, "durations.json"), "utf8"));

(async () => {
  const browser = await chromium.launch({ channel: "msedge", headless: true });
  const page = await browser.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 1.2 });
  const t0 = Date.now(); const now = () => (Date.now() - t0) / 1000;
  const marks = [], frames = [], facts = {};
  fs.rmSync(FR, { recursive: true, force: true }); fs.mkdirSync(FR, { recursive: true });
  const cdp = await page.context().newCDPSession(page);
  let n = 0;
  cdp.on("Page.screencastFrame", (f) => {
    const file = `f${String(n++).padStart(6, "0")}.jpg`;
    fs.writeFileSync(path.join(FR, file), Buffer.from(f.data, "base64"));
    frames.push({ file, t: now() });
    cdp.send("Page.screencastFrameAck", { sessionId: f.sessionId }).catch(() => {});
  });

  const idle = async () => { await page.waitForTimeout(150); await page.waitForFunction(() => !document.querySelector("#busy").classList.contains("on"), null, { timeout: 180000 }); await page.waitForTimeout(250); };
  const text = (sel) => page.locator(sel).first().innerText().catch(() => "");
  const box = async (sel) => { const l = page.locator(sel).first(); return (await l.count()) ? l.boundingBox() : null; };
  const pointAt = async (sel, dx = 0.5, dy = 0.5, steps = 25) => {
    const b = await box(sel); if (!b) return;
    await page.mouse.move(b.x + b.width * dx, Math.min(b.y + b.height * dy, H - 30), { steps });
  };
  // one segment = actions, then drift the pointer over `tour` until the narration line is over
  async function seg(id, actions, tour = []) {
    const start = now(); marks.push({ id, t: start }); console.error(`[${start.toFixed(1)}] ${id}`);
    await actions();
    const end = start + DUR[id] + GAP; let i = 0;
    while (now() < end - 0.3) {
      if (tour.length) { const [sel, dx, dy] = tour[i++ % tour.length]; await pointAt(sel, dx, dy, 40); }
      await page.waitForTimeout(Math.max(0, Math.min(1600, (end - now()) * 1000 - 200)));
    }
    if (now() > end + 0.5) console.error(`   ${id} overran narration by ${(now() - end).toFixed(1)} s`);
  }

  await page.goto(URL);
  await page.waitForFunction(() => document.querySelectorAll("#graph path, #graph line").length > 5, null, { timeout: 60000 }); await idle();
  await page.waitForTimeout(21000); await idle();          // bootstrap stability lands (dashed/solid edges)
  await page.mouse.move(W / 2, H / 2);
  await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: 1920, maxHeight: 1080, everyNthFrame: 1 });
  await page.waitForTimeout(500);

  await seg("graph", async () => { facts.graph = await text("#graphmeta"); },
    [["#graph", 0.3, 0.3], ["#graph", 0.7, 0.4], ["#graph", 0.5, 0.75], ["#graphmeta", 0.3, 0.5]]);
  await seg("verdicts", async () => { facts.verdicts = await text("#verdicts"); },
    [["#verdicts tr.trap", 0.1, 0.5], ["#verdicts tr.trap >> nth=0", 0.85, 0.5], ["#verdicts tr.trap >> nth=1", 0.85, 0.5], ["#verdicts tr.trap >> nth=2", 0.85, 0.5]]);
  await seg("risk", async () => { facts.risk0 = await text(".risk"); },
    [["#riskval", 0.5, 0.5], ["#riskband", 0.5, 0.5], ["#riskplant", 0.5, 0.5]]);
  await seg("inject", async () => {
    await pointAt("#faultmode"); await page.selectOption("#faultmode", "coolant_pump_wear"); await page.waitForTimeout(700);
    await pointAt("#inject"); await page.click("#inject"); await idle(); await page.waitForTimeout(900);
    await pointAt('[data-adv="360"]'); await page.click('[data-adv="360"]'); await idle();
  }, [["#journal", 0.4, 0.2]]);
  await seg("drift", async () => { facts.journal1 = await text("#journal"); facts.risk1 = await text(".risk"); },
    [["#journal", 0.5, 0.25], ["#graph", 0.5, 0.5], ["#riskval", 0.5, 0.5]]);
  await seg("search", async () => {
    await pointAt("#recbtn"); await page.click("#recbtn"); await idle(); facts.plans1 = await text("#plans");
  }, [["#plans .answer", 0.2, 0.2], ["#plans .answer", 0.6, 0.5], ["#plans .answer", 0.4, 0.85]]);
  await seg("warning", async () => {}, [["#plans .warn", 0.3, 0.4], ["#plans .plan", 0.75, 0.55], ["#plans .warn", 0.6, 0.5]]);
  await seg("apply", async () => {
    const ap = page.locator('#plans button:has-text("Apply to line")').first();
    await pointAt('#plans button:has-text("Apply to line")'); await ap.click(); await idle(); await page.waitForTimeout(800);
    const idb = page.locator('#plans button:has-text("Identify FC-203")').first();
    await idb.scrollIntoViewIfNeeded(); await pointAt('#plans button:has-text("Identify FC-203")'); await page.waitForTimeout(500);
    await idb.click(); await idle();
  }, [["#journal", 0.5, 0.2]]);
  await seg("identified", async () => { facts.journal2 = await text("#journal"); facts.plans2 = await text("#plans"); },
    [["#journal", 0.55, 0.15], ["#plans .answer", 0.4, 0.4], ["#plans .plan", 0.75, 0.5]]);
  await seg("whatif", async () => {
    const row = page.locator(".lever", { hasText: "JC-201" }).first();
    await row.scrollIntoViewIfNeeded(); const b = await row.boundingBox();
    if (b) await page.mouse.move(b.x + b.width * 0.55, b.y + b.height / 2, { steps: 25 });
    await row.locator("input").evaluate((i) => { i.value = +i.value - 6; i.dispatchEvent(new Event("input")); });
    await page.waitForTimeout(700); await pointAt("#simbtn"); await page.click("#simbtn"); await idle();
    await page.locator("#wiout").scrollIntoViewIfNeeded(); facts.whatif = await text("#wiout");
  }, [["#wiout table", 0.3, 0.3], ["#wiout table", 0.75, 0.6], ["#wiout table", 0.3, 0.85]]);
  await seg("experiment", async () => {
    await pointAt('.views button[data-view="model"]'); await page.click('.views button[data-view="model"]'); await page.waitForTimeout(400);
    await page.evaluate(() => { document.querySelector("#model").prepend(document.querySelector(".exp")); window.scrollTo(0, 0); });
    await page.selectOption("#explever", "coolant_flow"); await pointAt("#expbtn"); await page.waitForTimeout(400);
    await page.click("#expbtn"); await idle(); facts.experiment = await text("#expout");
  }, [["#expout .expsum", 0.4, 0.5], ["#expout table", 0.3, 0.3], ["#expout table", 0.65, 0.7], ["#expout table", 0.85, 0.5]]);
  await seg("evidence", async () => {
    await pointAt('.views button[data-view="evidence"]'); await page.click('.views button[data-view="evidence"]'); await idle();
    facts.evidence = (await text("#bench")).slice(0, 800);
  }, [["#bench", 0.2, 0.15], ["#bench", 0.45, 0.15], ["#bench", 0.7, 0.15], ["#bench", 0.9, 0.15]]);
  await seg("close", async () => {
    await pointAt('.views button[data-view="operate"]'); await page.click('.views button[data-view="operate"]');
    await page.evaluate(() => window.scrollTo(0, 0)); await page.waitForTimeout(400);
  }, [["#graph", 0.5, 0.5], ["#riskval", 0.5, 0.5]]);
  marks.push({ id: "end", t: now() });
  await page.waitForTimeout(400); await cdp.send("Page.stopScreencast");

  fs.writeFileSync(path.join(OUT, "facts.json"), JSON.stringify(facts, null, 1));
  fs.writeFileSync(path.join(OUT, "marks.json"), JSON.stringify({ marks, frames }, null, 1));
  await browser.close();
})().catch((e) => { console.error(e); process.exit(1); });

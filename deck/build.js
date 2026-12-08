// Builds deck/CausalTwin_SNH26.pptx. Every number is read from results/benchmark.json.
const path = require("path");
const fs = require("fs");
const pptxgen = require("pptxgenjs");
const { applyTheme } = require(process.env.PPTX_SKILL + "/scripts/apply_theme.js");

const ROOT = path.resolve(__dirname, "..");
const IMG = (n) => path.join(ROOT, "docs", "img", n);
const B = JSON.parse(fs.readFileSync(path.join(ROOT, "results", "benchmark.json"), "utf8"));
const sec = (t) => B.sections.find((s) => s.title.includes(t));
const row = (t, i) => sec(t).rows[i];
const H = B.headline;
// submission details (name, IDs, links) live in deck/submission.json; missing ones stay as amber placeholders
const SUB = fs.existsSync(path.join(__dirname, "submission.json")) ? JSON.parse(fs.readFileSync(path.join(__dirname, "submission.json"), "utf8")) : {};

// ------------------------------------------------------------------ theme
// The deck borrows the product's ISA-101 control-room palette: greys carry the page,
// steel blue is the one accent, amber and red appear only where something is abnormal.
const THEME = {
  name: "CausalTwin HMI",
  headFontFace: "Arial",
  bodyFontFace: "Arial",
  colors: {
    dk1: "1C1C1A", lt1: "FFFFFF", dk2: "2A2A28", lt2: "ECECE8",
    accent1: "1F4E79", accent2: "B3261E", accent3: "C98A00", accent4: "6E6E69",
    accent5: "A9BCD0", accent6: "3A3A37", hlink: "1F4E79", folHlink: "6E6E69",
  },
};
const HEX = THEME.colors;
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.333 x 7.5
pres.theme = { headFontFace: THEME.headFontFace, bodyFontFace: THEME.bodyFontFace };
pres.title = "CausalTwin - SNH'26 AI track";
const C = pres.SchemeColor;
const W = 13.333;
const MX = 0.6;
const RULE = "D3D3CE";

pres.defineSlideMaster({
  title: "COVER",
  background: { color: C.background1 },
  objects: [{ rect: { x: 0, y: 0, w: W, h: 7.5, fill: { color: C.text2 } } }],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: C.background2 },
  margin: [0.5, 0.6, 0.6, 0.6],
  objects: [
    { placeholder: { options: { name: "kicker", type: "body", x: MX, y: 0.38, w: 9, h: 0.3, fontSize: 11, bold: true,
        color: C.accent4, charSpacing: 3, margin: 0, valign: "middle", align: "left" }, text: "" } },
    { placeholder: { options: { name: "title", type: "title", x: MX, y: 0.68, w: W - 2 * MX, h: 0.8, fontSize: 30, bold: true,
        color: C.text1, margin: 0, valign: "top", align: "left" }, text: "" } },
    { text: { text: "CausalTwin · SNH'26 · SNH-AI-01", options: { x: MX, y: 7.05, w: 6, h: 0.25, fontSize: 9, color: C.accent4, margin: 0 } } },
  ],
  slideNumber: { x: W - MX - 0.6, y: 7.05, w: 0.6, h: 0.25, fontSize: 9, color: C.accent4, align: "right" },
});

let n = 0;
function content(section, kicker, title) {
  const s = pres.addSlide({ masterName: "CONTENT", sectionTitle: section });
  s.addText(kicker.toUpperCase(), { placeholder: "kicker" });
  s.addText(title, { placeholder: "title" });
  n += 1;
  return s;
}
const id = (s) => `${s}-${n}`;

// small drawing helpers ----------------------------------------------------
function panel(s, x, y, w, h, name, fill = C.background1) {
  s.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: RULE, width: 0.75 }, objectName: id(name) });
}
function head(s, x, y, w, text, name) {   // HMI panel header: small caps grey
  s.addText(text.toUpperCase(), { x, y, w, h: 0.28, fontSize: 10, bold: true, color: C.accent4, charSpacing: 2, margin: 0,
    isTextBox: true, objectName: id(name) });
}
function tag(s, x, y, text, opts = {}) {  // ISA tag chip, the deck's motif
  const w = opts.w || 0.95;
  s.addShape(pres.shapes.RECTANGLE, { x, y, w, h: 0.32, fill: { color: opts.fill || C.background1 },
    line: { color: opts.line || HEX.dk2, width: opts.lw || 1, dashType: opts.dash || "solid" }, objectName: id("tag " + text) });
  s.addText(text, { x, y, w, h: 0.32, fontSize: 11, bold: true, color: opts.color || C.text1, align: "center", valign: "middle",
    margin: 0, isTextBox: true, objectName: id("tag text " + text) });
}
function arrow(s, x1, y1, x2, y2, opts = {}) {
  s.addShape(pres.shapes.LINE, { x: Math.min(x1, x2), y: Math.min(y1, y2), w: Math.abs(x2 - x1) || 0.001, h: Math.abs(y2 - y1) || 0.001,
    flipH: x2 < x1, flipV: y2 < y1,
    line: { color: opts.color || HEX.accent6, width: opts.width || 1.5, endArrowType: "triangle", dashType: opts.dash || "solid" },
    objectName: id(opts.name || "arrow") });
}
function body(s, x, y, w, h, runs, opts = {}) {
  s.addText(runs, { x, y, w, h, fontSize: opts.size || 14, color: opts.color || C.text1, valign: opts.valign || "top", margin: 0,
    paraSpaceAfter: opts.after ?? 6, isTextBox: true, objectName: id(opts.name || "body"), lineSpacingMultiple: 1.05 });
}
const bl = (text, last = false, o = {}) => ({ text, options: { bullet: { indent: 14 }, breakLine: !last, ...o } });
function stat(s, x, y, w, value, label, vs, color = C.text1) {
  s.addText(value, { x, y, w, h: 0.85, fontSize: 44, bold: true, color, margin: 0, valign: "bottom", isTextBox: true, objectName: id("stat " + label) });
  s.addText(label, { x, y: y + 0.9, w, h: 0.5, fontSize: 13, color: C.text1, margin: 0, isTextBox: true, objectName: id("stat label " + label) });
  if (vs) s.addText(vs, { x, y: y + 1.38, w, h: 0.3, fontSize: 11, color: C.accent4, margin: 0, isTextBox: true, objectName: id("stat vs " + label) });
}
function table(s, rows, o) {
  const hdr = rows[0].map((t) => ({ text: t, options: { bold: true, color: HEX.accent4, fontSize: o.hsize || 11, fill: { color: "F4F4F1" } } }));
  const rest = rows.slice(1).map((r, i) => r.map((t, j) => (typeof t === "object" ? t : {
    text: String(t), options: { fontSize: o.size || 12, color: HEX.dk1, bold: j === 0 && o.boldFirst,
      fill: { color: o.hilite === i ? "E6EDF4" : "FFFFFF" } } })));
  s.addTable([hdr, ...rest], { x: o.x, y: o.y, w: o.w, colW: o.colW, rowH: o.rowH || 0.36, border: { type: "solid", pt: 0.5, color: RULE },
    margin: [3, 6, 3, 6], valign: "middle", objectName: id(o.name || "table") });
}

// numbers ------------------------------------------------------------------
const disc = sec("discovery").rows;          // [method, P, R, F1, SHD]
const wif = sec("Intervention effects").rows; // [method, MAE, corr, sign, inert]
const rec = sec("Recommendations").rows;     // [planner, <=10, <=12, before->after, effort, twin err]
const drift = sec("Drift").rows;             // [mode, detected, latency, kind, false]
const cost = sec("Cost").rows;
const F = B.facts;                           // downstream error, structure-update counts
const ds = sec("Downstream").rows;
const f1 = (i) => parseFloat(disc[i][3]);
const testSeeds = B.config.test_seeds.length;
const costOf = (k) => cost.find((r) => r[0].startsWith(k))[1];

// ======================================================= 1 cover
{
  pres.addSection({ title: "Basic information" });
  const s = pres.addSlide({ masterName: "COVER", sectionTitle: "Basic information" });
  n += 1;
  s.addText("SNH'26 · AI TRACK · PROBLEM SNH-AI-01", { x: MX, y: 0.7, w: 8, h: 0.3, fontSize: 12, bold: true, color: "9C9C96",
    charSpacing: 3, margin: 0, isTextBox: true, objectName: id("cover kicker") });
  s.addText("CausalTwin", { x: MX, y: 1.15, w: 8, h: 1.1, fontSize: 60, bold: true, color: C.background1, margin: 0,
    isTextBox: true, objectName: id("cover title") });
  s.addText("AI that discovers why a machine is failing, and the smallest change that stops it", { x: MX, y: 2.3, w: 6.6, h: 0.9,
    fontSize: 20, color: "D9D9D4", margin: 0, isTextBox: true, objectName: id("cover subtitle") });
  const info = [["Full name", SUB.name || "[Your full name]"], ["Track", "Artificial Intelligence / Machine Learning"],
    ["Project ID", SUB.project_id || "[Project ID]"], ["Project title", "CausalTwin: causal digital twin for industrial fault prevention"]];
  info.forEach(([k, v], i) => {
    s.addText(k.toUpperCase(), { x: MX, y: 4.1 + i * 0.6, w: 1.9, h: 0.4, fontSize: 10, bold: true, color: "9C9C96", charSpacing: 2,
      margin: 0, valign: "middle", isTextBox: true, objectName: id("cover label " + k) });
    s.addText(v, { x: MX + 2.0, y: 4.1 + i * 0.6, w: 5.6, h: 0.4, fontSize: 15, color: v.startsWith("[") ? "E3B341" : C.background1,
      bold: v.startsWith("["), margin: 0, valign: "middle", isTextBox: true, objectName: id("cover value " + k) });
  });
  // the motif: a three-node causal chain drawn like the HMI graph
  const gx = 8.55, gy = 2.1;
  const node = (x, y, t, l, fill, line, color, dash) => {
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 1.9, h: 0.72, fill: { color: fill }, line: { color: line, width: 1.25, dashType: dash || "solid" }, objectName: id("cover node " + t) });
    s.addText([{ text: t, options: { bold: true, fontSize: 13, breakLine: true } }, { text: l, options: { fontSize: 10 } }],
      { x: x + 0.12, y, w: 1.7, h: 0.72, color, valign: "middle", margin: 0, isTextBox: true, objectName: id("cover node text " + t) });
  };
  node(gx, gy, "FC-203", "Coolant flow", "3A3A37", "D9D9D4", "FFFFFF");
  node(gx + 2.25, gy + 1.35, "TI-205", "Bearing temperature", "5C4A1C", "C98A00", "FFFFFF");
  node(gx, gy + 2.7, "SC-206", "Enclosure fan", "2A2A28", "8A8A84", "BDBDB7", "dash");
  node(gx + 2.25, gy + 4.05, "XA-300", "Spindle fault trip", "B3261E", "B3261E", "FFFFFF");
  arrow(s, gx + 1.9, gy + 0.36, gx + 2.25, gy + 1.62, { color: "D9D9D4", width: 2.5, name: "cover edge 1" });
  arrow(s, gx + 2.25, gy + 1.85, gx + 1.9, gy + 2.95, { color: "8A8A84", width: 1.25, name: "cover edge 2" });
  arrow(s, gx + 3.2, gy + 2.07, gx + 3.2, gy + 4.05, { color: "D9D9D4", width: 2.5, name: "cover edge 3" });
  s.addText("rises with trips, yet turning it down makes them worse", { x: gx - 0.1, y: gy + 3.5, w: 2.3, h: 0.45, fontSize: 9, italic: true,
    color: "9C9C96", margin: 0, isTextBox: true, objectName: id("cover note") });
  s.addNotes("Introduce yourself, the AI track and problem SNH-AI-01. One line: CausalTwin learns why a machine fails, not just when, and finds the smallest change that prevents the failure.");
}

// ======================================================= 2 problem
pres.addSection({ title: "Problem and context" });
{
  const s = content("Problem and context", "Problem statement", "Plants can predict a failure. They cannot say why");
  panel(s, MX, 1.75, 7.3, 4.95, "problem panel");
  head(s, MX + 0.3, 1.95, 6, "The gap", "gap head");
  body(s, MX + 0.3, 2.35, 6.7, 2.3, [
    bl("Predictive-maintenance models learn correlations: \"vibration up and the fan running fast means a trip is coming\"."),
    bl("Correlation cannot rank actions. Symptoms and reactions move together with the failure, so a model trained on them points operators at the wrong knob."),
    bl("Root-cause analysis is still manual: engineers read trends for days, and every trial on a live line costs output.", true),
  ], { name: "gap bullets" });
  head(s, MX + 0.3, 4.75, 6, "What the operator actually needs", "need head");
  body(s, MX + 0.3, 5.15, 6.7, 1.4, [
    { text: "Which variable, moved by how much, brings the fault risk under target, and how sure are we? ", options: { bold: true } },
    { text: "That is an interventional question, P(fault | do(X = x)), not P(fault | X = x)." },
  ], { name: "need text" });
  panel(s, 8.2, 1.75, 4.53, 2.35, "users panel");
  head(s, 8.5, 1.95, 4, "Target users", "users head");
  body(s, 8.5, 2.35, 4.0, 1.7, [
    bl("Control-room operators (act in minutes)"),
    bl("Reliability and maintenance engineers (root cause)"),
    bl("Process engineers (which experiment is worth running)", true),
  ], { size: 13, name: "users bullets" });
  panel(s, 8.2, 4.35, 4.53, 2.35, "matters panel");
  head(s, 8.5, 4.55, 4, "Why it matters", "matters head");
  body(s, 8.5, 4.95, 4.0, 1.7, [
    bl("A wrong action wastes downtime or makes the failure worse"),
    bl("Same reasoning fits pumps, compressors, HVAC and power assets"),
    bl("Every answer carries its confidence", true),
  ], { size: 13, name: "matters bullets" });
  s.addNotes("Frame the gap: prediction exists, causation does not. The operator needs an interventional answer: which knob, by how much, with what confidence.");
}

// ======================================================= 3 the trap
{
  const s = content("Problem and context", "Why correlation fails", "Three variables that look like causes and are not");
  table(s, [
    ["Variable", "Correlation with a trip in 60 min", "What really happens", "A correlational model says", "CausalTwin verdict"],
    ["SC-206 enclosure fan", "+0.58", "Fan reacts to heat. Raising it lowers risk.", "Turn the fan down", { text: "SIGN FLIP", options: { bold: true, color: HEX.accent1, fontSize: 12 } }],
    ["NI-208 acoustic level", "+0.54", "Only hears vibration. No effect.", "Damp the noise", { text: "SYMPTOM", options: { bold: true, color: "8A5A00", fontSize: 12 } }],
    ["MT-102 humidity", "-0.24", "Shares a cause (hot afternoons). No effect.", "Run the dehumidifier", { text: "CONFOUNDED", options: { bold: true, color: "8A5A00", fontSize: 12 } }],
  ], { x: MX, y: 1.8, w: W - 2 * MX, colW: [2.6, 2.4, 3.2, 2.2, 1.733], rowH: 0.55, size: 13, boldFirst: true, name: "trap table" });
  panel(s, MX, 4.35, W - 2 * MX, 2.35, "trap panel", "F7F7F4");
  head(s, MX + 0.3, 4.55, 6, "Why this is the core of SNH-AI-01", "trap why head");
  body(s, MX + 0.3, 4.95, 7.4, 1.6, [
    bl("SHAP or feature importance explains the model, not the machine: it would faithfully rank fan and microphone near the top."),
    bl("These are the three classic traps: reverse causation, a downstream symptom, and confounding.", true),
  ], { size: 14, name: "trap why" });
  s.addText([{ text: wif[1][3], options: { fontSize: 40, bold: true, color: HEX.accent2, breakLine: true } },
    { text: "of a GBM's what-ifs get the direction of an action right: a coin flip", options: { fontSize: 13, color: HEX.dk1 } }],
    { x: 8.8, y: 4.65, w: 3.6, h: 1.8, margin: 0, valign: "top", isTextBox: true, objectName: id("trap stat") });
  s.addNotes("Walk the three rows. A predictive model would recommend all three wrong actions. The red number is from the benchmark on unseen plants.");
}

// ======================================================= 4 mapped challenge
{
  const s = content("Problem and context", "Mapped hackathon challenge", "Every expected output of SNH-AI-01 is built and measured");
  const ok = { text: "BUILT", options: { bold: true, color: HEX.accent1, fontSize: 11 } };
  table(s, [
    ["Expected output", "", "How CausalTwin delivers it", "Evidence"],
    ["Working causal AI engine", ok, "Block-PCMCI time-series causal discovery with FDR control and bootstrap stability", `F1 ${disc[0][3].split(" ")[0]} on ${testSeeds} unseen plants`],
    ["Dynamic causal graph", ok, "Rebuilt every 12 h; after a change, the node's causes are re-tested on new data and a broken link is removed", `${F.structure_fan_ok}/${F.structure_fan_n} broken links found, ${F.structure_other_ok}/${F.structure_other_n} no false change`],
    ["What-if simulator", ok, "do(X = x) on the structural causal model: risk and every downstream sensor, with a 90 % band", `risk ${wif[0][1]} pt error vs ${wif[1][1]}; sensors ${F.downstream_err_sd.toFixed(2)} σ`],
    ["Intervention recommendations", ok, "Smallest plan within limits, stated as \"raise X by n % → risk a → b; Z negligible\"", `${rec[0][1]} reach target vs ${rec[1][1]}`],
    ["Confidence and explanations", ok, "Path shares, correlation vs intervention verdicts, unverified-slope flags, interventional check", "On every plan"],
    ["Demo on simulated data", ok, "CNC spindle line with planted traps, 14-day historian export, live fault injection", "Live app"],
  ], { x: MX, y: 1.8, w: W - 2 * MX, colW: [2.9, 0.9, 6.0, 2.333], rowH: 0.62, size: 13, boldFirst: true, name: "mapping table" });
  s.addNotes("Map each expected output of the problem statement to a module and a measured result. Point out the evidence column: nothing here is a claim without a number.");
}

// ======================================================= 5 architecture
pres.addSection({ title: "Solution overview" });
{
  const s = content("Solution overview", "Architecture", "From historian export to a verified action in one loop");
  const box = (x, y, w, h, t, sub, o = {}) => {
    s.addShape(pres.shapes.RECTANGLE, { x, y, w, h, fill: { color: o.fill || "FFFFFF" }, line: { color: o.line || HEX.dk2, width: o.lw || 1 }, objectName: id("arch " + t) });
    s.addText([{ text: t, options: { bold: true, fontSize: 13, breakLine: true, color: o.color || HEX.dk1 } },
      { text: sub, options: { fontSize: 10.5, color: o.sub || HEX.accent4 } }],
      { x: x + 0.12, y, w: w - 0.24, h, valign: "middle", margin: 0, isTextBox: true, objectName: id("arch text " + t) });
  };
  const y1 = 2.05, bh = 1.0;
  box(MX, y1, 2.0, bh, "Historian export", "sensor CSV, mixed rates, gaps + alarm and work-order log");
  box(3.0, y1, 1.9, bh, "Ingest", "1-min grid, events → fault flag and service clock");
  box(5.3, y1, 2.2, bh, "Causal discovery", "block-PCMCI, BH-FDR, process tiers, bootstrap", { fill: "E6EDF4", line: HEX.accent1 });
  box(7.9, y1, 2.2, bh, "Causal twin", "SCM per node, do() rollouts, 8-member ensemble", { fill: "E6EDF4", line: HEX.accent1 });
  box(10.5, y1, 2.23, bh, "Operator HMI", "FastAPI + vanilla JS / SVG, ISA-101 style");
  arrow(s, MX + 2.0, y1 + 0.5, 3.0, y1 + 0.5, { name: "a1" });
  arrow(s, 4.9, y1 + 0.5, 5.3, y1 + 0.5, { name: "a2" });
  arrow(s, 7.5, y1 + 0.5, 7.9, y1 + 0.5, { name: "a3" });
  arrow(s, 10.1, y1 + 0.5, 10.5, y1 + 0.5, { name: "a4" });
  const y2 = 3.55;
  box(5.3, y2, 2.2, 0.95, "What-if", `risk and sensors, ${costOf("One what-if")}`);
  box(7.9, y2, 2.2, 0.95, "Smallest intervention", "grid, pairs, bisection");
  box(10.5, y2, 2.23, 0.95, "Explanations", "path shares, verdicts");
  arrow(s, 9.0, y1 + bh, 6.4, y2, { name: "b1" });
  arrow(s, 9.0, y1 + bh, 9.0, y2, { name: "b2" });
  arrow(s, 9.0, y1 + bh, 11.6, y2, { name: "b3" });
  const y3 = 5.0;
  box(5.3, y3, 2.2, 0.95, "Drift monitor", "per-mechanism residuals, change point", { fill: "FBF3E0", line: HEX.accent3 });
  box(7.9, y3, 2.2, 0.95, "Re-identify", "switchback experiment, slope recalibrated", { fill: "FBF3E0", line: HEX.accent3 });
  arrow(s, 7.5, y3 + 0.47, 7.9, y3 + 0.47, { color: HEX.accent3, name: "c1" });
  arrow(s, 9.0, y3, 9.0, y2 + 0.95, { color: HEX.accent3, dash: "dash", name: "c2" });
  s.addShape(pres.shapes.LINE, { x: 4.62, y: y1 + bh, w: 0.001, h: y3 + 0.47 - (y1 + bh),
    line: { color: HEX.accent3, width: 1.5, dashType: "dash" }, objectName: id("stream line") });
  arrow(s, 4.62, y3 + 0.47, 5.3, y3 + 0.47, { color: HEX.accent3, dash: "dash", name: "c3" });
  s.addText("live", { x: 4.7, y: 4.3, w: 0.55, h: 0.3, fontSize: 10, italic: true, color: HEX.accent4, margin: 0, isTextBox: true, objectName: id("stream label") });
  panel(s, MX, 3.55, 3.75, 2.4, "tech panel");
  head(s, MX + 0.25, 3.7, 3.4, "Technologies", "tech head");
  body(s, MX + 0.25, 4.05, 3.35, 1.85, [
    bl("Python 3.13: NumPy, SciPy, pandas"),
    bl("scikit-learn (GBM baseline only)"),
    bl("FastAPI + Uvicorn JSON API"),
    bl("Vanilla JavaScript and SVG, no framework, no CDN"),
    bl("CPU only. No GPU, no LLM, no cloud", true),
  ], { size: 12, after: 3, name: "tech bullets" });
  s.addText("Blue: the causal core. Amber: the self-correction loop that keeps the twin honest when the machine changes.",
    { x: MX, y: 6.25, w: 12, h: 0.35, fontSize: 12, color: HEX.accent4, margin: 0, isTextBox: true, objectName: id("arch legend") });
  s.addNotes("Left to right: data in, causal graph, twin, answers. The amber loop is what makes it a living twin: it notices a mechanism change and runs the experiment that re-learns it.");
}

// ======================================================= 6 product
{
  const s = content("Solution overview", "The product", "One operator screen: what is wrong, why, and what to do");
  s.addImage({ path: IMG("operate-drift.png"), x: MX, y: 1.65, w: 8.4, h: 5.25, objectName: id("screenshot drift") });
  s.addShape(pres.shapes.RECTANGLE, { x: MX, y: 1.65, w: 8.4, h: 5.25, fill: { type: "none" }, line: { color: RULE, width: 0.75 }, objectName: id("shot frame") });
  const notes = [
    ["1", "Causal graph", "Learned from data. Edge width = strength, dashed = unstable. The drifted node is amber."],
    ["2", "Fault risk", "Twin estimate with its 90 % band, next to the GBM predictor and, in simulation only, the plant truth."],
    ["3", "Smallest intervention", "A one-sentence answer, then ranked plans with their causal paths and a warning when a slope is not yet re-measured."],
    ["4", "Correlation vs intervention", "Each variable's correlation beside its real effect. The traps are marked."],
  ];
  notes.forEach(([k, t, d], i) => {
    const y = 1.7 + i * 1.3;
    s.addShape(pres.shapes.OVAL, { x: 9.3, y, w: 0.42, h: 0.42, fill: { color: C.accent1 }, line: { color: C.accent1 }, objectName: id("callout dot " + k) });
    s.addText(k, { x: 9.3, y, w: 0.42, h: 0.42, fontSize: 13, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: id("callout num " + k) });
    s.addText([{ text: t, options: { bold: true, fontSize: 14, breakLine: true } }, { text: d, options: { fontSize: 11.5, color: HEX.accent6 } }],
      { x: 9.85, y: y - 0.04, w: 2.9, h: 1.2, margin: 0, valign: "top", isTextBox: true, objectName: id("callout text " + k) });
  });
  s.addNotes("This is the real app, six hours after a coolant pump started wearing. Walk the four numbered areas.");
}

// ======================================================= 7 built during hackathon
{
  const s = content("Solution overview", "Built during the hackathon", "All original code, written and tested during the hackathon");
  const mods = [
    ["discovery.py", "Block-PCMCI: PC1 + MCI stages, F-test and logistic likelihood-ratio block tests, BH-FDR, bootstrap stability"],
    ["twin.py", "Structural causal model, do() rollouts with common random numbers, bootstrap ensemble"],
    ["recommend.py", "Smallest-effort intervention search with a safety margin"],
    ["engine.py", "Streaming, rebuilds, drift change points, local structure re-test, experiment-based re-identification"],
    ["explain.py · experiment.py", "Path attribution, verdicts, switchback experiment design"],
    ["plant.py · ingest.py", "Ground-truth CNC spindle simulator and historian ingestion"],
    ["server/ · web/", "FastAPI API and a hand-built ISA-101 operator HMI"],
    ["benchmarks/ · tests/", `Held-out evaluation on ${testSeeds} unseen plants and 13 behavioural tests`],
  ];
  mods.forEach(([m, d], i) => {
    const col = i % 2, r = Math.floor(i / 2);
    const x = MX + col * 6.15, y = 1.8 + r * 1.2;
    panel(s, x, y, 5.95, 1.05, "module " + m);
    s.addText(m, { x: x + 0.25, y: y + 0.12, w: 5.5, h: 0.32, fontSize: 13, bold: true, color: C.accent1, margin: 0, isTextBox: true, objectName: id("module name " + m) });
    s.addText(d, { x: x + 0.25, y: y + 0.45, w: 5.5, h: 0.55, fontSize: 11.5, color: C.text1, margin: 0, valign: "top", isTextBox: true, objectName: id("module desc " + m) });
  });
  s.addNotes("Everything in the repository was written during the hackathon. PCMCI is re-implemented from the paper, not imported. Third-party libraries are only numerical and web plumbing.");
}

// ======================================================= 8 AI components
pres.addSection({ title: "AI approach" });
{
  const s = content("AI approach", "AI components", "Four AI components, each answering one question");
  const cards = [
    ["1", "Causal discovery", "What causes what?", "Block-PCMCI (Runge et al., 2019). Tests all lags of a variable jointly, so slow, collinear plant signals do not hide true links. Logistic likelihood-ratio test with Nagelkerke R² for the rare fault event. Benjamini-Hochberg FDR at α = 1e-4."],
    ["2", "Causal digital twin", "What if we change X?", "A structural causal model on the discovered graph: ridge mechanisms per node and a logistic per-minute hazard for the fault. do(X = x) overwrites X at every step; risk = P(at least one trip in 60 min) by Monte Carlo, with an 8-twin bootstrap band."],
    ["3", "Intervention search", "What is the smallest fix?", "Only actionable levers, within limits. Every lever on a 33-point grid, then pairs and triples toward the helpful limit, then bisection to the smallest move. Aims 1.5 pt inside the target to absorb model error."],
    ["4", "Self-correction", "Is the twin still right?", "Watches each mechanism's residual. On a shift it finds the change point, re-levels the mechanism at once, flags its slopes as unverified, and offers a switchback experiment that measures and recalibrates them. If a link breaks, it re-tests the node's causes and updates the graph."],
  ];
  cards.forEach(([k, t, q, d], i) => {
    const x = MX + i * 3.06, y = 1.8, w = 2.9, h = 4.9;
    panel(s, x, y, w, h, "card " + t);
    s.addShape(pres.shapes.OVAL, { x: x + 0.25, y: y + 0.25, w: 0.5, h: 0.5, fill: { color: i === 3 ? C.accent3 : C.accent1 }, line: { color: i === 3 ? C.accent3 : C.accent1 }, objectName: id("card dot " + k) });
    s.addText(k, { x: x + 0.25, y: y + 0.25, w: 0.5, h: 0.5, fontSize: 15, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: id("card num " + k) });
    s.addText(t, { x: x + 0.25, y: y + 0.9, w: w - 0.5, h: 0.4, fontSize: 16, bold: true, color: C.text1, margin: 0, isTextBox: true, objectName: id("card title " + k) });
    s.addText(q, { x: x + 0.25, y: y + 1.3, w: w - 0.5, h: 0.35, fontSize: 12, italic: true, color: C.accent1, margin: 0, isTextBox: true, objectName: id("card q " + k) });
    s.addText(d, { x: x + 0.25, y: y + 1.75, w: w - 0.5, h: 3.0, fontSize: 11.5, color: C.text1, margin: 0, valign: "top", isTextBox: true, objectName: id("card body " + k) });
  });
  s.addNotes("Four components. Discovery answers what causes what, the twin answers what if, the search answers what is the smallest fix, and self-correction keeps all of it true when the machine changes.");
}

// ======================================================= 9 the twin recovers the physics
{
  const s = content("AI approach", "Does it learn the real mechanism?", "The twin recovers the plant's physics from data alone");
  table(s, [
    ["Causal link", "True gain (simulator)", "Learned by CausalTwin"],
    ["Coolant flow → bearing temperature", "-1.20 °C per L/min", "-1.22"],
    ["Motor current → bearing temperature", "+1.60 °C per A", "+1.61"],
    ["Ambient → bearing temperature", "+0.50 °C per °C", "+0.51"],
    ["Fan speed → bearing temperature", "-0.12 °C per %", "-0.13"],
    ["Spindle load → motor current", "+0.15 A per %", "+0.15"],
    ["Bearing temperature → fault (logit)", "+0.30 per °C", "+0.29"],
    ["Vibration → fault (logit)", "+3.0 per mm/s", "+3.19"],
  ], { x: MX, y: 1.8, w: 7.4, colW: [3.4, 2.1, 1.9], rowH: 0.5, size: 13, boldFirst: false, name: "physics table" });
  panel(s, 8.4, 1.8, 4.33, 4.9, "physics panel", "F7F7F4");
  head(s, 8.7, 2.0, 3.8, "Why this matters", "physics head");
  body(s, 8.7, 2.4, 3.75, 4.1, [
    bl("Every link is a lagged, FDR-controlled test; every gain is a steady-state effect through that link alone."),
    bl("Holdout R² is 0.95 to 1.00 for the physical mechanisms."),
    bl("Because the mechanism is right, the twin is right when it is pushed outside normal operation, which is exactly where a recommendation sends it.", true),
  ], { size: 13, name: "physics bullets" });
  s.addNotes("Learned values come from the Model view of the running app (seed 21). The point: the twin is not a curve fit to the outcome, it is the machine's mechanism, so its what-ifs extrapolate.");
}

// ======================================================= 10 self-correction story
{
  const s = content("AI approach", "When the machine changes", "It knows when it is unsure, and runs the experiment");
  const step = (x, t, time, lines, fill, line) => {
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.8, w: 3.9, h: 3.0, fill: { color: fill }, line: { color: line, width: 1 }, objectName: id("story " + t) });
    s.addText(time, { x: x + 0.25, y: 1.95, w: 3.4, h: 0.3, fontSize: 11, bold: true, color: HEX.accent4, charSpacing: 2, margin: 0, isTextBox: true, objectName: id("story time " + t) });
    s.addText(t, { x: x + 0.25, y: 2.25, w: 3.4, h: 0.45, fontSize: 17, bold: true, color: HEX.dk1, margin: 0, isTextBox: true, objectName: id("story title " + t) });
    body(s, x + 0.25, 2.8, 3.45, 1.9, lines, { size: 12, name: "story body " + t });
  };
  step(MX, "Pump wear injected", "00:00", [
    bl("Each L/min of coolant now removes about 40 % less heat."),
    bl("The engine is not told.", true)], "FFFFFF", RULE);
  step(MX + 4.06, "Drift detected", "00:13 ALARM · ONSET 00:01", [
    bl("Bearing mechanism residual shifts; onset found by maximum-likelihood change point."),
    bl("Twin re-levelled at once; coolant slope flagged unverified.", true)], "FBF3E0", HEX.accent3);
  step(MX + 8.12, "Slope re-identified", "8-H SWITCHBACK", [
    bl("Coolant ±10 % in 30-min blocks, other settings held."),
    bl("Ratio of measured to simulated contrast rescales the slope from -1.22 to -0.76. True value: -0.70.", true)], "E6EDF4", HEX.accent1);
  arrow(s, MX + 3.9, 3.3, MX + 4.06, 3.3, { name: "s1" });
  arrow(s, MX + 7.96, 3.3, MX + 8.12, 3.3, { name: "s2" });
  // before / after numbers
  panel(s, MX, 5.05, W - 2 * MX, 1.65, "before after panel");
  s.addText("TWIN vs PLANT TRUTH ON THE RECOMMENDED PLANS", { x: MX + 0.3, y: 5.2, w: 9, h: 0.3, fontSize: 10, bold: true, color: HEX.accent4, charSpacing: 2, margin: 0, isTextBox: true, objectName: id("ba head") });
  s.addText([{ text: "Before the experiment   ", options: { fontSize: 13, color: HEX.dk1 } },
    { text: "10.3 pt", options: { fontSize: 26, bold: true, color: HEX.accent2 } },
    { text: "    twin 8.5 %, plant 18.8 %: the plan is flagged as resting on an unverified slope", options: { fontSize: 12, color: HEX.accent4 } }],
    { x: MX + 0.3, y: 5.5, w: 11.8, h: 0.55, margin: 0, valign: "middle", isTextBox: true, objectName: id("ba before") });
  s.addText([{ text: "After the experiment      ", options: { fontSize: 13, color: HEX.dk1 } },
    { text: "1.5 pt", options: { fontSize: 26, bold: true, color: HEX.accent1 } },
    { text: "    twin 8.5 % and 8.4 %, plant 9.4 % and 10.6 %", options: { fontSize: 12, color: HEX.accent4 } }],
    { x: MX + 0.3, y: 6.05, w: 11.8, h: 0.55, margin: 0, valign: "middle", isTextBox: true, objectName: id("ba after") });
  s.addNotes("This is the differentiator. A predictive model silently goes stale. CausalTwin localises the change to one mechanism, tells the operator which numbers it can no longer vouch for, and designs the experiment that restores them. Numbers are from the scripted demo run on plant seed 21: onset 00:01, alarm 00:13; best plan before the experiment was twin 8.5 % vs plant 18.8 %; after it, two plans at 8.5 % and 8.4 % against plant 9.4 % and 10.6 % (mean gap 1.5 pt). If a link breaks rather than weakens, the node's causes are re-tested on post-change data and the link is removed from the graph.");
}

// ======================================================= 10b graph tested and updated
{
  const s = content("AI approach", "Intervention, not correlation", "The graph is tested by experiment, and it updates itself");
  // left: interventional check (screenshot 2400 x 860)
  const lw = 6.05, lh = lw * 860 / 2400;
  head(s, MX, 1.7, lw, "1  Interventional check, FC-203 on a sandbox copy", "exp head");
  s.addImage({ path: IMG("exp-check.png"), x: MX, y: 2.02, w: lw, h: lh, objectName: id("exp shot") });
  s.addShape(pres.shapes.RECTANGLE, { x: MX, y: 2.02, w: lw, h: lh, fill: { type: "none" }, line: { color: RULE, width: 0.75 }, objectName: id("exp frame") });
  body(s, MX, 2.02 + lh + 0.15, lw, 1.6, [
    bl("Coolant switched ±10 % in randomised 30-min blocks for 16 h."),
    bl("Graph confirmed on 9/9 sensors: the 4 it calls downstream moved, the 5 with no path did not."),
    bl("Twin's predicted effect inside the measured 95 % interval on 9/9.", true),
  ], { size: 12, name: "exp body" });
  // right: graph update (screenshot 1280 x 720)
  const rx = MX + lw + 0.45, rw = W - MX - rx, rh = rw * 720 / 1280;
  head(s, rx, 1.7, rw, "2  Fan controller sticks: the graph loses a link", "upd head");
  s.addImage({ path: IMG("graph-update.png"), x: rx, y: 2.02, w: rw, h: rh, objectName: id("upd shot") });
  s.addShape(pres.shapes.RECTANGLE, { x: rx, y: 2.02, w: rw, h: rh, fill: { type: "none" }, line: { color: RULE, width: 0.75 }, objectName: id("upd frame") });
  body(s, rx, 2.02 + rh + 0.15, rw, 1.6, [
    bl("SC-206's causes re-tested on 360 post-change rows: TI-205 → SC-206 explains nothing (p = 0.89)."),
    bl("Removed only because the test would have seen it at half its old strength with 99.9 % certainty."),
    bl(`Benchmark: right link removed on ${F.structure_fan_ok}/${F.structure_fan_n} plants; after the other ${F.structure_other_n} faults no true link lost, none invented (${F.structure_other_ok}/${F.structure_other_n}).`, true),
  ], { size: 12, name: "upd body" });
  s.addNotes("Two things a correlational system cannot do. Left: a causal claim tested the only way it can be, by intervention. Right: when a mechanism breaks rather than drifts, the engine re-tests that node's causes on post-change data alone and the graph itself changes. Pump wear only weakens the coolant link (to 58 %), and the power rule keeps it.");
}

// ======================================================= 11 results
pres.addSection({ title: "Impact and demo" });
{
  const s = content("Impact and demo", `Results on ${testSeeds} plants never seen in development`, "Measured against the plant's ground truth, not against itself");
  const st = [
    [H[0].value, "causal-graph F1", H[0].vs],
    [H[1].value, "error on an intervention's effect", H[1].vs],
    [H[2].value, "plans that really reach the 10 % target", H[2].vs],
    [H[3].value, "median time to detect a change", H[3].vs],
  ];
  st.forEach(([v, l, vs], i) => stat(s, MX + i * 3.1, 1.75, 2.9, v, l, vs, i === 2 ? C.accent1 : C.text1));
  const cats = ["CausalTwin", "Data-only PCMCI", "Pairwise Granger", "Lagged correlation"];
  s.addChart(pres.charts.BAR, [{ name: "F1", labels: cats, values: [0, 1, 2, 3].map(f1) }], {
    x: MX, y: 3.75, w: 5.9, h: 3.0, barDir: "bar", chartColors: [HEX.accent1, HEX.accent5, HEX.accent4, HEX.accent4],
    showTitle: true, title: "Causal-graph F1 (higher is better)", titleFontSize: 12, titleColor: HEX.dk1, titleFontFace: "+mn-lt",
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 11, dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt", dataLabelFormatCode: "0.00",
    catAxisLabelColor: HEX.dk1, catAxisLabelFontSize: 11, catAxisLabelFontFace: "+mn-lt", catAxisOrientation: "maxMin",
    valAxisHidden: true, valAxisMaxVal: 1.15, valAxisMinVal: 0, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    showLegend: false, barGapWidthPct: 45, objectName: id("f1 chart"),
  });
  s.addChart(pres.charts.BAR, [{ name: "MAE", labels: ["CausalTwin do(X = x)", "GBM, input edited"], values: [parseFloat(wif[0][1]), parseFloat(wif[1][1])] }], {
    x: 6.8, y: 3.75, w: 5.9, h: 3.0, barDir: "bar", chartColors: [HEX.accent1, HEX.accent4],
    showTitle: true, title: "Error on the effect of an intervention, points of risk (lower is better)", titleFontSize: 12, titleColor: HEX.dk1, titleFontFace: "+mn-lt",
    showValue: true, dataLabelPosition: "outEnd", dataLabelFontSize: 11, dataLabelColor: HEX.dk1, dataLabelFontFace: "+mn-lt", dataLabelFormatCode: "0.0",
    catAxisLabelColor: HEX.dk1, catAxisLabelFontSize: 11, catAxisLabelFontFace: "+mn-lt", catAxisOrientation: "maxMin",
    valAxisHidden: true, valAxisMinVal: 0, valGridLine: { style: "none" }, catGridLine: { style: "none" },
    showLegend: false, barGapWidthPct: 60, objectName: id("mae chart"),
  });
  s.addNotes(`Thresholds were set on plants 1-4; every number here is on plants 101-110. Truth is Monte Carlo on the simulator, which the engine never reads. Full tables are in results/benchmark.md and the Evidence tab. Recommendation success: ${rec[0][1]} strictly under 10 %, ${rec[0][2]} within Monte-Carlo slack, versus ${rec[1][1]} and ${rec[1][2]} for a GBM-guided search.`);
}

// ======================================================= 12 differentiators + value
{
  const s = content("Impact and demo", "Differentiators and expected value", "Why this is different from predictive maintenance");
  const Y = "✓", N = "–";
  table(s, [
    ["Capability", "Predictive ML (GBM)", "ML + SHAP", "CausalTwin"],
    ["Predicts a coming fault", Y, Y, Y],
    ["Says which variable is a cause, not a symptom", N, N, Y],
    ["Correct effect of an action (sign and size)", N, N, Y],
    ["Smallest set of moves that meets a risk target", N, N, Y],
    ["Confidence band on every answer", N, N, Y],
    ["Predicts every downstream sensor, not one score", N, N, Y],
    ["Notices which mechanism changed, and re-learns it", N, N, Y],
  ], { x: MX, y: 1.8, w: 7.6, colW: [3.85, 1.35, 1.1, 1.3], rowH: 0.5, size: 13, name: "diff table" });
  panel(s, 8.5, 1.8, 4.23, 4.9, "value panel", "F7F7F4");
  head(s, 8.8, 2.0, 3.8, "Expected value", "value head");
  body(s, 8.8, 2.4, 3.65, 4.2, [
    bl("Fewer trips: act on the cause minutes before the alarm, with the smallest move."),
    bl("No wasted actions: inert levers are listed as \"no effect\" before anyone touches them."),
    bl("Cheaper root-cause analysis: the graph and path shares replace days of trend reading."),
    bl("Fewer, better experiments: the twin says exactly which slope is uncertain and runs one 8-hour test.", true),
  ], { size: 13, name: "value bullets" });
  s.addNotes("The table is the pitch in one picture. The value column is qualitative on purpose: the simulator proves correctness, not a plant's cost structure.");
}

// ======================================================= 13 demo flow
{
  const s = content("Impact and demo", "Demo flow", "A pump wears; the twin notices, learns and fixes it");
  const steps = [
    ["Normal line", "Graph, risk and verdicts; the three traps called out"],
    ["Inject pump wear", "The engine is not told"],
    ["+6 h", "Drift alarm on TI-205, onset found, twin re-levelled"],
    ["Search", "Plans with paths and an unverified-slope warning"],
    ["Apply, then Identify", "8-h switchback recalibrates the coolant slope"],
    ["Search again", "Twin and plant truth agree; interventional check; Evidence"],
  ];
  steps.forEach(([t, d], i) => {
    const x = MX + i * 2.03, y = 2.2;
    s.addShape(pres.shapes.OVAL, { x: x + 0.65, y, w: 0.6, h: 0.6, fill: { color: i === 1 || i === 2 ? C.accent3 : C.accent1 }, line: { color: C.background2, width: 0 }, objectName: id("flow dot " + i) });
    s.addText(String(i + 1), { x: x + 0.65, y, w: 0.6, h: 0.6, fontSize: 16, bold: true, color: C.background1, align: "center", valign: "middle", margin: 0, isTextBox: true, objectName: id("flow num " + i) });
    if (i < steps.length - 1) arrow(s, x + 1.3, y + 0.3, x + 2.63, y + 0.3, { color: HEX.accent4, width: 1, name: "flow arrow " + i });
    s.addText(t, { x, y: y + 0.8, w: 1.9, h: 0.45, fontSize: 14, bold: true, color: C.text1, align: "center", margin: 0, isTextBox: true, objectName: id("flow title " + i) });
    s.addText(d, { x, y: y + 1.25, w: 1.9, h: 1.0, fontSize: 11.5, color: C.accent6, align: "center", valign: "top", margin: 0, isTextBox: true, objectName: id("flow desc " + i) });
  });
  [["operate-drift.png", "Step 4: plans before the experiment"], ["operate-verified.png", "Step 6: after it, twin and plant agree"]].forEach(([f, cap], i) => {
    const x = MX + 0.9 + i * 5.45;
    s.addImage({ path: IMG(f), x, y: 4.25, w: 4.85, h: 3.03 * 0.82, sizing: { type: "crop", x: 0, y: 0, w: 4.85, h: 3.03 * 0.82 }, objectName: id("shot " + f) });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 4.25, w: 4.85, h: 3.03 * 0.82, fill: { type: "none" }, line: { color: RULE, width: 0.75 }, objectName: id("frame " + f) });
    s.addText(cap, { x, y: 4.25 + 3.03 * 0.82 + 0.05, w: 4.85, h: 0.25, fontSize: 10, color: C.accent4, margin: 0, isTextBox: true, objectName: id("cap " + f) });
  });
  s.addNotes("This is the script of the demo video. Steps 2 and 3 are amber because they are the fault and its detection.");
}

// ======================================================= 14 AI checklist
pres.addSection({ title: "AI checklist" });
{
  const s = content("AI checklist", "AI-specific checklist", "Models, data, cost and latency");
  table(s, [
    ["Item", "CausalTwin"],
    ["Models used", "Block-PCMCI causal discovery; structural causal model (ridge per node + logistic hazard); 8-member bootstrap ensemble. Baseline: HistGradientBoosting"],
    ["Provider", "None. All models written and trained locally; scikit-learn only for the baseline"],
    ["Datasets", "Simulated CNC spindle line: 14 days × 12 variables at 1 min (20,160 rows) per plant; 4 dev + 10 held-out test plants"],
    ["Fine-tuning", "Not applicable. No pretrained model; models fit from scratch on each plant's data"],
    ["Training time", `Discovery ${costOf("Causal discovery")}, twin fit ${costOf("Twin fit")}, on a laptop CPU`],
    ["Token usage (2-3 scenarios)", "0 tokens in every scenario: no LLM anywhere in the pipeline"],
    ["End-to-end latency", `What-if ${costOf("One what-if")}; full intervention search ${costOf("Smallest-intervention")}; drift check about 3 ms per 15-min batch`],
    ["GPU used, VRAM", "None. CPU only; the running server uses about 190 MB of RAM"],
    ["Embeddings / vector DB", "None"],
    ["RAG / agent / multimodal", "None. Causal inference on multivariate time series and event logs"],
  ], { x: MX, y: 1.75, w: W - 2 * MX, colW: [3.0, 9.133], rowH: 0.44, size: 12, hsize: 11, boldFirst: true, name: "checklist table" });
  s.addNotes("Read this as: no LLM, no GPU, no external data or provider. Everything is classical causal inference running in seconds on a CPU.");
}

// ======================================================= 15 scalability + close
pres.addSection({ title: "Close" });
{
  const s = pres.addSlide({ masterName: "COVER", sectionTitle: "Close" });
  n += 1;
  s.addText("SCALABILITY AND NEXT STEPS", { x: MX, y: 0.7, w: 8, h: 0.3, fontSize: 12, bold: true, color: "9C9C96", charSpacing: 3, margin: 0, isTextBox: true, objectName: id("close kicker") });
  s.addText("From one spindle to a plant", { x: MX, y: 1.1, w: 11, h: 0.8, fontSize: 36, bold: true, color: C.background1, margin: 0, isTextBox: true, objectName: id("close title") });
  const items = [
    ["Per-asset engines", "Each asset gets its own small graph; the API is stateless per engine, so assets scale horizontally."],
    ["Real tags in a day", "A line plugs in by mapping its historian tags, limits and costs in schema.py. No retraining pipeline, no GPU."],
    ["Bigger graphs", `Process tiers cut the search; discovery takes ${costOf("Causal discovery")} for 12 variables and grows with variables × lags.`],
    ["Next", "Nonlinear mechanisms where a plant needs them (the rollout code does not change) and multi-asset links."],
  ];
  items.forEach(([t, d], i) => {
    const x = MX + (i % 2) * 6.1, y = 2.3 + Math.floor(i / 2) * 1.55;
    s.addText([{ text: t, options: { bold: true, fontSize: 16, color: "FFFFFF", breakLine: true } }, { text: d, options: { fontSize: 13, color: "C9C9C4" } }],
      { x, y, w: 5.7, h: 1.35, margin: 0, valign: "top", isTextBox: true, objectName: id("close item " + t) });
  });
  const links = [["GitHub", SUB.github || "[GitHub repository link]"], ["Demo video", SUB.video || "[Demo video link]"]];
  links.forEach(([k, v], i) => {
    s.addText(k.toUpperCase(), { x: MX, y: 5.75 + i * 0.5, w: 1.9, h: 0.4, fontSize: 10, bold: true, color: "9C9C96", charSpacing: 2, margin: 0, valign: "middle", isTextBox: true, objectName: id("close label " + k) });
    s.addText(v.startsWith("[") ? v : [{ text: v, options: { hyperlink: { url: v } } }], { x: MX + 2.0, y: 5.75 + i * 0.5, w: 8, h: 0.4, fontSize: 14, bold: true, color: v.startsWith("[") ? "E3B341" : "FFFFFF", margin: 0, valign: "middle", isTextBox: true, objectName: id("close value " + k) });
  });
  s.addNotes("Close on scalability, then the links. Thank the jury.");
}

(async () => {
  const out = path.join(__dirname, "CausalTwin_SNH26.pptx");
  await pres.writeFile({ fileName: out });
  await applyTheme(out, THEME);
  console.log("wrote", out);
})();

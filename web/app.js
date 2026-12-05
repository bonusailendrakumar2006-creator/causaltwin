import { drawGraph } from "./graph.js";
import { spark, divBar, bar, riskBar, faultStrip, trajChart, svgEl } from "./charts.js";

const $ = s => document.querySelector(s);
const h = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const k of kids.flat()) if (k != null) e.append(k instanceof Node ? k : document.createTextNode(k));
  return e;
};

let S = null;
let liveTimer = null;
const touched = new Map();   // what-if levers the user has moved

// ------------------------------------------------------------------- io
let pending = 0;
async function api(path, body) {
  pending++; $("#busy").classList.add("on"); setDisabled(true);
  try {
    const r = await fetch(path, body === undefined ? {} : {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
    });
    if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
    return await r.json();
  } finally {
    if (--pending === 0) { $("#busy").classList.remove("on"); setDisabled(false); }
  }
}
function setDisabled(on) {
  document.querySelectorAll("button:not(#live), select").forEach(b => { if (!liveTimer || !b.closest(".bar")) b.disabled = on; });
}

// --------------------------------------------------------------- format
const DEC = { degC: 1, "%RH": 1, "%": 1, "mm/min": 0, "L/min": 1, A: 1, "mm/s": 2, dB: 1, h: 1 };
const U = u => (u === "degC" ? "°C" : u);
const fmt = (v, unit) => (v == null ? "--" : Number(v).toFixed(DEC[unit] ?? 2));
const pct = (v, d = 1) => (v == null ? "--" : (v * 100).toFixed(d));
const hm = iso => iso.slice(11, 16);
const node = n => S.nodes.find(x => x.name === n);
const tagOf = n => (node(n) || {}).tag || n;

// --------------------------------------------------------------- render
function render() {
  $("#clock").textContent = S.now.replace("T", "  ").slice(0, 17);
  const stab = S.stability_ready ? `stability: ${S.graph_meta.n_boot} resamples` : "stability: computing";
  $("#modelinfo").textContent = `model v${S.version}  ·  ${S.window.rows.toLocaleString()} samples, 14 d window  ·  ${stab}`;
  renderPV(); renderJournal(); renderGraph(); renderVerdicts(); renderRisk(); renderLevers(); renderModel();
}

function renderPV() {
  const t = $("#pvtable"); t.innerHTML = "";
  for (const v of S.tags) {
    const span = v.hi - v.lo;
    let cls = "";
    if (v.value > v.hi + 0.25 * span || v.value < v.lo - 0.25 * span) cls = "abn-red";
    else if (v.value > v.hi || v.value < v.lo) cls = "abn-amber";
    const badges = [];
    if (v.drift) badges.push(h("span", { class: "badge " + (v.drift.kind === "machine" ? "drift" : "sensor"), title: `since ${v.drift.since}` }, v.drift.kind === "machine" ? "DRIFT" : "SENSOR?"));
    if (v.override != null) badges.push(h("span", { class: "badge ovr" }, "OVR"));
    t.append(h("tr", { class: cls },
      h("td", {}, h("span", { class: "tag" }, v.tag, ...badges), h("span", { class: "lab" }, v.label)),
      h("td", { class: "val" }, fmt(v.value, v.unit), h("span", { class: "unit" }, U(v.unit))),
      h("td", {}, spark(v.trend, v.lo, v.hi))));
  }
  faultStrip($("#faultstrip"), S.faults_24h, S.now);
  $("#faultcount").textContent = S.faults_24h.length;
}

function renderJournal() {
  const ol = $("#journal"); ol.innerHTML = "";
  for (const j of S.changelog) ol.append(h("li", { class: j.kind }, h("span", { class: "t" }, hm(j.t)), h("span", { class: "k" }, j.kind), h("span", {}, j.text)));
  $("#journalmeta").textContent = `${S.faults_window} trips in window`;
}

function renderGraph() {
  $("#graphmeta").textContent = `${S.edges.length} links · ${S.graph_meta.n_tests} conditional-independence tests · α = ${S.graph_meta.alpha} (FDR)`;
  drawGraph($("#graph"), S, fmt, msg => { $("#edgeinfo").textContent = msg || "Hover a link for its estimate, a node for its causal paths to XA-300."; },
    name => { const inp = document.querySelector(`#levers input[data-var="${name}"]`); if (inp) { inp.focus(); inp.closest(".lever").scrollIntoView({ block: "nearest" }); } });
}

const VERDICT = {
  "cause": ["cause", "cause", "moving it moves the risk"],
  "cause-sign-flip": ["flip", "sign flip", "correlates one way, acts the other"],
  "symptom": ["symptom", "symptom", "downstream of the causes; moving it does nothing"],
  "confounded": ["confounded", "confounded", "shares a cause with trips; no effect of its own"],
  "none": ["none", "none", ""],
};
function renderVerdicts() {
  const t = $("#verdicts"); t.innerHTML = "";
  t.append(h("tr", {}, h("th", {}, "Variable"), h("th", {}, "Corr. with trip in 60 min"), h("th", {}, "GBM importance"),
    h("th", {}, "Risk change, do(+10 %)"), h("th", {}, "Verdict")));
  const rows = Object.entries(S.verdicts).sort((a, b) => Math.abs(b[1].corr) - Math.abs(a[1].corr));
  const maxImp = Math.max(0.01, ...rows.map(([, v]) => v.importance));
  for (const [name, v] of rows) {
    const [cls, label, why] = VERDICT[v.verdict];
    const trap = (["symptom", "confounded"].includes(v.verdict) && Math.abs(v.corr) > 0.2) || v.verdict === "cause-sign-flip";
    const n = node(name);
    t.append(h("tr", { class: trap ? "trap" : "" },
      h("td", {}, h("span", { class: "tag" }, n.tag), " ", h("span", { class: "lab" }, n.label)),
      h("td", { class: "n" }, h("div", { style: "display:flex;gap:6px;align-items:center" }, divBar(v.corr, 1), (v.corr >= 0 ? "+" : "") + v.corr.toFixed(2))),
      h("td", { class: "n" }, h("div", { style: "display:flex;gap:6px;align-items:center" }, bar(v.importance, maxImp), v.importance.toFixed(3))),
      h("td", { class: "n" }, h("div", { style: "display:flex;gap:6px;align-items:center" }, divBar(v.effect_up10, 1, 96, 12, "#1f4e79"), (v.effect_up10 >= 0 ? "+" : "") + (v.effect_up10 * 100).toFixed(0) + " %")),
      h("td", {}, h("span", { class: "v " + cls }, label), h("div", { class: "why" }, why))));
  }
}

function renderRisk() {
  const r = S.risk;
  $("#riskval").textContent = pct(r.twin);
  $("#riskband").textContent = `${pct(r.lo, 0)}–${pct(r.hi, 0)} %`;
  $("#riskml").textContent = `${pct(r.predictor)} %`;
  $("#riskplant").textContent = `${pct(r.oracle)} %`;
  const p = $(".risk"); p.classList.toggle("amber", r.twin >= 0.2 && r.twin < 0.5); p.classList.toggle("red", r.twin >= 0.5);
  riskBar($("#riskbar"), r);
}

// ------------------------------------------------------------- what-if
function stepFor(unit) { return { "mm/min": 5, "L/min": 0.1, "%": 0.5, "%RH": 0.5, dB: 0.5 }[unit] ?? 0.1; }
function renderLevers() {
  const box = $("#levers");
  if (!box.childElementCount) {
    for (const a of S.actionable) {
      const out = h("span", { class: "v" });
      const inp = h("input", { type: "range", min: a.bounds[0], max: a.bounds[1], step: stepFor(a.unit), "data-var": a.name });
      inp.addEventListener("input", () => { touched.set(a.name, +inp.value); syncLever(a.name); });
      box.append(h("div", { class: "lever", "data-var": a.name },
        h("span", { class: "tag" }, a.tag, h("small", { title: a.lever }, a.lever)), inp, out));
    }
  }
  for (const a of S.actionable) syncLever(a.name);
}
function syncLever(name) {
  const a = S.actionable.find(x => x.name === name);
  const row = document.querySelector(`.lever[data-var="${name}"]`);
  const inp = row.querySelector("input"), out = row.querySelector(".v");
  const v = touched.has(name) ? touched.get(name) : a.value;
  if (!touched.has(name)) inp.value = v;
  out.textContent = `${fmt(v, a.unit)} ${U(a.unit)}`;
  out.classList.toggle("changed", touched.has(name));
}

async function simulate() {
  if (!touched.size) { $("#wiout").innerHTML = ""; $("#wiout").append(h("p", { class: "hint" }, "Move a lever first.")); return; }
  const moves = Object.fromEntries(touched);
  const w = await api("/api/whatif", { moves, verify: true });
  const box = $("#wiout"); box.innerHTML = "";
  const dTwin = w.risk - w.baseline, dML = w.predictor_after - w.predictor_before, dTrue = w.oracle_after - w.oracle_before;
  const mlWrong = Math.abs(dML - dTrue) > 0.05 && Math.abs(dML - dTrue) > Math.abs(dTwin - dTrue) + 0.03;
  box.append(h("div", { class: "cmp" },
    h("div", {}, h("span", { class: "k" }, "CAUSAL TWIN"), h("span", { class: "num" }, pct(w.risk) + " %"),
      h("div", { class: "from" }, `from ${pct(w.baseline)} · band ${pct(w.lo, 0)}–${pct(w.hi, 0)}`)),
    h("div", {}, h("span", { class: "k" }, "GBM, INPUT EDITED"), h("span", { class: "num" + (mlWrong ? " wrong" : "") }, pct(w.predictor_after) + " %"),
      h("div", { class: "from" }, `from ${pct(w.predictor_before)} · Δ ${(dML * 100).toFixed(1)}`)),
    h("div", {}, h("span", { class: "k" }, "PLANT TRUTH*"), h("span", { class: "num" }, pct(w.oracle_after) + " %"),
      h("div", { class: "from" }, `from ${pct(w.oracle_before)} · Δ ${(dTrue * 100).toFixed(1)}`))));
  const chart = svgEl("svg", { id: "wichart" });
  box.append(chart);
  trajChart(chart, w.traj.bearing_temp, "TI-205 bearing temperature", "°C");
  box.append(downstreamTable(w.downstream));
  for (const [k, paths] of Object.entries(w.paths)) {
    const txt = paths.length ? paths.map(p => `${p.path.join(" → ")}  ${Math.round(p.share * 100)} %`).join("    ") : "no causal path to XA-300";
    box.append(h("div", { class: "info", style: "border:0;padding:4px 0" }, `${tagOf(k)}: ${txt}`));
  }
  for (const u of w.unverified) box.append(unverifiedWarn(u));
}

const mn = s => String(s).replace(/^-/, "−");
function downstreamTable(rows) {
  const d = (x, unit) => x == null ? "--" : `${x >= 0 ? "+" : "−"}${Math.abs(x) < 0.005 ? "0.00" : Math.abs(x).toPrecision(2)} ${U(unit)}`;
  const t = h("table", { class: "ds" }, h("tr", {}, h("th", {}, "After 60 min"), h("th", {}, "Twin Δ"), h("th", {}, "90 % band"), h("th", {}, "Plant truth* Δ")));
  for (const r of rows) {
    const n = node(r.var), inBand = r.true == null || (r.true >= r.lo - 0.02 * Math.abs(r.lo) - 1e-3 && r.true <= r.hi + 0.02 * Math.abs(r.hi) + 1e-3);
    t.append(h("tr", { class: r.downstream ? "" : "off", title: r.downstream ? "downstream of the move in the causal graph" : "no causal path from the move: the graph says it stays put" },
      h("td", { class: "tag" }, n.tag),
      h("td", { class: "n" }, d(r.twin, n.unit)),
      h("td", { class: "n band" }, r.downstream ? `${mn(r.lo.toPrecision(2))} … ${mn(r.hi.toPrecision(2))}` : "no causal path"),
      h("td", { class: "n" + (inBand ? "" : " out") }, d(r.true, n.unit))));
  }
  return t;
}

function unverifiedWarn(u) {
  const since = u.since || (node(u.node).drift || {}).since;
  const t = u.via.map(tagOf), slopes = t.length > 1 ? t.slice(0, -1).join(", ") + " and " + t.at(-1) : t[0];
  return h("div", { class: "plan" }, h("div", { class: "warn" },
    h("span", {}, `${tagOf(u.node)} changed at ${since ? hm(since) : "--"}. This estimate uses its ${slopes} slope${u.via.length > 1 ? "s" : ""}, not re-measured since. Apply a plan first if the line must stay safe during the experiment.`),
    ...u.suggest.map(s => h("button", { onclick: () => identify(s) }, `Identify ${tagOf(s)} (8 h)`))));
}

// ------------------------------------------------------- recommendation
async function search() {
  const target = +$("#target").value;
  const r = await api("/api/recommend", { target });
  const box = $("#plans"); box.innerHTML = "";
  if (!r.plans.length) {
    box.append(h("p", { class: "hint" }, `Twin risk ${pct(r.baseline)} % is already below ${pct(target, 0)} %. No action needed.`));
    return;
  }
  if (r.summary.length) box.append(h("div", { class: "answer" }, ...r.summary.map(t => h("p", {}, t))));
  r.plans.forEach((p, i) => {
    const plan = h("div", { class: "plan" },
      h("div", { class: "ph" }, h("span", { class: "id" }, "ABC"[i]),
        h("span", { class: "eff" }, `effort ${p.effort.toFixed(1)}${p.meets_target ? "" : " · best reachable, misses target"}`),
        h("button", { onclick: () => applyPlan(p) }, "Apply to line")),
      h("div", { class: "mv" }, ...p.detail.map(d => {
        const a = S.actionable.find(x => x.name === d.var);
        return h("div", {}, h("span", { class: "tag" }, tagOf(d.var)), h("span", { class: "what" }, a.lever),
          h("span", { class: "delta" }, `${fmt(d.from, a.unit)} → ${fmt(d.to, a.unit)} ${U(a.unit)}  (${d.pct > 0 ? "+" : ""}${d.pct}%)`));
      })),
      h("div", { class: "nums" },
        h("span", {}, "twin ", h("b", {}, pct(p.risk) + " %"), ` [${pct(p.ci[0], 0)}–${pct(p.ci[1], 0)}]`),
        h("span", {}, "plant truth* ", h("b", {}, pct(p.verified) + " %")),
        h("span", {}, "from ", h("b", {}, pct(r.baseline) + " %"))),
      h("div", { class: "path" }, ...p.why.map(w => h("div", {}, h("b", {}, Math.round(w.share * 100) + " %"), w.path.join(" → ")))));
    for (const u of p.unverified) plan.append(unverifiedWarn(u).firstChild);
    box.append(plan);
  });
  if (r.no_effect.length && !r.summary.length) {
    box.append(h("div", { class: "noeffect" }, "No meaningful effect at any setting: ",
      ...r.no_effect.flatMap((n, i) => [i ? ", " : "", h("b", {}, tagOf(n))]),
      ". They correlate with trips, so a correlational model would suggest them."));
  }
  box.append(h("div", { class: "noeffect" }, `${r.levers.length} levers × grid + pair search + bisection in ${r.elapsed_s} s.`));
}

async function applyPlan(p) {
  S = await api("/api/apply", { moves: Object.fromEntries(p.detail.map(d => [d.var, d.to])) });
  touched.clear(); render();
}

async function identify(v) {
  const res = await api("/api/identify", { var: v });
  S = res.state; render();
  await search();
}

// ---------------------------------------------------------------- model
function renderModel() {
  const mt = $("#mechtable"); mt.innerHTML = "";
  mt.append(h("tr", {}, h("th", {}, "Node"), h("th", {}, "Mechanism (steady-state gain per parent)"), h("th", {}, "Holdout fit"), h("th", {}, "Residual σ"), h("th", {}, "Status")));
  for (const [name, m] of Object.entries(S.mechanisms)) {
    const n = node(name);
    const terms = S.edges.filter(e => e.target === name).map(e => `${e.gain >= 0 ? "+" : "−"}${Math.abs(e.gain).toPrecision(3)}·${tagOf(e.source)}`);
    const self = m.parents.includes(name) ? " + own dynamics" : "";
    const fit = m.score == null ? "re-levelled" : name === "fault" ? `AUC ${m.score.toFixed(3)}` : `R² ${m.score.toFixed(3)}`;
    const eq = name === "fault" ? `logit h = c ${terms.join(" ")}` : `${n.tag} = c ${terms.join(" ")}${self}`;
    mt.append(h("tr", {}, h("td", { class: "tag" }, n.tag, h("div", { class: "sub" }, n.label)), h("td", { class: "eq" }, eq),
      h("td", { class: "n" }, fit), h("td", { class: "n" }, name === "fault" ? "logistic" : `${m.sigma} ${U(n.unit)}`), h("td", {}, n.drift ? `drift · ${n.drift.state}` : "")));
  }
  const et = $("#edgetable"); et.innerHTML = "";
  et.append(h("tr", {}, ...["Link", "Lag", "Partial r", "p (FDR)", "Bootstrap stability", "Gain"].map(x => h("th", {}, x))));
  for (const e of [...S.edges].sort((a, b) => Math.abs(b.r) - Math.abs(a.r)))
    et.append(h("tr", {}, h("td", { class: "tag" }, `${tagOf(e.source)} → ${tagOf(e.target)}`), h("td", { class: "n" }, `${e.lag} min`),
      h("td", { class: "n" }, e.r.toFixed(3)), h("td", { class: "n" }, e.p < 1e-300 ? "<1e-300" : e.p.toExponential(1)),
      h("td", { class: "n" }, S.stability_ready ? `${Math.round(e.stability * 100)} %` : "computing"),
      h("td", { class: "n" }, `${e.gain.toPrecision(3)} ${e.unit.replace(/degC/g, "°C")}`)));
  const dr = $("#driftreg"); dr.innerHTML = "";
  const drifted = S.nodes.filter(n => n.drift);
  if (!drifted.length) dr.append(h("p", { class: "none" }, "No mechanism change detected in this session."));
  for (const n of drifted) {
    const d = n.drift;
    const gains = Object.entries(d.gains || {}).map(([p, g]) => `${tagOf(p)}: ${g[0]} → ${g[1]}${(d.verified || []).includes(p) ? " (verified by experiment)" : " (unverified)"}`).join("   ");
    dr.append(h("p", {}, h("b", {}, `${n.tag} ${n.label}`), ` · ${d.kind} · change at ${d.since.replace("T", " ").slice(0, 16)}, detected ${d.detected.replace("T", " ").slice(0, 16)} · bias ${d.bias} ${U(n.unit)} · ${d.state} on ${d.rows ?? 0} post-change rows`,
      h("br"), h("span", { class: "sub" }, gains)));
  }
}

async function runExperiment() {
  const v = $("#explever").value;
  const x = await api("/api/experiment", { var: v });
  S = await api("/api/state"); render();
  const box = $("#expout"); box.innerHTML = "";
  const a = S.actionable.find(q => q.name === v);
  box.append(h("p", { class: "expsum" }, `${tagOf(v)} switched ±${Math.round(x.delta * 100)} % around ${fmt(x.base, a.unit)} ${U(a.unit)} in 30-min blocks for ${x.minutes / 60} h on a copy of the line. `,
    h("b", {}, `Graph confirmed on ${x.agree}/${Object.keys(x.effects).length} sensors, contradicted on ${x.contradicted}`),
    x.unresolved ? ` (${x.unresolved} predicted effect${x.unresolved > 1 ? "s" : ""} too small to resolve in ${x.minutes / 60} h)` : "", "; ",
    h("b", {}, `twin's predicted effect inside the measured 95 % interval on ${x.consistent}/${Object.keys(x.effects).length}`), "."));
  const t = h("table", {}, h("tr", {}, ...["Sensor", "Graph says", "Measured effect (high − low blocks)", "95 % interval", "Twin predicted", ""].map(c => h("th", {}, c))));
  for (const [n, e] of Object.entries(x.effects)) {
    const nd = node(n);
    t.append(h("tr", {}, h("td", { class: "tag" }, nd.tag, h("div", { class: "sub" }, nd.label)),
      h("td", {}, e.predicted ? "downstream" : "no path", h("div", { class: "sub" }, e.graph)),
      h("td", { class: "n" }, `${e.effect >= 0 ? "+" : "−"}${Math.abs(e.effect).toPrecision(2)} ${U(nd.unit)}${e.moved ? "" : "  (n.s.)"}`),
      h("td", { class: "n" }, `${mn((e.effect - 1.96 * e.se).toPrecision(2))} … ${mn((e.effect + 1.96 * e.se).toPrecision(2))}`),
      h("td", { class: "n" }, Math.abs(e.twin) < 5e-4 ? "0" : `${e.twin >= 0 ? "+" : "−"}${Math.abs(e.twin).toPrecision(2)}`),
      h("td", { class: e.consistent ? "ok" : "bad" }, e.consistent ? "consistent" : "twin outside")));
  }
  box.append(t);
}

// ------------------------------------------------------------ evidence
async function loadBench() {
  const box = $("#bench");
  let B;
  try { B = await api("/api/benchmark"); } catch { box.innerHTML = '<p class="hint">No benchmark results yet. Run <code>python -m benchmarks.run</code>.</p>'; return; }
  box.innerHTML = "";
  const k = B.headline;
  box.append(h("section", { class: "panel wide" }, h("h2", {}, "Headline", h("span", { class: "meta" }, `${B.config.test_seeds.length} unseen plants · generated ${B.generated.slice(0, 16).replace("T", " ")}`)),
    h("div", { class: "kpis" }, ...k.map(x => h("div", { class: "kpi" }, h("div", { class: "v" }, x.value), h("div", { class: "k" }, x.label), h("div", { class: "vs" }, x.vs))))));
  for (const sec of B.sections) {
    const t = h("table");
    t.append(h("tr", {}, ...sec.columns.map(c => h("th", {}, c))));
    for (const row of sec.rows) t.append(h("tr", {}, ...row.map((c, i) => h("td", { class: i ? "n" : "tag" }, c))));
    box.append(h("section", { class: "panel wide" }, h("h2", {}, sec.title, h("span", { class: "meta" }, sec.meta || "")), t, sec.note ? h("p", { class: "bench-note" }, sec.note) : null));
  }
}

// ---------------------------------------------------------------- wiring
async function advance(minutes) { S = await api("/api/advance", { minutes }); render(); }

document.querySelectorAll("[data-adv]").forEach(b => b.addEventListener("click", () => advance(+b.dataset.adv)));
$("#live").addEventListener("click", () => {
  const b = $("#live");
  if (liveTimer) { clearInterval(liveTimer); liveTimer = null; b.classList.remove("on"); return; }
  b.classList.add("on");
  liveTimer = setInterval(() => { if (!pending) advance(15); }, 2000);
});
$("#inject").addEventListener("click", async () => { S = await api("/api/inject", { mode: $("#faultmode").value }); render(); });
$("#reset").addEventListener("click", async () => { S = await api("/api/reset", {}); render(); });
$("#recbtn").addEventListener("click", search);
$("#expbtn").addEventListener("click", runExperiment);
$("#simbtn").addEventListener("click", simulate);
$("#simreset").addEventListener("click", () => { touched.clear(); renderLevers(); $("#wiout").innerHTML = ""; });
document.querySelectorAll(".views button").forEach(b => b.addEventListener("click", () => {
  document.querySelectorAll(".views button").forEach(x => x.classList.toggle("on", x === b));
  document.querySelectorAll(".view").forEach(v => v.classList.toggle("on", v.id === b.dataset.view));
  if (b.dataset.view === "evidence") loadBench();
  if (b.dataset.view === "operate") renderGraph();
}));
window.addEventListener("resize", () => { if (S) { renderGraph(); renderRisk(); } });

(async function boot() {
  S = await api("/api/state");
  const sel = $("#faultmode");
  for (const [k, v] of Object.entries(S.fault_modes)) sel.append(h("option", { value: k, title: v }, k.replace(/_/g, " ")));
  if (S.faults_active && S.faults_active.length) sel.value = S.faults_active.at(-1);
  for (const a of S.actionable) $("#explever").append(h("option", { value: a.name }, `${a.tag} ${a.label}`));
  render();
  // deep links for kiosk screens: #model, #evidence, #search
  const hash = location.hash.slice(1);
  if (hash === "model" || hash === "evidence") document.querySelector(`.views button[data-view="${hash}"]`).click();
  if (hash === "search") search();
  if (hash === "experiment") {   // kiosk/screenshot view: the check on top
    $("#model").prepend($(".exp"));
    document.querySelector('.views button[data-view="model"]').click(); $("#explever").value = "coolant_flow"; await runExperiment();
  }
  // bootstrap stability finishes in the background; pick it up once
  if (!S.stability_ready) setTimeout(async () => { if (!pending) { S = await api("/api/state"); render(); } }, 20000);
})();

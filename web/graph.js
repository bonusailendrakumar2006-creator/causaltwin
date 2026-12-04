// Layered causal graph. Sugiyama-style: break 2-cycles (the weaker direction of a
// feedback pair is drawn as a return arc), longest-path layering, then a few
// barycentre sweeps to reduce crossings. Fixed-size SVG, no layout library.

const NS = "http://www.w3.org/2000/svg";
const NW = 122, NH = 38;

const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};

export function layout(nodes, edges, W, H) {
  const names = nodes.map(n => n.name);
  const es = edges.filter(e => e.source !== e.target).map(e => ({ ...e }));
  const key = (a, b) => a + ">" + b;
  const byKey = new Map(es.map(e => [key(e.source, e.target), e]));
  for (const e of es) {
    const rev = byKey.get(key(e.target, e.source));
    e.back = !!rev && (Math.abs(e.r) < Math.abs(rev.r) || (Math.abs(e.r) === Math.abs(rev.r) && e.source > e.target));
  }
  const fwd = es.filter(e => !e.back);
  const layer = Object.fromEntries(names.map(n => [n, 0]));
  for (let i = 0; i < names.length; i++)
    for (const e of fwd) layer[e.target] = Math.max(layer[e.target], layer[e.source] + 1);
  const maxL = Math.max(1, ...Object.values(layer));
  if ("fault" in layer) layer.fault = maxL;

  const cols = Array.from({ length: maxL + 1 }, () => []);
  names.forEach(n => cols[layer[n]].push(n));
  const pos = {};
  const place = () => cols.forEach((col, L) => {
    const gap = (H - 20) / col.length;
    col.forEach((n, i) => {
      pos[n] = { x: 12 + L * ((W - 24 - NW) / maxL), y: 10 + gap * i + (gap - NH) / 2 };
    });
  });
  place();
  const preds = n => fwd.filter(e => e.target === n).map(e => pos[e.source].y);
  const succs = n => fwd.filter(e => e.source === n).map(e => pos[e.target].y);
  const mean = a => a.reduce((s, v) => s + v, 0) / a.length;
  for (let sweep = 0; sweep < 4; sweep++) {
    for (let L = 1; L <= maxL; L++) cols[L].sort((a, b) => (mean(preds(a)) || 0) - (mean(preds(b)) || 0));
    place();
    for (let L = maxL - 1; L >= 0; L--) cols[L].sort((a, b) => (mean(succs(a)) || pos[a].y) - (mean(succs(b)) || pos[b].y));
    place();
  }
  return { pos, edges: es };
}

function pathsToTarget(edges, from, target = "fault") {
  const adj = {};
  edges.forEach(e => (adj[e.source] ||= []).push(e));
  const hot = new Set(), nodes = new Set([from]);
  const walk = (n, seen, trail) => {
    if (n === target) { trail.forEach(e => { hot.add(e); nodes.add(e.source); nodes.add(e.target); }); return; }
    for (const e of adj[n] || []) if (!seen.has(e.target)) walk(e.target, new Set([...seen, e.target]), [...trail, e]);
  };
  walk(from, new Set([from]), []);
  return { hot, nodes };
}

export function drawGraph(svg, S, fmt, onInfo, onPick) {
  // Lay out on a virtual canvas no narrower than the graph needs, then let the
  // viewBox scale it down uniformly on small screens instead of overlapping boxes.
  const cw = svg.clientWidth || 800, ch = svg.clientHeight || 400;
  const W = Math.max(cw, 840), H = ch * (W / cw);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = "";
  const nodes = S.nodes;
  const { pos, edges } = layout(nodes, S.edges, W, H);
  const reaches = new Set();
  nodes.forEach(n => { if (pathsToTarget(edges, n.name).hot.size) reaches.add(n.name); });

  const defs = el("defs", {}, svg);
  for (const [id, c] of [["ah", "#4f4f4a"], ["ahh", "#1f4e79"]]) {
    const m = el("marker", { id, viewBox: "0 0 8 8", refX: 7.5, refY: 4, markerWidth: 7, markerHeight: 7, orient: "auto-start-reverse" }, defs);
    el("path", { d: "M0,0.6 L8,4 L0,7.4 z", fill: c }, m);
  }

  const gE = el("g", {}, svg), gN = el("g", {}, svg);
  const edgeEls = [];
  for (const e of edges) {
    const a = pos[e.source], b = pos[e.target];
    let d;
    if (e.back) {
      const sx = a.x + NW * 0.35, sy = a.y + NH, tx = b.x + NW * 0.65, ty = b.y + NH;
      const drop = 34 + Math.abs(sx - tx) * 0.08;
      d = `M${sx},${sy} C${sx},${sy + drop} ${tx},${ty + drop} ${tx},${ty + 1}`;
    } else {
      const sx = a.x + NW, sy = a.y + NH / 2, tx = b.x - 1, ty = b.y + NH / 2, dx = Math.max(30, (tx - sx) * 0.5);
      d = `M${sx},${sy} C${sx + dx},${sy} ${tx - dx},${ty} ${tx},${ty}`;
    }
    const cls = ["edge", e.r < 0 ? "neg" : "pos", S.stability_ready && e.stability < 0.6 ? "weak" : ""].join(" ");
    const g = el("g", { class: cls }, gE);
    const w = (0.9 + 2.4 * Math.min(Math.abs(e.r), 1)).toFixed(2);
    const p = el("path", { d, "stroke-width": w, "marker-end": "url(#ah)" }, g);
    el("path", { d, class: "hit" }, g);
    const mid = p.getPointAtLength(p.getTotalLength() * 0.5);
    const sign = e.r < 0 ? "−" : "+";
    const lb = el("text", { class: "lbl", x: mid.x + 3, y: mid.y - 4 }, g);
    lb.textContent = sign;
    g.addEventListener("mouseenter", () => {
      g.classList.add("hot"); p.setAttribute("marker-end", "url(#ahh)");
      const st = S.stability_ready ? `${Math.round(e.stability * 100)} %` : "computing";
      onInfo(`${tag(S, e.source)} → ${tag(S, e.target)}   gain ${fmtGain(e.gain)} ${e.unit.replace("degC", "°C")}   partial r ${e.r.toFixed(3)}   lag ${e.lag} min   p(FDR) ${e.p < 1e-300 ? "<1e-300" : e.p.toExponential(1)}   stability ${st}`);
    });
    g.addEventListener("mouseleave", () => { g.classList.remove("hot"); p.setAttribute("marker-end", "url(#ah)"); onInfo(null); });
    edgeEls.push({ e, g, p });
  }

  const nodeEls = {};
  const valueOf = n => S.tags.find(t => t.name === n.name);
  for (const n of nodes) {
    const { x, y } = pos[n.name];
    const cls = ["node", n.role, n.actionable ? "act" : "", n.drift ? "drift" : "",
      n.name !== "fault" && !reaches.has(n.name) ? "muted" : "", n.role === "target" ? "target" : "",
      n.role === "target" && S.risk.twin >= 0.5 ? "alarm" : ""].join(" ");
    const g = el("g", { class: cls, transform: `translate(${x},${y})` }, gN);
    el("rect", { class: "frame", width: NW, height: NH, rx: 1 }, g);
    if (n.role === "setpoint") el("rect", { class: "sp", width: 4, height: NH }, g);
    const t1 = el("text", { class: "tg", x: 9, y: 15 }, g); t1.textContent = n.tag;
    const t2 = el("text", { class: "lb", x: 9, y: 30 }, g); t2.textContent = short(n.label);
    const v = valueOf(n);
    if (v) { const t3 = el("text", { class: "val", x: NW - 6, y: 15, "text-anchor": "end" }, g); t3.textContent = fmt(v.value, v.unit); }
    if (n.role === "target") { const t3 = el("text", { class: "val", x: NW - 6, y: 15, "text-anchor": "end" }, g); t3.textContent = (S.risk.twin * 100).toFixed(0) + " %"; }
    g.addEventListener("mouseenter", () => {
      const { hot, nodes: on } = pathsToTarget(edges, n.name);
      for (const { e, g: eg, p } of edgeEls) {
        const h = [...hot].some(x => x.source === e.source && x.target === e.target);
        eg.classList.toggle("dim", !h); eg.classList.toggle("hot", h);
        p.setAttribute("marker-end", h ? "url(#ahh)" : "url(#ah)");
      }
      for (const [name, ne] of Object.entries(nodeEls)) ne.classList.toggle("dim", !on.has(name));
      const vd = S.verdicts[n.name];
      const paths = hot.size ? "causal paths to XA-300 highlighted" : "no causal path to XA-300";
      const eff = vd ? `   do(+10 %) changes risk ${(vd.effect_up10 * 100).toFixed(1)} % (relative)   corr with trips ${vd.corr.toFixed(2)}` : "";
      onInfo(`${n.tag} ${n.label}: ${paths}${eff}`);
    });
    g.addEventListener("mouseleave", () => {
      edgeEls.forEach(({ g: eg, p }) => { eg.classList.remove("dim", "hot"); p.setAttribute("marker-end", "url(#ah)"); });
      Object.values(nodeEls).forEach(ne => ne.classList.remove("dim"));
      onInfo(null);
    });
    if (n.actionable) g.addEventListener("click", () => onPick(n.name));
    nodeEls[n.name] = g;
  }
}

const tag = (S, n) => (S.nodes.find(x => x.name === n) || {}).tag || n;
const short = s => (s.length > 21 ? s.slice(0, 20) + "…" : s);
const fmtGain = g => (Math.abs(g) >= 100 ? g.toFixed(0) : Math.abs(g) >= 1 ? g.toFixed(2) : g.toPrecision(2));

// Small SVG primitives. Every chart here is a few dozen elements; a charting
// library would be heavier than the charts.

const NS = "http://www.w3.org/2000/svg";
export const svgEl = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};

export function spark(values, lo, hi, w = 92, h = 22) {
  const s = svgEl("svg", { class: "spark", width: w, height: h, viewBox: `0 0 ${w} ${h}` });
  const vmin = Math.min(lo, ...values), vmax = Math.max(hi, ...values);
  const span = vmax - vmin || 1;
  const y = v => h - 2 - ((v - vmin) / span) * (h - 4);
  svgEl("rect", { x: 0, y: y(hi), width: w, height: Math.max(1, y(lo) - y(hi)), fill: "#dcdcd8" }, s);
  const pts = values.map((v, i) => `${(i / (values.length - 1)) * (w - 3)},${y(v).toFixed(1)}`).join(" ");
  svgEl("polyline", { points: pts, fill: "none", stroke: "#4f4f4a", "stroke-width": 1 }, s);
  const last = values[values.length - 1];
  svgEl("rect", { x: w - 4, y: y(last) - 1.5, width: 3, height: 3, fill: "#1d1d1b" }, s);
  return s;
}

// Diverging bar centred on 0, range [-m, m]
export function divBar(v, m = 1, w = 96, h = 12, color = "#4f4f4a") {
  const s = svgEl("svg", { class: "hbar", width: w, height: h });
  svgEl("line", { x1: w / 2, x2: w / 2, y1: 0, y2: h, stroke: "#adada7" }, s);
  const c = Math.max(-1, Math.min(1, v / m));
  const len = Math.abs(c) * (w / 2 - 1);
  svgEl("rect", { x: c < 0 ? w / 2 - len : w / 2, y: 2, width: Math.max(len, 0.5), height: h - 4, fill: color }, s);
  return s;
}

export function bar(v, m = 1, w = 70, h = 12) {
  const s = svgEl("svg", { class: "hbar", width: w, height: h });
  svgEl("rect", { x: 0, y: 2, width: w, height: h - 4, fill: "#dcdcd8" }, s);
  svgEl("rect", { x: 0, y: 2, width: Math.max(0.5, Math.min(1, v / m) * w), height: h - 4, fill: "#4f4f4a" }, s);
  return s;
}

export function riskBar(svg, r) {
  const W = svg.clientWidth || 380, H = 40, pad = 12, x = v => pad + v * (W - 2 * pad);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = "";
  svgEl("rect", { x: x(0), y: 12, width: x(1) - x(0), height: 10, fill: "#f2f2f0", stroke: "#adada7" }, svg);
  svgEl("rect", { x: x(0.2), y: 12, width: x(0.5) - x(0.2), height: 10, fill: "#f1dfb8" }, svg);
  svgEl("rect", { x: x(0.5), y: 12, width: x(1) - x(0.5), height: 10, fill: "#edc8c4" }, svg);
  for (const t of [0, 0.2, 0.5, 1]) {
    svgEl("line", { x1: x(t), x2: x(t), y1: 22, y2: 26, stroke: "#82827b" }, svg);
    const tx = svgEl("text", { x: x(t), y: 36, "text-anchor": t === 0 ? "start" : t === 1 ? "end" : "middle", style: "font:10px var(--mono);fill:#82827b" }, svg);
    tx.textContent = Math.round(t * 100);
  }
  svgEl("rect", { x: x(r.lo), y: 10, width: Math.max(2, x(r.hi) - x(r.lo)), height: 14, fill: "#1f4e79", opacity: 0.25 }, svg);
  svgEl("rect", { x: x(r.twin) - 1.5, y: 7, width: 3, height: 20, fill: "#1f4e79" }, svg);
  if (r.predictor != null) {
    const px = x(r.predictor);
    svgEl("path", { d: `M${px - 5},${32 - 4} L${px + 5},${32 - 4} L${px},${22.5} z`, fill: "#1d1d1b" }, svg);
  }
  if (r.oracle != null) {
    const ox = x(r.oracle);
    svgEl("path", { d: `M${ox},2 L${ox + 4.5},6.5 L${ox},11 L${ox - 4.5},6.5 z`, fill: "#f2f2f0", stroke: "#1d1d1b" }, svg);
  }
}

export function faultStrip(svg, times, now) {
  const W = svg.clientWidth || 200, H = 14;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = "";
  svgEl("line", { x1: 0, x2: W, y1: H - 1, y2: H - 1, stroke: "#adada7" }, svg);
  const end = new Date(now).getTime(), start = end - 24 * 3600e3;
  for (let h = 0; h <= 24; h += 6) svgEl("line", { x1: (h / 24) * W, x2: (h / 24) * W, y1: H - 4, y2: H, stroke: "#adada7" }, svg);
  for (const t of times) {
    const x = ((new Date(t).getTime() - start) / (end - start)) * W;
    svgEl("rect", { x: x - 0.75, y: 1, width: 1.5, height: H - 3, fill: "#c21f18" }, svg);
  }
}

export function trajChart(svg, series, label, unit) {
  const W = svg.clientWidth || 380, H = svg.clientHeight || 130, L = 38, R = 8, T = 14, B = 18;
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  svg.innerHTML = "";
  svg.classList.add("chart");
  const all = [...series.base, ...series.do];
  let lo = Math.min(...all), hi = Math.max(...all);
  const padv = (hi - lo) * 0.15 || 0.5; lo -= padv; hi += padv;
  const n = series.base.length;
  const x = i => L + (i / (n - 1)) * (W - L - R), y = v => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  for (const v of [lo + padv, (lo + hi) / 2, hi - padv]) {
    svgEl("line", { class: "ax", x1: L, x2: W - R, y1: y(v), y2: y(v), "stroke-dasharray": "2 3" }, svg);
    svgEl("text", { x: L - 4, y: y(v) + 3, "text-anchor": "end" }, svg).textContent = v.toFixed(1);
  }
  for (const m of [0, 15, 30, 45, 60]) {
    if (m >= n) continue;
    svgEl("text", { x: x(Math.min(m, n - 1)), y: H - 4, "text-anchor": "middle" }, svg).textContent = `+${m}`;
  }
  const line = (vals, cls) => svgEl("polyline", { class: cls, points: vals.map((v, i) => `${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ") }, svg);
  line(series.base, "base");
  line(series.do, "do");
  const t = svgEl("text", { x: L, y: 10 }, svg);
  t.textContent = `${label} [${unit}]   grey: no action   blue: with intervention   (min)`;
}

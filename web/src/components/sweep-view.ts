// Sweep results: one small chart per combination of the other settings, x = the first setting,
// one line per algorithm with its 95 % confidence band, plus a table with every number.
import { fmt, h, s } from "../dom";
import { better } from "./results";
import { hideTip, niceTicks, showTip } from "./charts";

const MAX_SERIES = 6;      // validated categorical slots (--series-1..6), never cycled
const color = (i: number) => `var(--series-${i + 1})`;

export const SWEEP_METRICS: [string, string, string][] = [
  ["score", "Score (0–100)", ""], ["wait_avg", "Waiting time, average", "s"], ["wait_p95", "Waiting time, 95th pct", "s"],
  ["ttd_avg", "Time to destination", "s"], ["energy_m_per_passenger", "Distance per passenger", "m"],
];

export interface SweepRow {
  values: unknown[];
  label: string;
  algorithm: string;
  score: any;
  [metric: string]: any;
}

/** Same rows as the engine's sweep_table (used before any re-scoring). */
export function sweepRows(sw: any): SweepRow[] {
  return sw.points.flatMap((pt: any) => pt.batches.map((b: any) => ({
    values: pt.values, label: pt.label, algorithm: b.algorithm, algorithm_hash: b.algorithm_hash, score: b.score,
    wait_avg: b.metrics.wait_avg, wait_p95: b.metrics.wait_p95, ttd_avg: b.metrics.ttd_avg,
    energy_m_per_passenger: b.metrics.energy_m_per_passenger, run_id: b.run_id,
  })));
}

const show = (v: unknown) => String(v);
const unitOf = (metric: string) => SWEEP_METRICS.find(([k]) => k === metric)?.[2] ?? "";
const withUnit = (v: number | null | undefined, metric: string) =>
  v === null || v === undefined ? "–" : `${fmt(v, 1)}${unitOf(metric) ? ` ${unitOf(metric)}` : ""}`;

function panel(rows: SweepRow[], xs: unknown[], algos: string[], metric: string, domain: [number, number], title: string, xLabel: string) {
  const W = 520, H = 230, L = 44, R = 96, T = 10, B = 34;
  const numeric = xs.every((x) => typeof x === "number");
  const xi = (k: number) => {
    if (numeric && xs.length > 1) {
      const lo = Math.min(...(xs as number[])), hi = Math.max(...(xs as number[]));
      return L + (W - L - R) * (((xs[k] as number) - lo) / (hi - lo || 1));
    }
    return L + (W - L - R) * (xs.length > 1 ? k / (xs.length - 1) : 0.5);
  };
  const [lo, hi] = domain;
  const y = (v: number) => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": `${title}: ${metric} by ${xLabel}` });
  for (const t of niceTicks(lo, hi, 4)) {
    svg.append(s("line", { class: "gridline", x1: L, x2: W - R, y1: y(t), y2: y(t) }),
      s("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end" }, fmt(t, 0)));
  }
  svg.append(s("line", { class: "axis", x1: L, x2: W - R, y1: H - B, y2: H - B }));
  xs.forEach((x, k) => svg.append(s("text", { x: xi(k), y: H - B + 15, "text-anchor": "middle" }, show(x))));
  svg.append(s("text", { x: (L + W - R) / 2, y: H - 4, "text-anchor": "middle", style: "fill:var(--text-2)" }, xLabel));

  const at = (algo: string, k: number) => rows.find((r) => r.algorithm === algo && r.values[0] === xs[k]);
  const ends: { y: number; name: string; i: number }[] = [];
  algos.forEach((algo, i) => {
    const pts = xs.map((_, k) => ({ k, st: at(algo, k)?.[metric] })).filter((p) => p.st && p.st.mean !== null);
    if (!pts.length) return;
    const band = pts.filter((p) => p.st.ci_low !== null && p.st.ci_high !== null);
    if (band.length > 1) {
      const d = band.map((p, j) => `${j ? "L" : "M"}${xi(p.k)},${y(p.st.ci_high)}`).join("") +
        band.slice().reverse().map((p) => `L${xi(p.k)},${y(p.st.ci_low)}`).join("") + "Z";
      svg.append(s("path", { d, fill: color(i), opacity: 0.14 }));
    }
    svg.append(s("path", { d: pts.map((p, j) => `${j ? "L" : "M"}${xi(p.k)},${y(p.st.mean)}`).join(""), fill: "none",
      stroke: color(i), "stroke-width": 2, "stroke-linejoin": "round", "stroke-linecap": "round" }));
    for (const p of pts) svg.append(s("circle", { cx: xi(p.k), cy: y(p.st.mean), r: 4, fill: color(i), stroke: "var(--surface)", "stroke-width": 2 }));
    const last = pts[pts.length - 1];
    ends.push({ y: y(last.st.mean), name: algo, i });
  });
  // direct labels at the right end (only for a few lines), nudged apart so they don't overlap
  if (algos.length > 1 && algos.length <= 4) {
    ends.sort((a, b) => a.y - b.y);
    for (let j = 1; j < ends.length; j++) ends[j].y = Math.max(ends[j].y, ends[j - 1].y + 13);
    for (const e of ends) svg.append(s("text", { x: W - R + 8, y: e.y + 4, style: "fill:var(--text)" }, e.name));
  }
  // hover: snap to the nearest x, list every algorithm there
  const cross = s("line", { class: "crosshair", y1: T, y2: H - B, visibility: "hidden" });
  svg.append(cross);
  const hit = s("rect", { class: "hit", x: L - 10, y: T, width: W - L - R + 20, height: H - T - B, style: "cursor:crosshair" });
  hit.addEventListener("pointermove", (ev) => {
    const box = svg.getBoundingClientRect();
    const px = ((ev as PointerEvent).clientX - box.left) * (W / box.width);
    let k = 0;
    xs.forEach((_, j) => { if (Math.abs(xi(j) - px) < Math.abs(xi(k) - px)) k = j; });
    cross.setAttribute("x1", String(xi(k)));
    cross.setAttribute("x2", String(xi(k)));
    cross.setAttribute("visibility", "visible");
    const pt = rows.find((r) => r.values[0] === xs[k]);
    showTip(ev as PointerEvent, [pt?.label ?? `${xLabel} = ${show(xs[k])}`, ...algos.map((algo, i) => {
      const st = at(algo, k)?.[metric];
      return h("div", null, h("span", { class: "sw", style: `background:${color(i)}` }), `${algo}: ${withUnit(st?.mean, metric)}`,
        st?.ci_low !== null && st?.ci_low !== undefined ? ` (95% CI ${fmt(st.ci_low, 1)}–${fmt(st.ci_high, 1)})` : "");
    })]);
  });
  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); hideTip(); });
  svg.append(hit);
  return h("div", null, title ? h("h4", null, title) : null, svg);
}

export function sweepChart(sw: any, rows: SweepRow[], metric: string) {
  const vary: any[] = sw.vary;
  const algos: string[] = sw.algorithms.slice(0, MAX_SERIES);
  const xs: unknown[] = vary[0].values;
  // one panel per combination of the other settings
  const groups = new Map<string, SweepRow[]>();
  for (const r of rows) {
    const key = r.values.slice(1).map((v, j) => `${vary[j + 1].label} = ${show(v)}`).join(", ");
    groups.set(key, [...(groups.get(key) ?? []), r]);
  }
  const vals = rows.flatMap((r) => { const st = r[metric]; return st && st.mean !== null ? [st.mean, st.ci_low ?? st.mean, st.ci_high ?? st.mean] : []; });
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (metric === "score") { lo = Math.min(lo, Math.max(0, lo - 5)); hi = Math.min(100, hi + 5); }
  else { lo = Math.max(0, lo - (hi - lo) * 0.1); hi += (hi - lo) * 0.1; }
  const ticks = niceTicks(lo, hi, 4);
  const domain: [number, number] = [Math.min(lo, ticks[0]), Math.max(hi, ticks[ticks.length - 1])];
  const label = SWEEP_METRICS.find(([k]) => k === metric)?.[1] ?? metric;
  return h("div", null,
    h("div", { class: "small muted" }, `${label}${metric === "score" ? " · higher is better" : ` · ${better(metric)}`} · shaded: 95% confidence interval`),
    algos.length > 1 ? h("div", { class: "legend", role: "list" }, algos.map((a, i) =>
      h("span", { class: "key", role: "listitem" }, h("span", { class: "sw", style: `background:${color(i)}` }), a))) : null,
    sw.algorithms.length > MAX_SERIES ? h("p", { class: "small muted" }, `The chart shows the first ${MAX_SERIES} algorithms; the table has all of them.`) : null,
    h("div", { class: groups.size > 1 ? "multiples" : "multiples one" },
      [...groups.entries()].map(([title, rs]) => panel(rs, xs, algos, metric, domain, title, vary[0].label))));
}

export function sweepTable(sw: any, rows: SweepRow[], metric: string) {
  const vary: any[] = sw.vary;
  const algos: string[] = sw.algorithms;
  const byPoint = new Map<string, SweepRow[]>();
  for (const r of rows) byPoint.set(r.label, [...(byPoint.get(r.label) ?? []), r]);
  const cell = (st: any) => st && st.mean !== null
    ? [withUnit(st.mean, metric), st.ci_low !== null ? h("div", { class: "small muted" }, `${fmt(st.ci_low, 1)}–${fmt(st.ci_high, 1)}`) : null] : "–";
  return h("div", { class: "table-wrap" }, h("table", null,
    h("thead", null, h("tr", null, vary.map((v) => h("th", null, v.label)), algos.map((a) => h("th", { class: "num" }, a)))),
    h("tbody", null, [...byPoint.values()].map((rs) => h("tr", null,
      rs[0].values.map((v) => h("td", { class: "mono" }, show(v))),
      algos.map((a) => h("td", { class: "num" }, cell(rs.find((r) => r.algorithm === a)?.[metric]))))))));
}

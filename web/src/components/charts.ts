// Small SVG charts. Single series in --series-1; identity is carried by direct labels, not color.
import { fmt, h, s } from "../dom";

let tip: HTMLElement | null = null;
export function showTip(ev: PointerEvent | MouseEvent, lines: (string | Node)[]) {
  tip ??= document.body.appendChild(h("div", { class: "tooltip", role: "status" }));
  tip.replaceChildren(...lines.map((l, i) => h("div", { style: i ? "" : "font-weight:600" }, l)));
  const x = Math.min(ev.clientX + 12, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = `${x}px`;
  tip.style.top = `${ev.clientY + 14}px`;
  tip.style.display = "block";
}
export function hideTip() {
  if (tip) tip.style.display = "none";
}

export function niceTicks(lo: number, hi: number, count = 5): number[] {
  const span = hi - lo || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((x) => x >= raw)!;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(Math.round(v * 1e6) / 1e6 || 0);
  return out;
}

/** Vertical bars, one per replication, with a dashed mean line. */
export function replicationBars(values: number[], opts: { mean?: number | null; label: string; tooltip: (i: number) => string[];
  domain?: [number, number]; onClick?: (i: number) => void }) {
  const W = 760, H = 220, L = 40, R = 12, T = 12, B = 26;
  const lo = Math.min(opts.domain?.[0] ?? 0, ...values), hi = Math.max(opts.domain?.[1] ?? 1, ...values);
  const y = (v: number) => T + (H - T - B) * (1 - (v - lo) / (hi - lo || 1));
  const n = values.length;
  const slot = (W - L - R) / Math.max(1, n);
  const gap = Math.min(2, slot * 0.2);
  const bw = Math.max(1, slot - gap);
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": opts.label });
  for (const t of niceTicks(lo, hi)) {
    svg.append(s("line", { class: "gridline", x1: L, x2: W - R, y1: y(t), y2: y(t) }),
      s("text", { x: L - 6, y: y(t) + 4, "text-anchor": "end" }, fmt(t, 0)));
  }
  const base = y(Math.max(lo, Math.min(0, hi)));
  values.forEach((v, i) => {
    const x = L + i * slot + gap / 2;
    const top = Math.min(y(v), base), height = Math.max(1, Math.abs(base - y(v)));
    const r = Math.min(4, bw / 2, height / 2);
    // rounded at the data end, square at the baseline
    const d = v >= 0
      ? `M${x},${base} V${top + r} Q${x},${top} ${x + r},${top} H${x + bw - r} Q${x + bw},${top} ${x + bw},${top + r} V${base} Z`
      : `M${x},${base} V${top + height - r} Q${x},${top + height} ${x + r},${top + height} H${x + bw - r} Q${x + bw},${top + height} ${x + bw},${top + height - r} V${base} Z`;
    svg.append(s("path", { class: "bar", d }));
    const hit = s("rect", { class: "hit", x: L + i * slot, y: T, width: slot, height: H - T - B });
    hit.addEventListener("pointermove", (ev) => showTip(ev as PointerEvent, opts.tooltip(i)));
    hit.addEventListener("pointerleave", hideTip);
    if (opts.onClick) hit.addEventListener("click", () => opts.onClick!(i));
    svg.append(hit);
  });
  svg.append(s("line", { class: "axis", x1: L, x2: W - R, y1: base, y2: base }));
  if (opts.mean !== null && opts.mean !== undefined) {
    svg.append(s("line", { x1: L, x2: W - R, y1: y(opts.mean), y2: y(opts.mean), stroke: "var(--text-2)", "stroke-dasharray": "4 3", "stroke-width": 1 }),
      s("text", { x: W - R, y: y(opts.mean) - 5, "text-anchor": "end", style: "fill:var(--text)" }, `mean ${fmt(opts.mean, 1)}`));
  }
  const step = Math.max(1, Math.ceil(n / 12));
  for (let i = 0; i < n; i += step) {
    svg.append(s("text", { x: L + i * slot + slot / 2, y: H - 8, "text-anchor": "middle" }, String(i)));
  }
  return svg;
}

/** One row per item: dot at the mean, line across the 95 % confidence interval, label on the left. */
export function intervalChart(rows: { label: string; mean: number; lo: number | null; hi: number | null; note?: string }[], title: string,
                              axisLabel?: string) {
  const W = 760, rowH = 34, L = 190, R = 60, T = 8, B = 26;
  const H = T + B + rows.length * rowH;
  const vals = rows.flatMap((r) => [r.mean, r.lo ?? r.mean, r.hi ?? r.mean]);
  const lo = Math.min(0, ...vals), hi = Math.max(100, ...vals);
  const x = (v: number) => L + (W - L - R) * ((v - lo) / (hi - lo || 1));
  const svg = s("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": title });
  for (const t of niceTicks(lo, hi)) {
    svg.append(s("line", { class: "gridline", x1: x(t), x2: x(t), y1: T, y2: H - B }),
      s("text", { x: x(t), y: H - 8, "text-anchor": "middle" }, fmt(t, 0)));
  }
  if (axisLabel) svg.append(s("text", { x: L - 10, y: H - 8, "text-anchor": "end", style: "fill:var(--text-2);font-style:italic" }, axisLabel));
  rows.forEach((r, i) => {
    const cy = T + i * rowH + rowH / 2;
    svg.append(s("text", { x: L - 10, y: cy + 4, "text-anchor": "end", style: "fill:var(--text);font-size:12px" }, r.label));
    if (r.lo !== null && r.hi !== null) svg.append(s("line", { class: "ci", x1: x(r.lo), x2: x(r.hi), y1: cy, y2: cy, "stroke-linecap": "round" }));
    svg.append(s("circle", { class: "mean", cx: x(r.mean), cy, r: 6 }),
      s("text", { x: x(r.hi ?? r.mean) + 10, y: cy + 4, style: "fill:var(--text)" }, fmt(r.mean, 1)));
    const hit = s("rect", { class: "hit", x: 0, y: cy - rowH / 2, width: W, height: rowH });
    hit.addEventListener("pointermove", (ev) => showTip(ev as PointerEvent, [r.label,
      `score ${fmt(r.mean, 1)}${r.lo !== null ? ` (95% CI ${fmt(r.lo, 1)}–${fmt(r.hi, 1)})` : ""}`, ...(r.note ? [r.note] : [])]));
    hit.addEventListener("pointerleave", hideTip);
    svg.append(hit);
  });
  return svg;
}

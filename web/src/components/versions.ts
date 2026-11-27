// Version history panel with a line diff (LCS) between any version and the editor's text.
import { h } from "../dom";
import { Version } from "../storage/repo";

export type DiffLine = { op: " " | "+" | "-"; text: string };

export function lineDiff(a: string, b: string): DiffLine[] | null {
  const A = a.split("\n"), B = b.split("\n");
  if (A.length * B.length > 4_000_000) return null;          // too big for a simple diff
  const n = A.length, m = B.length;
  const L = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
  for (let i = n - 1; i >= 0; i--)
    for (let j = m - 1; j >= 0; j--)
      L[i][j] = A[i] === B[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (A[i] === B[j]) { out.push({ op: " ", text: A[i] }); i++; j++; }
    else if (L[i + 1][j] >= L[i][j + 1]) out.push({ op: "-", text: A[i++] });
    else out.push({ op: "+", text: B[j++] });
  }
  while (i < n) out.push({ op: "-", text: A[i++] });
  while (j < m) out.push({ op: "+", text: B[j++] });
  return out;
}

function diffView(a: string, b: string) {
  const d = lineDiff(a, b);
  if (!d) return h("p", { class: "muted small" }, "Too large to compare here.");
  const changed = d.filter((x) => x.op !== " ").length;
  if (!changed) return h("p", { class: "muted small" }, "No differences.");
  // show changed lines with 2 lines of context
  const keep = new Set<number>();
  d.forEach((x, i) => { if (x.op !== " ") for (let k = i - 2; k <= i + 2; k++) keep.add(k); });
  const rows: HTMLElement[] = [];
  d.forEach((x, i) => {
    if (!keep.has(i)) {
      if (keep.has(i - 1)) rows.push(h("div", { class: "diff-gap" }, "⋯"));
      return;
    }
    rows.push(h("div", { class: `diff-line ${x.op === "+" ? "add" : x.op === "-" ? "del" : ""}` }, `${x.op} ${x.text}`));
  });
  return h("div", { class: "diff" }, h("div", { class: "small muted", style: "margin-bottom:4px" }, `${changed} changed line(s)`), rows);
}

export function versionsPanel(versions: Version[], current: () => string, onRestore: (text: string, v: Version) => void) {
  const box = h("div");
  const out = h("div");
  if (!versions.length) return h("p", { class: "small muted" }, "Library items have no history here: saving makes your own copy (version 1).");
  const rows = [...versions].reverse().map((v, i) => h("tr", null,
    h("td", { class: "mono" }, `v${v.n}`),
    h("td", { class: "small" }, new Date(v.created).toLocaleString()),
    h("td", { class: "small" }, v.note ?? (i === 0 ? "latest" : "")),
    h("td", { class: "mono small muted", title: v.hash }, `#${v.hash.slice(0, 8)}`),
    h("td", { class: "num" },
      h("button", { class: "small", on: { click: () => out.replaceChildren(h("h3", null, `v${v.n} → editor`), diffView(v.text, current())) } }, "Compare with editor"),
      i > 0 ? h("button", { class: "small", on: { click: () => onRestore(v.text, v) } }, "Restore") : null)));
  box.append(h("div", { class: "table-wrap" }, h("table", null,
    h("thead", null, h("tr", null, h("th", null, "Version"), h("th", null, "Saved"), h("th", null, "Note"), h("th", null, "Hash"), h("th"))),
    h("tbody", null, rows))), out);
  return box;
}

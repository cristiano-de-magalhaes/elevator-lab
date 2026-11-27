import { h } from "../dom";
import { batchView, comparisonView, downloadResult } from "../components/results";
import { get } from "../storage/repo";

export async function renderResult(root: HTMLElement, id: string) {
  const item = await get(id);
  if (!item || item.kind !== "result") throw new Error("Result not found");
  const d = item.data;
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), " / Result · ",
        new Date(item.updated).toLocaleString()),
      h("h1", null, item.name)),
    h("div", { class: "row" },
      h("button", { on: { click: () => downloadResult(item.name, d) } }, "Download JSON"),
      h("a", { class: "btn", href: `#/run?building=${encodeURIComponent(d.building_id ?? "")}&scenario=${encodeURIComponent(d.scenario_id ?? "")}&algorithm=${encodeURIComponent(d.algorithm_ids?.[0] ?? "")}` }, "Run again")));
  if (d.type === "comparison") {
    root.replaceChildren(head,
      h("section", { class: "card" }, h("h2", null, "Ranking"), comparisonView(d.comparison, d.batches)),
      ...d.batches.map((b: any) => h("section", { class: "card" }, h("details", null,
        h("summary", null, h("b", null, b.algorithm), ` · score ${b.score.mean?.toFixed(1)}`),
        h("div", { style: "margin-top:12px" }, batchView(b))))));
  } else {
    root.replaceChildren(head, h("section", { class: "card" }, batchView(d.batch)));
  }
}

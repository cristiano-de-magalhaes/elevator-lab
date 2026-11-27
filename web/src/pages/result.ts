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
  const replayFor = (algorithmId: string | undefined, b: any) => (replication: number) => {
    const q = new URLSearchParams({ building: d.building_id ?? "", scenario: d.scenario_id ?? "", algorithm: algorithmId ?? "",
      replication: String(replication), seed: String(b.seed), bh: (b.building_hash ?? "").slice(0, 12), ah: (b.algorithm_hash ?? "").slice(0, 12) });
    return `#/live?${q}`;
  };
  const clockOf = (tick: number) => {
    const s = Math.round((d.window_start ?? 0) + tick * (d.tick_s ?? 0.25));
    return `${String(Math.floor(s / 3600) % 24).padStart(2, "0")}:${String(Math.floor(s % 3600 / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
  };
  if (d.type === "live") {
    const ivs: any[] = d.interventions ?? [];
    root.replaceChildren(head,
      h("section", { class: "card" },
        h("div", { class: "row spread" }, h("h2", null, `One day (day ${d.replication}) watched live`),
          h("a", { class: "btn primary", href: `#/live?result=${encodeURIComponent(item.id)}` }, "Replay with interventions")),
        ivs.length ? h("div", { style: "margin-bottom:12px" }, h("h3", null, `${ivs.length} intervention(s)`),
          h("ul", { class: "small", style: "margin:0;padding-left:18px" }, ivs.map((iv) => h("li", null,
            `${clockOf(iv.tick)} · `,
            iv.kind === "call_mode" ? `wing ${iv.wing} → ${iv.mode}` : iv.kind === "crowd" ? `crowd of ${iv.n} at floor ${iv.origin}` : `${iv.car} ${iv.kind === "car_out" ? "taken out of service" : "returned to service"}`)))) : null,
        batchView(d.batch)));
    return;
  }
  if (d.type === "comparison") {
    root.replaceChildren(head,
      h("section", { class: "card" }, h("h2", null, "Ranking"), comparisonView(d.comparison, d.batches)),
      ...d.batches.map((b: any, k: number) => h("section", { class: "card" }, h("details", null,
        h("summary", null, h("b", null, b.algorithm), ` · score ${b.score.mean?.toFixed(1)}`),
        h("div", { style: "margin-top:12px" }, batchView(b, { replay: replayFor(d.algorithm_ids?.[k], b) }))))));
  } else {
    root.replaceChildren(head, h("section", { class: "card" }, batchView(d.batch, { replay: replayFor(d.algorithm_ids?.[0], d.batch) })));
  }
}

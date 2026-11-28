import { fmt, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { batchView, comparisonView, downloadResult } from "../components/results";
import { sourceTag } from "../components/tags";
import { hideTip } from "../components/charts";
import { SWEEP_METRICS, sweepChart, sweepRows, sweepTable } from "../components/sweep-view";
import { get, list } from "../storage/repo";

export async function renderResult(root: HTMLElement, id: string) {
  const item = await get(id);
  if (!item || item.kind !== "result") throw new Error("Result not found");
  const d = item.data;
  const head = h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), " / Result · ",
        item.library
          ? [d.published_by ? `published by ${d.published_by}` : "published", item.updated ? ` · ${new Date(item.updated).toLocaleDateString()}` : "",
             d.ran_on === "github-actions" ? " · run by GitHub Actions (CPython)" : d.ran_on === "cli" ? " · run with the CLI" : " · run in a browser",
             " · ", h("code", null, item.file ?? "")]
          : new Date(item.updated).toLocaleString(),
        h("span", { style: "margin-left:8px" }, sourceTag(item))),
      h("h1", null, item.name)),
    h("div", { class: "row" },
      h("button", { on: { click: () => downloadResult(item.name, d) } }, "Download JSON"),
      !item.library ? h("a", { class: "btn", href: `#/share?id=${encodeURIComponent(item.id)}` }, "Share") : null,
      d.type === "sweep" ? h("a", { class: "btn", href: `#/sweep?building=${encodeURIComponent(d.building_id ?? "")}&scenario=${encodeURIComponent(d.scenario_id ?? "")}&algorithm=${encodeURIComponent(d.algorithm_ids?.[0] ?? "")}` }, "New sweep") :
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
  const scores = await list("score");
  if (d.type === "sweep") {
    const sw = d.sweep;
    let rows = sweepRows(sw);
    let metric = "score";
    const scoreSel = h("select", { "aria-label": "Score profile" }, scores.map((p) =>
      h("option", { value: p.id, selected: p.library && p.id === `lib:score:${sw.score_profile}` }, `${p.name}${p.library ? "" : " (mine)"}`)));
    const metricSel = h("select", { "aria-label": "Show" }, SWEEP_METRICS.map(([k, label]) => h("option", { value: k }, label)));
    const chartBox = h("div"), tableBox = h("div");
    const draw = () => {
      hideTip();
      chartBox.replaceChildren(sweepChart(sw, rows, metric));
      tableBox.replaceChildren(sweepTable(sw, rows, metric));
    };
    metricSel.addEventListener("change", () => { metric = metricSel.value; draw(); });
    scoreSel.addEventListener("change", async () => {
      const sp = await get(scoreSel.value);
      const spec = sp?.library ? sp.id.replace("lib:score:", "") : sp?.text;
      try {
        rows = (await editorEngine().call("sweep_table", JSON.stringify(sw), spec)).rows;
        draw();
      } catch (e: any) {
        chartBox.prepend(h("div", { class: "msg error" }, icon("error"), e.message));
      }
    });
    const nDays = sw.points.length * sw.algorithms.length * sw.replications;
    root.replaceChildren(head,
      h("div", { class: "row", style: "margin-bottom:12px;flex-wrap:wrap" }, h("label", { class: "row small" }, "Show", metricSel),
        h("label", { class: "row small" }, "Score with", scoreSel),
        h("span", { class: "small muted" }, "(re-scores the stored days; nothing is re-simulated)")),
      h("section", { class: "card" },
        h("h2", null, sw.algorithms.length === 1 ? `${sw.algorithms[0]} · ${sw.vary.map((v: any) => v.label).join(" × ")}` : `Sweep: ${sw.vary.map((v: any) => v.label).join(" × ")}`),
        h("p", { class: "small muted" }, `${sw.building} · ${sw.scenario} · ${sw.points.length} points × ${sw.algorithms.length} algorithm(s) × ${sw.replications} days = `,
          `${nDays.toLocaleString()} simulated days · seed ${sw.seed} · ${fmt(sw.wall_time_s, 0)} s`),
        h("ul", { class: "small muted", style: "margin:0 0 10px;padding-left:18px" }, sw.vary.map((v: any) =>
          h("li", null, h("b", null, v.label), ": ", h("code", null, v.set), ` = ${v.values.join(", ")}`))),
        chartBox),
      h("section", { class: "card" }, h("h2", null, "All points"), tableBox));
    draw();
    return;
  }
  // re-score with any score profile (nothing is re-simulated: every day's raw metrics are stored)
  const current = (d.type === "comparison" ? d.batches[0] : d.batch).score_profile;
  const scoreSel = h("select", { "aria-label": "Score profile" }, scores.map((s) =>
    h("option", { value: s.id, selected: s.library && s.id === `lib:score:${current}` }, `${s.name}${s.library ? "" : " (mine)"}`)));
  const body = h("div");
  const leaderboardLink = (b: any) => b.benchmark_id ? h("a", { class: "btn", href: `#/leaderboard/${b.benchmark_id}` }, "Leaderboard") : null;
  const draw = (batches: any[], comparison?: any) => {
    if (d.type === "comparison") {
      body.replaceChildren(
        h("section", { class: "card" }, h("h2", null, "Ranking"), comparisonView(comparison, batches)),
        ...batches.map((b: any, k: number) => h("section", { class: "card" }, h("details", null,
          h("summary", null, h("b", null, b.algorithm), ` · score ${b.score.mean?.toFixed(1)}`),
          h("div", { style: "margin-top:12px" }, batchView(b, { replay: replayFor(d.algorithm_ids?.[k], b) }))))));
    } else {
      body.replaceChildren(h("section", { class: "card" }, batchView(batches[0], { replay: replayFor(d.algorithm_ids?.[0], batches[0]) })));
    }
  };
  scoreSel.addEventListener("change", async () => {
    const sp = await get(scoreSel.value);
    const spec = sp?.library ? sp.id.replace("lib:score:", "") : sp?.text;
    try {
      const originals: any[] = d.type === "comparison" ? d.batches : [d.batch];
      const rescored = await Promise.all(originals.map(async (b) => (await editorEngine().call("rescore", JSON.stringify(b), spec)).batch));
      const cmp = d.type === "comparison" ? (await editorEngine().call("compare_batches", JSON.stringify(rescored))).comparison : undefined;
      draw(rescored, cmp);
    } catch (e: any) {
      body.prepend(h("div", { class: "msg error" }, icon("error"), e.message));
    }
  });
  const first = d.type === "comparison" ? d.batches[0] : d.batch;
  root.replaceChildren(head,
    h("div", { class: "row", style: "margin-bottom:12px" }, h("label", { class: "row small" }, "Score with", scoreSel),
      h("span", { class: "small muted" }, "(re-scores the stored days; nothing is re-simulated)"), leaderboardLink(first)),
    body);
  draw(d.type === "comparison" ? d.batches : [d.batch], d.comparison);
}

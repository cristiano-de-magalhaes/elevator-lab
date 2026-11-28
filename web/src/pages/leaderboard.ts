// Leaderboards: every saved batch with the same benchmark id (same building, day-shaping scenario
// settings, usage profiles, seed and engine) simulated the same days, so its algorithms can be
// ranked day by day. Re-scored with any score profile on the fly.
import { intervalChart } from "../components/charts";
import { scoreExplainer } from "../components/results";
import { sourceTag } from "../components/tags";
import { fill, fmt, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { get, hashLabels, list, sourceOf } from "../storage/repo";

type Source = ReturnType<typeof sourceOf>;
interface Entry { batch: any; buildingId?: string; scenarioId?: string; algorithmId?: string; saved: number; source: Source }

async function collect(): Promise<{ byBenchmark: Map<string, Entry[]>; older: number }> {
  const byBenchmark = new Map<string, Entry[]>();
  let older = 0;
  for (const it of await list("result")) {
    const d = it.data;
    const batches: any[] = d?.type === "batch" ? [d.batch] : d?.type === "comparison" ? d.batches : [];
    batches.forEach((b, k) => {
      if (!b?.benchmark_id) { older++; return; }
      const arr = byBenchmark.get(b.benchmark_id) ?? [];
      arr.push({ batch: b, buildingId: d.building_id, scenarioId: d.scenario_id, algorithmId: d.algorithm_ids?.[d.type === "batch" ? 0 : k],
                 saved: it.updated, source: sourceOf(it) });
      byBenchmark.set(b.benchmark_id, arr);
    });
  }
  return { byBenchmark, older };
}

export async function renderLeaderboard(root: HTMLElement, id: string, params: URLSearchParams) {
  const { byBenchmark, older } = await collect();
  if (id) return renderBoard(root, id, byBenchmark.get(id) ?? [], params);
  const cards = [...byBenchmark.entries()]
    .sort((a, b) => Math.max(...b[1].map((e) => e.saved)) - Math.max(...a[1].map((e) => e.saved)))
    .map(([bid, entries]) => {
      const b = entries[0].batch;
      const algos = new Set(entries.map((e) => e.batch.algorithm_hash)).size;
      const days = Math.max(...entries.map((e) => e.batch.replications));
      const has = (src: Source) => entries.some((e) => e.source === src);
      return h("a", { class: "card board-card", href: `#/leaderboard/${bid}` },
        h("div", { class: "small muted" }, `benchmark ${bid}`),
        h("h2", null, b.scenario),
        h("p", { class: "muted small" }, `${b.building} · seed ${b.seed} · engine ${b.engine_version}`),
        h("div", { class: "row" }, h("span", { class: "tag mine" }, `${algos} algorithm version${algos > 1 ? "s" : ""}`),
          h("span", { class: "tag" }, `up to ${days} days`), (["official", "shared", "mine"] as Source[]).filter(has).map((src) => sourceTag(src))));
    });
  fill(root,
    h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h1", null, "Leaderboards"),
      h("p", { class: "muted" }, "One board per named scenario on a building (with its seed): every algorithm version run on it, ",
        "ranked on the same simulated days. Boards mix your own results (", sourceTag("mine"), ") with ones published in the repository: ",
        sourceTag("official"), " benchmark runs by GitHub Actions and ", sourceTag("shared"), " results people published. ",
        "Run more algorithms from the Run page, or ", h("a", { href: "#/share" }, "share yours"), "."))),
    cards.length ? h("div", { class: "grid2" }, cards)
      : h("section", { class: "card" }, h("p", { class: "empty" }, "No results yet. "), h("a", { class: "btn primary", href: "#/run" }, "Run a simulation")),
    older ? h("p", { class: "small muted" }, `${older} older result(s) from before engine 0.5 have no benchmark id and aren't shown: re-run them.`) : null,
  );
}

async function renderBoard(root: HTMLElement, bid: string, entries: Entry[], params: URLSearchParams) {
  if (!entries.length) throw new Error("No saved results for this benchmark");
  const first = entries[0];
  const scores = await list("score");
  const counts = new Map<string, number>();
  for (const e of entries) counts.set(e.batch.score_profile, (counts.get(e.batch.score_profile) ?? 0) + 1);
  const usual = [...counts.entries()].sort((a, b) => b[1] - a[1])[0][0];
  const pick = params.get("score") ?? scores.find((s) => s.library && s.id === `lib:score:${usual}`)?.id ?? "lib:score:comfort_first";
  const scoreSel = h("select", { "aria-label": "Score profile" }, scores.map((s) => h("option", { value: s.id, selected: s.id === pick }, `${s.name}${s.library ? "" : " (mine)"}`)));
  const body = h("div", null, h("p", { class: "muted" }, "Ranking…"));
  const labels = await hashLabels("algorithm");
  const ids = new Map<string, string | undefined>();
  const sources = new Map<string, Set<Source>>();
  for (const e of entries) {
    if (!ids.get(e.batch.algorithm_hash) || e.source !== "mine") ids.set(e.batch.algorithm_hash, e.algorithmId ?? ids.get(e.batch.algorithm_hash));
    const set = sources.get(e.batch.algorithm_hash) ?? new Set<Source>();
    set.add(e.source);
    sources.set(e.batch.algorithm_hash, set);
  }
  const ORDER: Source[] = ["official", "shared", "mine", "library"];

  const draw = async () => {
    const sp = await get(scoreSel.value);
    const spec = sp?.library ? sp.id.replace("lib:score:", "") : sp?.text;
    try {
      const { board } = await editorEngine().call("leaderboard", JSON.stringify(entries.map((e) => e.batch)), spec ?? null);
      const name = (r: any) => labels.get(r.algorithm_hash) ?? `${r.algorithm} #${r.algorithm_hash.slice(0, 8)}`;
      const leader = board.rows[0];
      fill(body,
        board.common_days < 2 ? h("div", { class: "msg warn" }, icon("warn"),
          `Only ${board.common_days} day(s) are shared by every entry, so the ranking is rough. Run more days for the short ones.`) : null,
        board.conflicts ? h("div", { class: "msg error" }, icon("error"), `${board.conflicts} day(s) disagreed between results of the same version (shouldn't happen).`) : null,
        h("p", { class: "muted small" }, `Ranked on the ${board.common_days} simulated days every entry has · score profile ${board.score_profile}. `,
          "“vs leader” is paired: the same days, compared one by one."),
        h("p", { class: "small" }, h("b", null, "Higher score is better"), " (0–100; penalties can push it below 0). ",
          "“vs leader” is how many points below the leader each version scores on the same days (always 0 or negative here); ",
          "“Better days” counts the days it beat the leader. For waiting times, lower is better."),
        scoreExplainer(board.score_profile),
        intervalChart(board.rows.map((r: any) => ({ label: name(r), mean: r.score.mean, lo: r.score.ci_low, hi: r.score.ci_high,
          note: r.vs_leader ? `vs ${name(leader)}: ${fmt(r.vs_leader.mean, 1)} (${r.vs_leader.wins}/${r.vs_leader.n} better days)` : "leader" })),
          "Score by algorithm version", "score → higher is better"),
        h("div", { class: "table-wrap" }, h("table", null,
          h("thead", null, h("tr", null, h("th", null, "#"), h("th", null, "Algorithm version"), h("th", { class: "num" }, "Days"),
            h("th", { class: "num" }, "Score ↑"), h("th", { class: "num" }, "95% CI"), h("th", { class: "num" }, "vs leader"),
            h("th", { class: "num" }, "Better days"), h("th", { class: "num", title: "lower is better" }, "Avg wait ↓"),
            h("th", { class: "num", title: "lower is better" }, "95% wait ↓"), h("th"))),
          h("tbody", null, board.rows.map((r: any, i: number) => {
            const d = r.vs_leader;
            const algoId = ids.get(r.algorithm_hash);
            return h("tr", null, h("td", null, String(i + 1)),
              h("td", null, h("b", null, name(r)), h("div", { class: "small muted" }, h("span", { class: "mono" }, `#${r.algorithm_hash.slice(0, 8)} `),
                ORDER.filter((x) => sources.get(r.algorithm_hash)?.has(x)).map((x) => [" ", sourceTag(x)]))),
              h("td", { class: "num" }, String(r.days)), h("td", { class: "num" }, fmt(r.score.mean, 1)),
              h("td", { class: "num small muted" }, r.score.ci_low !== null ? `${fmt(r.score.ci_low, 1)} – ${fmt(r.score.ci_high, 1)}` : "–"),
              h("td", { class: "num" }, d ? [`${d.mean > 0 ? "+" : ""}${fmt(d.mean, 1)} `, h("span", { class: "tag" }, d.significant ? "significant" : "not significant")] : "leader"),
              h("td", { class: "num" }, d ? `${d.wins}/${d.n}` : ""),
              h("td", { class: "num" }, `${fmt(r.wait_avg.mean, 1)} s`), h("td", { class: "num" }, `${fmt(r.wait_p95.mean, 1)} s`),
              h("td", null, algoId ? h("a", { class: "small", href: `#/algorithm/${encodeURIComponent(algoId)}` }, "code") : null));
          })))),
      );
    } catch (e: any) {
      body.replaceChildren(h("div", { class: "msg error" }, icon("error"), e.message));
    }
  };
  scoreSel.addEventListener("change", draw);
  const runLink = `#/run?${new URLSearchParams({ building: first.buildingId ?? "", scenario: first.scenarioId ?? "", seed: String(first.batch.seed) })}`;
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" },
      h("div", { class: "small muted" }, h("a", { href: "#/leaderboard" }, "Leaderboards"), ` / benchmark ${bid}`),
      h("h1", null, first.batch.scenario),
      h("p", { class: "muted small" }, `${first.batch.building} · seed ${first.batch.seed} · engine ${first.batch.engine_version}`)),
      h("div", { class: "row" }, h("label", { class: "row small" }, "Score with", scoreSel),
        h("a", { class: "btn primary", href: runLink }, "Add an algorithm"))),
    h("section", { class: "card" }, body));
  await draw();
}

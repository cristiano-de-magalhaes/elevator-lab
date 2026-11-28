import { download, fmt, h, icon, pct } from "../dom";
import { intervalChart, replicationBars } from "./charts";

const ROWS: [string, string, "s" | "pct" | "m" | ""][] = [
  ["wait_avg", "Waiting time, average", "s"], ["wait_p95", "Waiting time, 95th percentile", "s"],
  ["wait_max", "Waiting time, worst", "s"], ["long_wait_share", "Long waits (> threshold)", "pct"],
  ["ttd_avg", "Time to destination, average", "s"], ["ttd_p95", "Time to destination, 95th pct", "s"],
  ["crowding_avg_load", "Load at departure", "pct"], ["full_car_refusals", "Full-car refusals", ""],
  ["energy_m_per_passenger", "Distance per passenger", "m"], ["energy_starts", "Car starts", ""],
  ["empty_door_cycles", "Wasted stops", ""], ["passengers", "Passengers", ""], ["unserved", "Not delivered", ""],
  ["unroutable_trips", "Trips skipped (no elevator connects them)", ""],
  ["transfer_trips", "Trips with a change of elevator", ""], ["transfers", "Elevator changes", ""],
  ["transfer_ttd_avg", "Time to destination, trips with changes", "s"],
  ["freight_trips", "Freight deliveries", ""], ["freight_wait_avg", "Freight waiting time, average", "s"],
  ["freight_wait_p95", "Freight waiting time, 95th pct", "s"], ["freight_undelivered", "Freight not delivered", ""],
  ["breakdowns", "Breakdowns", ""], ["evictions", "People evicted", ""], ["stranded", "Stranded", ""],
  ["keypad_cancels", "Keypad cancels", ""], ["rejected_commands", "Rejected commands", ""],
];

// Which way is good, per metric (shown next to every metric)
const HIGHER_IS_BETTER = new Set(["served"]);
const NEUTRAL = new Set(["passengers", "transfer_trips", "freight_trips"]);
export function better(metric: string): string {
  if (NEUTRAL.has(metric)) return "";
  return HIGHER_IS_BETTER.has(metric) ? "↑ higher is better" : "↓ lower is better";
}

/** Plain-language explanation of how a score is made, shown next to results. */
export function scoreExplainer(profileName: string, parts?: string[]) {
  return h("details", { class: "explainer" },
    h("summary", null, "How the score works"),
    h("ul", { class: "small" },
      h("li", null, h("b", null, "Higher is better. "), "100 means every metric is at (or better than) its target; 0 means every metric is at its worst value or beyond."),
      h("li", null, "Each metric of the score profile gets 0–100 points: 100 at the ", h("i", null, "target"), " value, 0 at the ",
        h("i", null, "worst"), " value, in a straight line between them. For waiting times, distance and the like, ",
        h("b", null, "lower values are better"), ", so their target is the low value."),
      h("li", null, "The points are combined with the profile's weights, then ", h("b", null, "penalties"),
        " are subtracted (for example per person never delivered). That's why a very bad day can score ", h("b", null, "below 0"), "."),
      h("li", null, `This result uses the score profile `, h("b", null, profileName),
        parts?.length ? [` (metrics: ${parts.join(", ")})`] : "",
        ". Open it under Library → Score profiles to see its targets and weights, or re-score with another profile."),
      h("li", null, "Score differences between algorithms are compared on the same days: a ", h("b", null, "positive"),
        " difference means better than the reference, a ", h("b", null, "negative"), " one means worse."),
    ));
}

function val(v: number | null | undefined, unit: string) {
  if (v === null || v === undefined) return "–";
  if (unit === "pct") return pct(v);
  return `${fmt(v, unit === "" && Number.isInteger(v) ? 0 : 1)}${unit && unit !== "pct" ? ` ${unit}` : ""}`;
}

function ci(sm: any, unit: string) {
  if (!sm || sm.mean === null) return "–";
  if (sm.ci_low === null) return val(sm.mean, unit);
  return `${val(sm.ci_low, unit)} – ${val(sm.ci_high, unit)}`;
}

export function batchView(b: any, opts: { title?: string; replay?: (replication: number) => string } = {}) {
  const s = b.score;
  const m = b.metrics;
  const runs: any[] = b.runs;
  const info = b.traffic_info;
  const metricRows = ROWS.filter(([k]) => m[k] && m[k].mean !== null && !(["breakdowns", "evictions", "stranded", "keypad_cancels", "rejected_commands", "unroutable_trips"].includes(k) && !m[k].max));
  const skipped = m.unroutable_trips?.mean ?? 0;
  return h("div", null,
    opts.title ? h("h2", null, opts.title) : null,
    h("div", { class: "hero" },
      h("div", null, h("div", { class: "label" }, `Score · ${b.score_profile}`),
        h("div", { class: "big" }, fmt(s.mean, 1)),
        h("div", { class: "small" }, h("b", null, "0–100 · higher is better")),
        h("div", { class: "small muted" }, s.ci_low !== null ? `95% CI ${fmt(s.ci_low, 1)} – ${fmt(s.ci_high, 1)} · sd ${fmt(s.sd, 1)}` : "single day")),
      ...[["wait_avg", "Average wait", "s"], ["wait_p95", "95% wait", "s"], ["ttd_avg", "Time to destination", "s"], ["unserved", "Not delivered", ""]].map(([k, label, u]) =>
        h("div", { class: "kpi" }, h("div", { class: "label" }, label), h("div", { class: "v" }, val(m[k]?.mean, u)),
          h("div", { class: "small muted" }, better(k)))),
    ),
    scoreExplainer(b.score_profile, Object.keys(b.score_parts ?? {})),
    h("p", { class: "small muted" },
      `${b.replications} simulated days · ${b.building} · ${b.scenario} · ${b.algorithm}`,
      info?.people ? ` · about ${info.people.toLocaleString()} people per day` : ""),
    skipped > 0 ? h("div", { class: "msg warn" }, icon("warn"), h("span", null, h("b", null, `About ${fmt(skipped, 0)} trips per day were skipped`),
      " because no elevator connects their floors, even changing at transfer floors. They are not in the score. ",
      "Set transfer floors (sky lobbies) in the building to let people change elevators.")) : null,
    b.warnings?.length ? b.warnings.map((w: string) => h("div", { class: "msg warn" }, icon("warn"), h("span", null, h("b", null, "Warning: "), w))) : null,
    runs.length > 1 ? h("div", null,
      h("h3", null, "Score per simulated day ", h("span", { class: "muted small" }, "(higher is better)")),
      replicationBars(runs.map((r) => r.score), {
        mean: s.mean, label: "Score per replication", domain: [0, 100],
        onClick: opts.replay ? (i) => { location.hash = opts.replay!(runs[i].replication); } : undefined,
        tooltip: (i) => [`Day ${runs[i].replication}: score ${fmt(runs[i].score, 1)}`,
          `wait avg ${val(runs[i].metrics.wait_avg, "s")} · p95 ${val(runs[i].metrics.wait_p95, "s")}`,
          `${runs[i].metrics.passengers} passengers${runs[i].metrics.breakdowns ? ` · ${runs[i].metrics.breakdowns} breakdown(s)` : ""}`,
          ...(opts.replay ? ["Click to watch this day"] : [])],
      }),
      h("p", { class: "small muted" }, `Best day ${b.best_replication}, worst day ${b.worst_replication}. `,
        opts.replay ? [h("a", { href: opts.replay(b.worst_replication) }, "Watch the worst day"), " · ",
                       h("a", { href: opts.replay(b.best_replication) }, "the best day"), " · or click any bar. "] : "",
        "In the terminal: ", h("code", null, `elevlab run … --replication ${b.worst_replication}`))) : null,
    h("div", { class: "grid2", style: "margin-top:12px" },
      h("div", { class: "table-wrap" }, h("table", { class: "metrics-table" },
        h("thead", null, h("tr", null, h("th", null, "Metric"), h("th", null, "Better"), h("th", { class: "num" }, "Mean"), h("th", { class: "num" }, "95% CI"),
          h("th", { class: "num" }, "Min"), h("th", { class: "num" }, "Max"))),
        h("tbody", null, metricRows.map(([k, label, u]) => h("tr", null, h("td", null, label),
          h("td", { class: "small muted", style: "white-space:nowrap" }, better(k).replace(" is better", "")),
          h("td", { class: "num" }, val(m[k].mean, u)), h("td", { class: "num small muted" }, ci(m[k], u)),
          h("td", { class: "num" }, val(m[k].min, u)), h("td", { class: "num" }, val(m[k].max, u))))))),
      h("div", null,
        h("table", null, h("thead", null, h("tr", null, h("th", null, "Score part"), h("th", { class: "num" }, "Points (0–100, higher is better)"))),
          h("tbody", null, Object.entries(b.score_parts).map(([k, v]: [string, any]) =>
            h("tr", null, h("td", { class: "mono small" }, k), h("td", { class: "num" }, fmt(v.mean, 0)))))),
        h("details", { style: "margin-top:12px" }, h("summary", null, "Run identity"),
          h("table", { class: "small" }, h("tbody", null, [
            ["run id", b.run_id], ["engine", b.engine_version], ["seed", b.seed], ["days", b.replications],
            ["building #", b.building_hash?.slice(0, 12)], ["scenario #", b.scenario_hash?.slice(0, 12)],
            ["algorithm #", b.algorithm_hash?.slice(0, 12)], ["profiles #", b.profiles_hash?.slice(0, 12) ?? "–"],
            ["score profile #", b.score_profile_hash?.slice(0, 12)],
            ["computed", `${fmt(b.wall_time_s, 1)} s${b.workers ? ` on ${b.workers} browser workers` : ""}`],
          ].map(([k, v]) => h("tr", null, h("td", { class: "muted" }, String(k)), h("td", { class: "mono" }, String(v))))))),
      )),
  );
}

export function comparisonView(c: any, batches: any[]) {
  const rows = c.ranking.map((r: any) => ({
    label: r.algorithm, mean: r.score.mean, lo: r.score.ci_low, hi: r.score.ci_high,
    note: r.vs_first ? `vs ${c.baseline}: ${fmt(r.vs_first.score.mean, 1)} (${r.vs_first.score.wins}/${r.vs_first.score.n} better days)` : "baseline",
  }));
  const skipped = batches[0]?.metrics?.unroutable_trips?.mean ?? 0;
  return h("div", null,
    skipped > 0 ? h("div", { class: "msg warn" }, icon("warn"), h("span", null, h("b", null, `About ${fmt(skipped, 0)} trips per day were skipped`),
      ` in ${batches[0].building}: no single elevator connects their floors. Transfers between elevators aren't simulated yet.`)) : null,
    h("p", { class: "muted" }, `${batches[0]?.building ?? ""} · ${c.replications} paired days (every algorithm saw exactly the same passengers and breakdowns) · score profile ${c.score_profile} · baseline ${c.baseline}`),
    h("p", { class: "small" }, h("b", null, "Higher score is better. "),
      "In “vs baseline”, a negative number means worse than the baseline on the same days, a positive one means better. ",
      "“Better days” counts the days it scored higher than the baseline."),
    scoreExplainer(c.score_profile, Object.keys(batches[0]?.score_parts ?? {})),
    intervalChart(rows, "Score by algorithm with 95% confidence interval", "score → higher is better"),
    h("div", { class: "table-wrap", style: "margin-top:8px" }, h("table", null,
      h("thead", null, h("tr", null, h("th", null, "#"), h("th", null, "Algorithm"), h("th", { class: "num" }, "Score ↑"),
        h("th", { class: "num" }, "95% CI"), h("th", { class: "num" }, "vs baseline (paired)"), h("th", { class: "num" }, "Better days"),
        h("th", { class: "num", title: "lower is better" }, "Avg wait ↓"), h("th", { class: "num", title: "lower is better" }, "95% wait ↓"))),
      h("tbody", null, c.ranking.map((r: any, i: number) => {
        const b = batches.find((x) => x.run_id === r.run_id);
        const d = r.vs_first?.score;
        return h("tr", null, h("td", null, String(i + 1)), h("td", null, h("b", null, r.algorithm)),
          h("td", { class: "num" }, fmt(r.score.mean, 1)), h("td", { class: "num small muted" }, ci(r.score, "")),
          h("td", { class: "num" }, d ? [`${d.mean > 0 ? "+" : ""}${fmt(d.mean, 1)} `,
            h("span", { class: "small muted" }, `(${fmt(d.ci_low, 1)} … ${fmt(d.ci_high, 1)})`),
            d.significant ? h("span", { class: "tag", style: "margin-left:4px" }, "significant") : h("span", { class: "tag", style: "margin-left:4px" }, "not significant")] : "baseline"),
          h("td", { class: "num" }, d ? `${d.wins}/${d.n}` : ""),
          h("td", { class: "num" }, val(b?.metrics.wait_avg?.mean, "s")), h("td", { class: "num" }, val(b?.metrics.wait_p95?.mean, "s")));
      })))),
    h("p", { class: "small muted" }, "“Significant” means the paired 95% confidence interval of the difference doesn't include 0."),
  );
}

export function downloadResult(name: string, data: any) {
  download(`${name.replace(/\W+/g, "_")}.json`, JSON.stringify(data, null, 1), "application/json");
}


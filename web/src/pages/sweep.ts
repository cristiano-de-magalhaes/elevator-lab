// Parameter sweep: the same scenario at every combination of a few settings, with one or more algorithms.
// Same format and numbers as `elevlab sweep` on the command line.
import { load } from "js-yaml";
import { fmt, h, icon } from "../dom";
import { BatchRunner, editorEngine, WorkerPool } from "../engine/pool";
import { setDirtyCheck } from "../guard";
import { get, list, save } from "../storage/repo";

type Row = { set: string; values: string; label: string };

const EXAMPLES: { name: string; building: string; scenario: string; rows: Row[] }[] = [
  { name: "Tower A: how many cars, how big?", building: "lib:tower_a", scenario: "lib:workday_morning", rows: [
    { set: "building.wings[A].elevator_count", values: "3, 4, 5", label: "cars in wing A" },
    { set: "building.wings[A].elevators[*].capacity", values: "10, 13, 16", label: "capacity" }] },
  { name: "Tower A: when does it break down?", building: "lib:tower_a", scenario: "lib:workday_morning", rows: [
    { set: "scenario.stress_multiplier", values: "0.8, 1.0, 1.2, 1.4, 1.6", label: "stress" }] },
];

/** "3, 4, 5" -> [3, 4, 5]; words stay text; true/false become booleans. */
export function parseValues(text: string): unknown[] {
  return text.split(",").map((t) => t.trim()).filter(Boolean).map((t) => {
    try {
      return JSON.parse(t);
    } catch {
      return t;
    }
  });
}

/** Paths worth suggesting for a building: per wing and per elevator. */
function suggestions(building: any): string[] {
  const out = ["scenario.stress_multiplier", "scenario.replications", "building.elevators[*].capacity",
    "building.elevators[*].speed_mps", "building.elevators[*].door_open_s", "building.elevators[*].boarding_s_per_person", "building.transfer_walk_s"];
  for (const w of building?.wings ?? []) {
    out.push(`building.wings[${w.id}].elevator_count`, `building.wings[${w.id}].elevators[*].capacity`,
      `building.wings[${w.id}].elevators[*].speed_mps`, `building.wings[${w.id}].call_mode`);
  }
  return out;
}

export async function renderSweep(root: HTMLElement, params: URLSearchParams) {
  const [buildings, scenarios, algorithms, scores] = await Promise.all([list("building"), list("scenario"), list("algorithm"), list("score")]);
  const opt = (items: any[], pick: string | null) =>
    items.map((it) => h("option", { value: it.id, selected: it.id === pick }, `${it.name}${it.library ? "  · library" : ""}`));
  const bSel = h("select", { "aria-label": "Building" }, opt(buildings, params.get("building") ?? "lib:tower_a"));
  const sSel = h("select", { "aria-label": "Scenario" }, opt(scenarios, params.get("scenario") ?? "lib:workday_morning"));
  const chosen = new Set<string>([params.get("algorithm") ?? "lib:nearest_car"]);
  const algoBoxes = algorithms.map((a) => h("label", { class: "row", style: "gap:6px" },
    h("input", { type: "checkbox", checked: chosen.has(a.id), value: a.id, "aria-label": a.name }),
    a.name, a.library ? h("span", { class: "tag" }, "library") : h("span", { class: "tag mine" }, "mine")));
  const reps = h("input", { type: "number", min: 1, max: 1000, value: 10, "aria-label": "Days per point" });
  const seed = h("input", { type: "number", min: 0, placeholder: "from scenario", "aria-label": "Seed" });
  const cores = navigator.hardwareConcurrency || 4;
  const workers = h("input", { type: "number", min: 1, max: cores, value: Math.max(1, Math.min(cores - 1, 4)), "aria-label": "Workers" });
  const score = h("select", { "aria-label": "Score profile" }, h("option", { value: "" }, "from scenario"),
    scores.map((p) => h("option", { value: p.id }, `${p.name}${p.library ? "" : " (mine)"}`)));
  const nameIn = h("input", { type: "text", placeholder: "e.g. How many cars do we need?", "aria-label": "Sweep name", style: "width:100%" });
  const scoreSpec = async () => {
    if (!score.value) return undefined;
    const it = await get(score.value);
    return it?.library ? it.id.replace("lib:score:", "") : it?.text;
  };

  let rows: Row[] = EXAMPLES[0].rows.map((r) => ({ ...r }));
  const rowsBox = h("div");
  const countBox = h("p", { class: "small muted" });
  const status = h("div");
  const progressBox = h("div");
  const runBtn = h("button", { class: "primary" }, "Run sweep");
  const datalist = h("datalist", { id: "sweep-paths" });
  let runner: BatchRunner | null = null;
  let pool: WorkerPool | null = null;

  const picked = () => algoBoxes.map((l) => l.querySelector("input")!).filter((i) => i.checked).map((i) => i.value);
  const vary = () => rows.filter((r) => r.set.trim()).map((r) => ({ set: r.set.trim(), values: parseValues(r.values),
    ...(r.label.trim() ? { label: r.label.trim() } : {}) }));
  const updateCount = () => {
    const pts = vary().reduce((n, v) => n * Math.max(0, v.values.length), 1);
    const a = picked().length, d = Math.max(1, Number(reps.value) || 1);
    countBox.textContent = `${pts} point${pts === 1 ? "" : "s"} × ${a} algorithm${a === 1 ? "" : "s"} × ${d} days = ${(pts * a * d).toLocaleString()} simulated days` +
      (pts > 200 ? " · too many points (max 200)" : "");
  };
  const drawRows = () => {
    rowsBox.replaceChildren(h("table", null,
      h("thead", null, h("tr", null, h("th", null, "Setting (path)"), h("th", null, "Values (comma separated)"), h("th", null, "Label"), h("th", null, ""))),
      h("tbody", null, rows.map((r, i) => h("tr", null,
        h("td", null, h("input", { type: "text", value: r.set, list: "sweep-paths", class: "mono", style: "width:100%;min-width:260px",
          "aria-label": `Setting ${i + 1}`, on: { input: (ev: Event) => { r.set = (ev.target as HTMLInputElement).value; updateCount(); } } })),
        h("td", null, h("input", { type: "text", value: r.values, style: "width:100%", "aria-label": `Values ${i + 1}`, placeholder: "e.g. 10, 13, 16",
          on: { input: (ev: Event) => { r.values = (ev.target as HTMLInputElement).value; updateCount(); } } })),
        h("td", null, h("input", { type: "text", value: r.label, placeholder: "optional", "aria-label": `Label ${i + 1}`,
          on: { input: (ev: Event) => { r.label = (ev.target as HTMLInputElement).value; } } })),
        h("td", null, h("button", { class: "small ghost danger", title: "Remove", on: { click: () => { rows.splice(i, 1); drawRows(); } } }, "Remove")))))),
      h("div", { class: "row", style: "margin-top:8px" },
        h("button", { class: "small", on: { click: () => { rows.push({ set: "", values: "", label: "" }); drawRows(); } } }, "+ Setting")));
    updateCount();
  };
  const exampleSel = h("select", { "aria-label": "Start from an example" },
    h("option", { value: "" }, "Start from an example…"), EXAMPLES.map((ex, i) => h("option", { value: String(i) }, ex.name)));
  exampleSel.addEventListener("change", () => {
    const ex = EXAMPLES[Number(exampleSel.value)];
    if (!ex) return;
    rows = ex.rows.map((r) => ({ ...r }));
    bSel.value = ex.building;
    sSel.value = ex.scenario;
    nameIn.value = ex.name;
    drawRows();
    refreshBuilding();
  });
  const refreshBuilding = async () => {
    const b = await get(bSel.value);
    let doc: any = null;
    try {
      doc = load(b?.text ?? "");
    } catch { /* the editor reports YAML errors */ }
    datalist.replaceChildren(...suggestions(doc).map((p) => h("option", { value: p })));
  };
  bSel.addEventListener("change", refreshBuilding);
  algoBoxes.forEach((l) => l.querySelector("input")!.addEventListener("change", updateCount));
  reps.addEventListener("input", updateCount);

  const expand = async () => {
    const [b, sc] = await Promise.all([get(bSel.value), get(sSel.value)]);
    return { b, sc, out: await editorEngine().call("sweep_points", b?.text ?? "", sc?.text ?? "", JSON.stringify(vary())) };
  };

  runBtn.addEventListener("click", async () => {
    const algoIds = picked();
    if (!algoIds.length) return alert("Pick at least one algorithm.");
    if (!vary().length) return alert("Add at least one setting to change.");
    let b: any, sc: any, points: any[], varyOut: any[];
    try {
      const r = await expand();
      ({ b, sc } = r);
      points = r.out.points;
      varyOut = r.out.vary;
      status.replaceChildren();
    } catch (e: any) {
      status.replaceChildren(h("div", { class: "msg error" }, icon("error"), h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message)));
      return;
    }
    const algos = await Promise.all(algoIds.map((id) => get(id)));
    const n = Math.max(1, Math.round(Number(reps.value) || 1));
    const nw = Math.max(1, Math.min(Number(workers.value) || 1, n));
    const seedV = seed.value === "" ? undefined : Number(seed.value);
    const profile = await scoreSpec();
    runBtn.disabled = true;
    setDirtyCheck(() => true);
    const bar = h("div", { style: "width:0%" });
    const label = h("div", { class: "small muted", style: "margin-top:6px" });
    let cancelled = false;
    const cancel = h("button", { class: "small", on: { click: () => { cancelled = true; runner?.cancel(); } } }, "Cancel");
    progressBox.replaceChildren(h("div", { class: "card" }, h("div", { class: "row spread" }, h("b", null, "Running sweep…"), cancel),
      h("div", { class: "progress", style: "margin-top:8px" }, bar), label));
    const t0 = performance.now();
    pool = new WorkerPool(nw);
    try {
      const total = points.length * algos.length;
      const outPoints: any[] = [];
      for (const [pi, pt] of points.entries()) {
        const scenarioDoc = { ...pt.scenario, replications: n };
        const batches: any[] = [];
        for (const [ai, a] of algos.entries()) {
          if (cancelled) throw new Error("cancelled");
          runner = new BatchRunner(pool);
          const job = pi * algos.length + ai;
          const batch = await runner.run({
            building: JSON.stringify(pt.building), scenario: JSON.stringify(scenarioDoc),
            algorithm: { name: `${a!.name}.py`, code: a!.text }, replications: n, seed: seedV, scoreProfile: profile, workers: nw,
          }, (p) => {
            bar.style.width = `${(100 * (job + p.done / p.total) / total).toFixed(1)}%`;
            label.textContent = p.workersReady < nw && job === 0
              ? `starting Python in ${p.workersReady}/${nw} workers (first time downloads ~15 MB, then cached)…`
              : `point ${pi + 1}/${points.length} (${pt.label}) · ${a!.name} · ${p.done}/${p.total} days · ${fmt((performance.now() - t0) / 1000, 0)} s`;
          });
          batches.push(batch);
        }
        outPoints.push({ values: pt.values, label: pt.label, batches });
      }
      const first = outPoints[0].batches[0];
      const name = nameIn.value.trim() || `Sweep · ${first.building} · ${first.scenario}`;
      const sweep = {
        type: "sweep", name, description: null, building: first.building, scenario: first.scenario, seed: first.seed,
        replications: n, score_profile: first.score_profile, algorithms: outPoints[0].batches.map((x: any) => x.algorithm),
        vary: varyOut, points: outPoints, wall_time_s: Math.round((performance.now() - t0) / 10) / 100,
      };
      const item = await save({ kind: "result", name, text: "",
        data: { type: "sweep", sweep, building_id: b.id, scenario_id: sc.id, algorithm_ids: algoIds } });
      setDirtyCheck(null);
      location.hash = `#/result/${item.id}`;
    } catch (e: any) {
      setDirtyCheck(null);
      progressBox.replaceChildren(h("div", { class: "msg error" }, icon("error"),
        h("span", null, e.message === "cancelled" ? "Cancelled." : h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message))));
    } finally {
      pool?.terminate();
      pool = null;
      runBtn.disabled = false;
    }
  });

  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h1", null, "Parameter sweep"),
      h("p", { class: "muted" }, "Run the same scenario while changing building or scenario settings: every combination of the values is a point. ",
        "Every point uses the same seed, so day i has the same people at every point (unless you change who travels, like the stress)."))),
    h("section", { class: "card" },
      h("div", { class: "fields" },
        h("label", { class: "field" }, "Building", bSel),
        h("label", { class: "field" }, "Scenario", sSel),
        h("label", { class: "field" }, "Days per point", reps),
        h("label", { class: "field" }, "Seed", seed),
        h("label", { class: "field" }, "Score profile (0–100, higher is better)", score),
        h("label", { class: "field" }, `Workers (of ${cores} cores)`, workers)),
      h("label", { class: "field", style: "margin-top:10px" }, "Name", nameIn),
      h("div", { class: "row spread", style: "margin-top:14px" }, h("h3", { style: "margin:0" }, "Settings to change"), exampleSel),
      h("p", { class: "small muted" }, "Paths start with ", h("code", null, "building."), " or ", h("code", null, "scenario."),
        ". In lists, ", h("code", null, "[A]"), " picks the item with id A, ", h("code", null, "[0]"), " the first, ", h("code", null, "[*]"), " all. ",
        h("code", null, "building.elevators[…]"), " means elevators in any wing; ", h("code", null, "wings[A].elevator_count"),
        " adds copies of the wing's last elevator or removes the last ones."),
      rowsBox, datalist, countBox,
      h("h3", { style: "margin-top:14px" }, "Algorithms"),
      h("div", { class: "stack" }, algoBoxes),
      h("div", { class: "row", style: "margin-top:14px" }, runBtn)),
    status, progressBox,
  );
  drawRows();
  refreshBuilding();
}

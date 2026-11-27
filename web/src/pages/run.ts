import { load } from "js-yaml";
import { fmt, h, icon } from "../dom";
import { BatchRunner, editorEngine } from "../engine/pool";
import { setDirtyCheck } from "../guard";
import { get, list, save } from "../storage/repo";

export async function renderRun(root: HTMLElement, params: URLSearchParams) {
  const [buildings, scenarios, algorithms, scores] = await Promise.all([list("building"), list("scenario"), list("algorithm"), list("score")]);
  const opt = (items: any[], pick: string | null) =>
    items.map((it) => h("option", { value: it.id, selected: it.id === pick }, `${it.name}${it.library ? "  · library" : ""}`));
  const firstPop = scenarios.find((s) => s.id === "lib:workday_morning")?.id ?? scenarios[0]?.id;
  const bSel = h("select", { "aria-label": "Building" }, opt(buildings, params.get("building") ?? "lib:tower_a"));
  const sSel = h("select", { "aria-label": "Scenario" }, opt(scenarios, params.get("scenario") ?? firstPop));
  const chosen = new Set<string>([params.get("algorithm") ?? "lib:nearest_car"]);
  const algoBoxes = algorithms.map((a) => h("label", { class: "row", style: "gap:6px" },
    h("input", { type: "checkbox", checked: chosen.has(a.id), value: a.id, "aria-label": a.name }),
    a.name, a.library ? h("span", { class: "tag" }, "library") : h("span", { class: "tag mine" }, "mine")));
  const reps = h("input", { type: "number", min: 1, max: 1000, "aria-label": "Replications" });
  const seed = h("input", { type: "number", min: 0, placeholder: "from scenario", "aria-label": "Seed", value: params.get("seed") ?? "" });
  const cores = navigator.hardwareConcurrency || 4;
  const workers = h("input", { type: "number", min: 1, max: cores, value: Math.max(1, Math.min(cores - 1, 4)), "aria-label": "Workers" });
  const score = h("select", { "aria-label": "Score profile" }, h("option", { value: "" }, "from scenario"),
    scores.map((p) => h("option", { value: p.id }, `${p.name}${p.library ? "" : " (mine)"}`)));
  const scoreSpec = async () => {
    if (!score.value) return undefined;
    const it = await get(score.value);
    return it?.library ? it.id.replace("lib:score:", "") : it?.text;      // built-in name, or my YAML
  };
  const status = h("div");
  const progressBox = h("div");
  const runBtn = h("button", { class: "primary" }, "Run");
  let runner: BatchRunner | null = null;

  const syncReps = async () => {
    const sc = await get(sSel.value);
    try {
      reps.value = String((load(sc?.text ?? "") as any)?.replications ?? 30);
    } catch {
      reps.value = "30";
    }
  };
  sSel.addEventListener("change", syncReps);
  await syncReps();

  const check = async () => {
    const [b, sc] = await Promise.all([get(bSel.value), get(sSel.value)]);
    try {
      const r = await editorEngine().call("validate", b?.text ?? "", sc?.text ?? "");
      status.replaceChildren(...r.warnings.map((w: string) => h("div", { class: "msg warn" }, icon("warn"), h("span", null, h("b", null, "Warning: "), w))));
      return true;
    } catch (e: any) {
      status.replaceChildren(h("div", { class: "msg error" }, icon("error"), e.message));
      return false;
    }
  };
  bSel.addEventListener("change", check);
  sSel.addEventListener("change", check);

  runBtn.addEventListener("click", async () => {
    const algoIds = algoBoxes.map((l) => l.querySelector("input")!).filter((i) => i.checked).map((i) => i.value);
    if (!algoIds.length) return alert("Pick at least one algorithm.");
    if (!(await check())) return;
    const [b, sc] = await Promise.all([get(bSel.value), get(sSel.value)]);
    const algos = await Promise.all(algoIds.map((id) => get(id)));
    const n = Math.max(1, Math.round(Number(reps.value) || 1));
    // the replications field overrides the scenario's
    const scenarioDoc: any = load(sc!.text);
    scenarioDoc.replications = n;
    const scenarioText = JSON.stringify(scenarioDoc);
    const batches: any[] = [];
    runBtn.disabled = true;
    setDirtyCheck(() => true);
    const bar = h("div", { style: "width:0%" });
    const label = h("div", { class: "small muted", style: "margin-top:6px" });
    const cancel = h("button", { class: "small", on: { click: () => runner?.cancel() } }, "Cancel");
    progressBox.replaceChildren(h("div", { class: "card" }, h("div", { class: "row spread" }, h("b", null, "Running…"), cancel),
      h("div", { class: "progress", style: "margin-top:8px" }, bar), label));
    try {
      for (const [ai, a] of algos.entries()) {
        runner = new BatchRunner();
        const t0 = performance.now();
        const batch = await runner.run({
          building: b!.text, scenario: scenarioText, algorithm: { name: `${a!.name}.py`, code: a!.text },
          replications: n, seed: seed.value === "" ? undefined : Number(seed.value), scoreProfile: await scoreSpec(),
          workers: Math.max(1, Number(workers.value) || 1),
        }, (p) => {
          const frac = (ai + p.done / p.total) / algos.length;
          bar.style.width = `${(100 * frac).toFixed(1)}%`;
          const elapsed = (performance.now() - t0) / 1000;
          label.textContent = `${algos.length > 1 ? `${a!.name} (${ai + 1}/${algos.length}) · ` : ""}` +
            (p.workersReady < Math.min(n, Number(workers.value))
              ? `starting Python in ${p.workersReady}/${Math.min(n, Number(workers.value))} workers (first time downloads ~15 MB, then cached)…`
              : `${p.done}/${p.total} days simulated · ${fmt(elapsed, 0)} s`);
        });
        batches.push(batch);
      }
      let item;
      if (batches.length === 1) {
        const bt = batches[0];
        item = await save({ kind: "result", name: `${bt.algorithm} · ${bt.building} · ${bt.scenario}`, text: "",
          data: { type: "batch", batch: bt, building_id: b!.id, scenario_id: sc!.id, algorithm_ids: algoIds } });
      } else {
        const cmp = await editorEngine().call("compare_batches", JSON.stringify(batches));
        item = await save({ kind: "result", name: `Comparison · ${batches[0].building} · ${batches[0].scenario}`, text: "",
          data: { type: "comparison", comparison: cmp.comparison, batches, building_id: b!.id, scenario_id: sc!.id, algorithm_ids: algoIds } });
      }
      setDirtyCheck(null);
      location.hash = `#/result/${item.id}`;
    } catch (e: any) {
      setDirtyCheck(null);
      progressBox.replaceChildren(h("div", { class: "msg error" }, icon("error"),
        h("span", null, e.message === "cancelled" ? "Cancelled." : h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message))));
    } finally {
      runBtn.disabled = false;
    }
  });

  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h1", null, "Run a Monte Carlo batch"),
      h("p", { class: "muted" }, "Everything runs in this browser: each worker is a Python engine (Pyodide). ",
        "Day i of a seed is always the same, so results match the command line exactly."))),
    h("section", { class: "card" },
      h("div", { class: "fields" },
        h("label", { class: "field" }, "Building", bSel),
        h("label", { class: "field" }, "Scenario", sSel),
        h("label", { class: "field" }, "Days (replications)", reps),
        h("label", { class: "field" }, "Seed", seed),
        h("label", { class: "field", title: "How metrics become one number from 0 to 100. Higher is better." }, "Score profile (0–100, higher is better)", score),
        h("label", { class: "field" }, `Workers (of ${cores} cores)`, workers)),
      h("h3", { style: "margin-top:14px" }, "Algorithms"),
      h("p", { class: "small muted" }, "Pick two or more to compare them on the same days. The first one ticked is the baseline."),
      h("div", { class: "stack" }, algoBoxes),
      h("div", { class: "row", style: "margin-top:14px" }, runBtn)),
    status, progressBox,
  );
  check();
}

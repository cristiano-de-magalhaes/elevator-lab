import { download, h } from "../dom";
import { exportBundle, importBundle, Item, Kind, list, remove, save, storageIsPersistent } from "../storage/repo";
import { NEW_ALGORITHM, NEW_BUILDING, NEW_SCENARIO, NEW_SCORE } from "../templates";

const SECTIONS: { kind: Kind; title: string; route: string; blurb: string }[] = [
  { kind: "building", title: "Buildings", route: "building", blurb: "Floors, wings, elevators, population and usage per floor." },
  { kind: "scenario", title: "Scenarios", route: "scenario", blurb: "Time window, traffic model, seed, replications, breakdowns, score profile." },
  { kind: "algorithm", title: "Algorithms", route: "algorithm", blurb: "Python dispatch rules (subclass elevlab.sdk.Controller)." },
  { kind: "score", title: "Score profiles", route: "score", blurb: "How metrics become a score. Re-score saved results and leaderboards with any of them." },
];

function ago(t: number) {
  if (!t) return "";
  const s = (Date.now() - t) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return new Date(t).toLocaleDateString();
}

function itemRow(it: Item, route: string, refresh: () => void) {
  return h("div", { class: "item" },
    h("div", { class: "name" },
      h("a", { href: `#/${route}/${encodeURIComponent(it.id)}` }, it.name || "(unnamed)"),
      h("div", { class: "small muted" }, it.library ? it.file : `saved ${ago(it.updated)}`)),
    h("span", { class: it.library ? "tag" : "tag mine" }, it.library ? "library" : "mine"),
    !it.library && h("button", {
      class: "small ghost danger", title: "Delete",
      on: { click: async () => {
        if (!confirm(`Delete "${it.name}" from this browser? This can't be undone.`)) return;
        await remove(it.id);
        refresh();
      } },
    }, "Delete"),
  );
}

export async function renderHome(root: HTMLElement) {
  const refresh = () => renderHome(root);
  const persistent = await storageIsPersistent();
  const cards = await Promise.all(SECTIONS.map(async (sec) => {
    const items = await list(sec.kind);
    const template = { building: NEW_BUILDING, scenario: NEW_SCENARIO, algorithm: NEW_ALGORITHM, score: NEW_SCORE }[sec.kind as "building"];
    return h("section", { class: "card" },
      h("div", { class: "row spread" },
        h("h2", null, sec.title),
        h("button", { class: "small", on: { click: async () => {
          const it = await save({ kind: sec.kind, name: `New ${sec.kind}`, text: template });
          location.hash = `#/${sec.route}/${it.id}`;
        } } }, "+ New")),
      h("p", { class: "small muted" }, sec.blurb),
      h("div", { class: "list" }, items.length ? items.map((it) => itemRow(it, sec.route, refresh)) : h("div", { class: "empty" }, "Nothing yet")),
    );
  }));
  const results = await list("result");
  const fileInput = h("input", { type: "file", accept: ".json,application/json", style: "display:none", on: { change: async (ev: Event) => {
    const f = (ev.target as HTMLInputElement).files?.[0];
    if (!f) return;
    try {
      const n = await importBundle(await f.text());
      alert(`Imported ${n} items.`);
      refresh();
    } catch (e: any) {
      alert(`Import failed: ${e.message}`);
    }
  } } });

  const storageNote = persistent ? null : h("div", { class: "msg warn" }, h("span", { class: "icon icon-warn" }, "!"),
    "This browser blocks local storage (private window?). Your work will be lost when you close the tab, so export it.");
  root.replaceChildren(
    h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("h1", null, "Library"),
        h("p", { class: "muted" }, "Items marked ", h("span", { class: "tag" }, "library"),
          " come from the GitHub repository and are read-only: saving one makes your own copy. ",
          h("span", { class: "tag mine" }, "mine"), " items live in this browser only. Export them to keep a backup or share them.")),
      h("a", { class: "btn primary", href: "#/run" }, "Run a simulation →"),
    ),
    ...(storageNote ? [storageNote] : []),
    h("div", { class: "grid2" }, ...cards,
      h("section", { class: "card" },
        h("h2", null, "Results"),
        h("p", { class: "small muted" }, "Saved Monte Carlo batches and comparisons."),
        h("div", { class: "list" }, results.length
          ? results.map((it) => itemRow(it, "result", refresh))
          : h("div", { class: "empty" }, "No results yet. Run a simulation.")),
      )),
    h("div", { class: "row" },
      h("button", { on: { click: async () => download(`elevlab-${new Date().toISOString().slice(0, 10)}.json`, await exportBundle(), "application/json") } },
        "Export my items"),
      h("button", { on: { click: () => fileInput.click() } }, "Import…"),
      fileInput),
  );
}

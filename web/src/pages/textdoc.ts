// Editors for scenarios (YAML), algorithms (Python) and score profiles (YAML): CodeMirror, checked
// live by the Python engine, with upload/download, save notes and version history.
import { load } from "js-yaml";
import { versionsPanel } from "../components/versions";
import { clock, debounce, download, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { setDirtyCheck } from "../guard";
import { get, list, save, versionsOf } from "../storage/repo";

type Kind = "scenario" | "algorithm" | "score";
const TITLES: Record<Kind, string> = { scenario: "Scenario", algorithm: "Algorithm", score: "Score profile" };

function nameOf(kind: Kind, text: string, fallback: string) {
  if (kind === "algorithm") return text.match(/^\s*name\s*=\s*["'](.+?)["']/m)?.[1] ?? fallback;
  try {
    return String((load(text) as any)?.name ?? fallback);
  } catch {
    return fallback;
  }
}

async function render(root: HTMLElement, id: string, kind: Kind) {
  let item = await get(id);
  if (!item || item.kind !== kind) throw new Error(`${TITLES[kind]} not found`);
  let dirty = false;
  setDirtyCheck(() => dirty);
  const buildings = kind === "scenario" ? await list("building") : [];
  const status = h("div");
  const head = h("div");
  const history = h("div");
  const editorBox = h("div");
  const note = h("input", { class: "note", placeholder: "What changed? (optional, saved with this version)", "aria-label": "Version note" });
  const buildingSel = h("select", { "aria-label": "Building to check against" },
    buildings.map((b) => h("option", { value: b.id }, `${b.name}${b.library ? " (library)" : ""}`)));
  const ext = kind === "algorithm" ? ".py" : ".yaml";

  const { createCodeEditor } = await import("../components/code-editor");   // loaded only on editor pages
  const editor = createCodeEditor(editorBox, {
    doc: item.text, language: kind === "algorithm" ? "python" : "yaml", label: `${TITLES[kind]} source`,
    onChange: () => {
      if (!dirty) {
        dirty = true;
        drawHead();
      }
      check();
    },
  });

  const upload = h("input", { type: "file", accept: kind === "algorithm" ? ".py,text/x-python" : ".yaml,.yml", style: "display:none",
    on: { change: async (ev: Event) => {
      const f = (ev.target as HTMLInputElement).files?.[0];
      if (!f) return;
      editor.set(await f.text());
      note.value ||= `uploaded ${f.name}`;
      (ev.target as HTMLInputElement).value = "";
    } } });

  async function doSave() {
    const text = editor.get();
    const saved = await save({ ...item!, id: item!.library ? undefined : item!.id, kind, text,
      name: nameOf(kind, text, item!.name), from: item!.library ? item!.id : item!.from }, note.value);
    dirty = false;
    note.value = "";
    if (saved.id !== item!.id) {
      location.hash = `#/${kind}/${saved.id}`;
      return;
    }
    item = saved;
    drawHead();
    await drawHistory();
  }

  async function drawHistory() {
    const versions = await versionsOf(item!);
    history.replaceChildren(versionsPanel(versions, () => editor.get(), (text, v) => {
      editor.set(text);
      note.value = `restored v${v.n}`;
    }));
  }

  function drawHead() {
    const versions = item!.versions ?? [];
    const current = versions[versions.length - 1];
    head.replaceChildren(h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), ` / ${TITLES[kind]}`,
          item!.library ? h("span", { class: "tag", style: "margin-left:8px" }, `library · ${item!.file}`) : null,
          current ? h("span", { class: "tag mine", style: "margin-left:8px" }, `v${current.n}`) : null,
          dirty ? h("span", { class: "tag mine", style: "margin-left:8px" }, "unsaved changes") : null),
        h("h1", null, nameOf(kind, editor.get(), item!.name))),
      h("div", { class: "row" },
        h("button", { on: { click: () => upload.click() } }, `Upload ${ext}`), upload,
        h("button", { on: { click: () => download(`${nameOf(kind, editor.get(), kind).replace(/\W+/g, "_")}${ext}`, editor.get()) } }, "Download"),
        kind !== "score" ? h("a", { class: "btn", href: `#/run?${kind}=${encodeURIComponent(item!.id)}` }, "Run with it") : null)));
  }

  const check = debounce(async () => {
    const text = editor.get();
    try {
      if (kind === "algorithm") {
        const r = await editorEngine().call("check_algorithm", text, "algorithm.py");
        status.replaceChildren(h("div", { class: "msg ok" }, icon("ok"),
          `Loads fine: "${r.name}" · supports ${r.supports.join(", ") || "?"} · #${r.code_hash.slice(0, 8)}`));
      } else if (kind === "score") {
        const r = await editorEngine().call("check_score_profile", text);
        status.replaceChildren(h("div", { class: "msg ok" }, icon("ok"),
          `Valid score profile "${r.name}": ${r.metrics.join(", ")}${r.penalties.length ? ` · penalties: ${r.penalties.join(", ")}` : ""}${r.custom ? " · custom Python" : ""}`));
      } else {
        const b = await get(buildingSel.value);
        const r = await editorEngine().call("validate", b ? b.text : "", text);
        const s = r.scenario;
        const window = s.model === "population" ? `${clock(s.window_start)}–${clock(s.window_start + s.duration_s)}` : `${s.duration_s} s`;
        status.replaceChildren(h("div", { class: "msg ok" }, icon("ok"),
          `Valid with "${b?.name}": ${s.model} model, ${window}, ${s.replications} replications, seed ${s.seed}, score ${s.score_profile}`));
      }
    } catch (e: any) {
      status.replaceChildren(h("div", { class: "msg error" }, icon("error"), h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message)));
    }
  }, 500);
  buildingSel.addEventListener("change", check);

  const help = kind === "algorithm"
    ? h("details", null, h("summary", null, "How to write an algorithm"),
        h("div", { class: "small", style: "margin-top:8px" },
          h("p", null, "Subclass ", h("code", null, "Controller"), " and override the hooks you need. Return ",
            h("code", null, "{car_id: Command}"), " or ", h("code", null, "{car_id: [Command, …]}"), "."),
          h("p", null, h("b", null, "Commands: "), h("code", null, "add_stop(f)"), ", ", h("code", null, "remove_stop(f)"), ", ",
            h("code", null, "go_to(f)"), ", ", h("code", null, "park(f)"), "."),
          h("p", null, h("b", null, "Hooks: "), "on_tick, assign (keypad), next_stop, resolve_code (* codes), on_hall_call, ",
            "on_car_arrived, on_car_idle, on_mode_changed, on_breakdown, on_repair."),
          h("p", null, "The engine enforces capacity, served floors and braking; invalid requests are counted, never crash the run.")))
    : kind === "score"
      ? h("div", { class: "small" },
          h("p", null, h("b", null, "The score goes from 0 to 100, and higher is better."), " Penalties can push it below 0."),
          h("ul", { style: "margin:0 0 6px;padding-left:18px" },
            h("li", null, "Each metric gets 100 points at ", h("code", null, "target"), " and 0 at ", h("code", null, "worst"),
              ", in a straight line between them."),
            h("li", null, h("b", null, "Lower is better"), " (waiting times, distance, refusals…): put the small value in ",
              h("code", null, "target"), " and the large one in ", h("code", null, "worst"), ", e.g. ", h("code", null, "{ metric: wait_avg, target: 25, worst: 120 }"), "."),
            h("li", null, h("b", null, "Higher is better"), " (e.g. ", h("code", null, "served"), "): put the large value in ", h("code", null, "target"), "."),
            h("li", null, h("code", null, "weight"), " sets how much each metric counts; ", h("code", null, "penalties"),
              " subtract ", h("code", null, "per_unit"), " points for each unit (e.g. per person never delivered).")),
          h("p", { class: "muted" }, "Saved results can be re-scored with any profile, and leaderboards use them too."))
      : h("div", { class: "row small" }, h("span", { class: "muted" }, "Check against building"), buildingSel);

  root.replaceChildren(head,
    h("section", { class: "card" }, help,
      h("div", { class: "editor-toolbar", style: "margin-top:10px" }, note,
        h("button", { class: "primary", on: { click: doSave } }, item.library ? "Save as my copy" : "Save new version")),
      editorBox, status),
    h("section", { class: "card" }, h("h2", null, "Versions"), history));
  drawHead();
  await drawHistory();
  check();
}

export const renderScenario = (root: HTMLElement, id: string) => render(root, id, "scenario");
export const renderAlgorithm = (root: HTMLElement, id: string) => render(root, id, "algorithm");
export const renderScore = (root: HTMLElement, id: string) => render(root, id, "score");

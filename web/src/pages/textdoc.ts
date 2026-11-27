// Scenario (YAML) and algorithm (Python) editors: a text area checked by the Python engine.
// (A full code editor comes in phase 5.)
import { load } from "js-yaml";
import { clock, debounce, download, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { setDirtyCheck } from "../guard";
import { get, list, save } from "../storage/repo";

type Kind = "scenario" | "algorithm";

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
  if (!item || item.kind !== kind) throw new Error(`${kind} not found`);
  let dirty = false;
  setDirtyCheck(() => dirty);
  const buildings = kind === "scenario" ? await list("building") : [];
  const ta = h("textarea", { class: "code", spellcheck: false, value: item.text, "aria-label": `${kind} source` });
  ta.addEventListener("keydown", (ev) => {      // Tab inserts spaces instead of leaving the editor
    if (ev.key !== "Tab" || ev.shiftKey) return;
    ev.preventDefault();
    const { selectionStart: a, selectionEnd: b } = ta;
    ta.setRangeText(kind === "algorithm" ? "    " : "  ", a, b, "end");
    ta.dispatchEvent(new Event("input"));
  });
  const status = h("div");
  const head = h("div");
  const buildingSel = h("select", { "aria-label": "Building to check against" },
    buildings.map((b) => h("option", { value: b.id }, `${b.name}${b.library ? " (library)" : ""}`)));

  const drawHead = () => head.replaceChildren(h("div", { class: "page-head" },
    h("div", { class: "grow" },
      h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), ` / ${kind === "scenario" ? "Scenario" : "Algorithm"}`,
        item!.library ? h("span", { class: "tag", style: "margin-left:8px" }, `library · ${item!.file}`) : null,
        dirty ? h("span", { class: "tag mine", style: "margin-left:8px" }, "unsaved changes") : null),
      h("h1", null, nameOf(kind, ta.value, item!.name))),
    h("div", { class: "row" },
      h("button", { on: { click: () => download(kind === "algorithm" ? "algorithm.py" : "scenario.yaml", ta.value) } }, "Download"),
      h("a", { class: "btn", href: `#/run?${kind}=${encodeURIComponent(item!.id)}` }, "Run with it"),
      h("button", { class: "primary", on: { click: async () => {
        const saved = await save({ ...item!, id: item!.library ? undefined : item!.id, kind, text: ta.value,
          name: nameOf(kind, ta.value, item!.name), from: item!.library ? item!.id : item!.from });
        dirty = false;
        if (saved.id !== item!.id) {
          location.hash = `#/${kind}/${saved.id}`;
          return;
        }
        item = saved;
        drawHead();
      } } }, item!.library ? "Save as my copy" : "Save"))));

  const check = debounce(async () => {
    try {
      if (kind === "algorithm") {
        const r = await editorEngine().call("check_algorithm", ta.value, "algorithm.py");
        status.replaceChildren(h("div", { class: "msg ok" }, icon("ok"),
          `Loads fine: "${r.name}" · supports ${r.supports.join(", ") || "?"} · #${r.code_hash.slice(0, 8)}`));
      } else {
        const b = await get(buildingSel.value);
        const r = await editorEngine().call("validate", b ? b.text : "", ta.value);
        const s = r.scenario;
        const window = s.model === "population"
          ? `${clock(s.window_start)}–${clock(s.window_start + s.duration_s)}` : `${s.duration_s} s`;
        status.replaceChildren(h("div", { class: "msg ok" }, icon("ok"),
          `Valid with "${b?.name}": ${s.model} model, ${window}, ${s.replications} replications, seed ${s.seed}, score ${s.score_profile}`));
      }
    } catch (e: any) {
      status.replaceChildren(h("div", { class: "msg error" }, icon("error"), h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message)));
    }
  }, 500);
  ta.addEventListener("input", () => {
    if (!dirty) {
      dirty = true;
      drawHead();
    }
    check();
  });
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
    : h("div", { class: "row small" }, h("span", { class: "muted" }, "Check against building"), buildingSel);

  root.replaceChildren(head, h("section", { class: "card" }, help, h("div", { style: "margin-top:10px" }, ta), status));
  drawHead();
  check();
}

export const renderScenario = (root: HTMLElement, id: string) => render(root, id, "scenario");
export const renderAlgorithm = (root: HTMLElement, id: string) => render(root, id, "algorithm");

import { dump, load } from "js-yaml";
import { debounce, download, fmt, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { compressGroups, expandGroups, FloorSetting, formatFloorSet, parseFloorSet } from "../floors";
import { setDirtyCheck } from "../guard";
import { get, Item, save, versionsOf } from "../storage/repo";
import { versionsPanel } from "../components/versions";

const CALL_MODES = [
  ["up_down", "Up/down buttons"],
  ["keypad", "Keypad (destination)"],
  ["hybrid", "Hybrid (keypad at lobby/basements)"],
];
const USES = [["passengers", "People"], ["freight", "Freight only"], ["both", "People + freight"]];
const ELEVATOR_FIELDS: { key: string; label: string; step: string; def: number }[] = [
  { key: "capacity", label: "Capacity", step: "1", def: 13 },
  { key: "speed_mps", label: "Speed m/s", step: "0.1", def: 2.5 },
  { key: "acceleration_mps2", label: "Accel m/s²", step: "0.1", def: 1.0 },
  { key: "door_open_s", label: "Door open s", step: "0.1", def: 2.0 },
  { key: "door_close_s", label: "Door close s", step: "0.1", def: 2.0 },
  { key: "boarding_s_per_person", label: "Boarding s/pers.", step: "0.1", def: 1.2 },
];

let profileNames: string[] | null = null;

export async function renderBuilding(root: HTMLElement, id: string) {
  const item = await get(id);
  if (!item || item.kind !== "building") throw new Error("Building not found");
  if (!profileNames) {
    try {
      const info = await editorEngine().call("info");
      profileNames = info.usage_profiles.map((p: any) => p.name);
    } catch {
      profileNames = ["office", "lobby", "parking", "restaurant", "residential", "gym"];
    }
  }
  new BuildingEditor(root, item).mount();
}

class BuildingEditor {
  doc: any;
  map = new Map<number, FloorSetting>();
  selected = new Set<number>();
  anchor: number | null = null;
  tab: "form" | "yaml" | "history" = "form";
  dirty = false;
  validation: any = null;
  el: Record<string, HTMLElement> = {};
  painting: { value: boolean; e: any; last: number } | null = null;
  restoredFrom: number | null = null;

  constructor(private root: HTMLElement, private item: Item) {
    this.doc = this.parse(item.text);
  }

  parse(text: string) {
    const doc: any = load(text) ?? {};
    if (typeof doc.floors === "number") doc.floors = { lowest: 0, highest: doc.floors - 1 };
    doc.floors ??= { lowest: 0, highest: 9 };
    doc.wings ??= [];
    for (const w of doc.wings) w.elevators ??= [];
    this.map = expandGroups(doc.floor_groups, this.lo(doc), this.hi(doc));
    return doc;
  }

  lo(doc = this.doc) { return Number(doc.floors.lowest ?? 0); }
  hi(doc = this.doc) { return Number(doc.floors.highest); }
  floors() { const out = []; for (let f = this.hi(); f >= this.lo(); f--) out.push(f); return out; }
  elevators() { return this.doc.wings.flatMap((w: any) => w.elevators.map((e: any) => ({ wing: w, e }))); }
  profiles() { return [...new Set([...(profileNames ?? []), ...Object.keys(this.doc.profiles ?? {})])].sort(); }

  mount() {
    setDirtyCheck(() => this.dirty);
    for (const k of ["head", "status", "body"]) this.el[k] = h("div");
    this.root.replaceChildren(this.el.head, this.el.status, this.el.body);
    this.renderHead();
    this.renderBody();
    this.validate();
  }

  /** Model changed. `parts` = sections to redraw (the one being typed in is left alone). */
  changed(parts: string[] = ["matrix", "floors"]) {
    this.doc.floor_groups = compressGroups(this.map);
    if (!this.doc.floor_groups.length) delete this.doc.floor_groups;
    if (!this.dirty) {
      this.dirty = true;
      this.renderHead();
    }
    for (const p of parts) this.redraw(p);
    this.validate();
  }

  redraw(part: string) {
    const fn = { general: this.general, wings: this.wings, access: this.access, matrix: this.matrix, floors: this.floorsSection, all: null }[part];
    if (part === "all") return this.renderBody();
    const target = this.el[part];
    if (!fn || !target) return;
    // keep keyboard focus on the same field across redraws
    const active = document.activeElement as HTMLElement | null;
    const label = active && target.contains(active) ? active.getAttribute("aria-label") : null;
    target.replaceChildren(...fn.call(this));
    if (label) (target.querySelector(`[aria-label="${CSS.escape(label)}"]`) as HTMLElement | null)?.focus({ preventScroll: true });
  }

  validate = debounce(async () => {
    try {
      this.validation = await editorEngine().call("validate", JSON.stringify(this.doc));
    } catch (e: any) {
      this.validation = { error: e.message };
    }
    this.renderStatus();
    this.redraw("floors");
  }, 300);

  // ------------------------------------------------------------------ header & status
  renderHead() {
    const lib = this.item.library;
    const name = h("input", { class: "wide", value: this.doc.name ?? "", "aria-label": "Building name",
      style: "font-size:20px;font-weight:700;border-color:transparent;background:transparent;padding:2px 4px",
      on: { change: (ev: Event) => { this.doc.name = (ev.target as HTMLInputElement).value; this.changed([]); } } });
    this.el.head.replaceChildren(h("div", { class: "page-head" },
      h("div", { class: "grow" },
        h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), " / Building",
          lib ? h("span", { class: "tag", style: "margin-left:8px" }, `library · ${this.item.file}`) : null,
          this.item.versions?.length ? h("span", { class: "tag mine", style: "margin-left:8px" }, `v${this.item.versions[this.item.versions.length - 1].n}`) : null,
          this.dirty ? h("span", { class: "tag mine", style: "margin-left:8px" }, "unsaved changes") : null),
        name),
      h("div", { class: "row" },
        h("button", { on: { click: () => download(`${(this.doc.name || "building").replace(/\W+/g, "_")}.yaml`, this.yaml()) } }, "Download YAML"),
        h("a", { class: "btn", href: `#/run?building=${encodeURIComponent(this.item.id)}` }, "Run with it"),
        h("button", { class: "primary", on: { click: () => this.save() } }, lib ? "Save as my copy" : "Save new version"),
      )));
  }

  renderStatus() {
    const v = this.validation;
    const out: HTMLElement[] = [];
    if (v?.error) out.push(h("div", { class: "msg error" }, icon("error"), h("span", null, h("b", null, "Not valid: "), v.error)));
    else if (v) {
      for (const w of v.warnings) out.push(h("div", { class: "msg warn" }, icon("warn"), h("span", null, h("b", null, "Warning: "), w)));
      if (!v.warnings.length) out.push(h("div", { class: "msg ok" }, icon("ok"), "Valid building (checked by the Python engine)"));
    }
    this.el.status.replaceChildren(...out);
  }

  yaml() { return dump(this.doc, { noRefs: true }); }

  async save() {
    const it = await save({ ...this.item, id: this.item.library ? undefined : this.item.id, kind: "building",
      name: this.doc.name || "Unnamed building", text: this.yaml(), from: this.item.library ? this.item.id : this.item.from },
      this.restoredFrom ? `restored v${this.restoredFrom}` : undefined);
    this.restoredFrom = null;
    this.dirty = false;
    if (it.id !== this.item.id) {
      location.hash = `#/building/${it.id}`;
      return;
    }
    this.item = it;
    this.renderHead();
  }

  // ------------------------------------------------------------------ body
  renderBody() {
    const tabs = h("div", { class: "tabs" },
      h("button", { class: this.tab === "form" ? "active" : "", on: { click: () => { this.tab = "form"; this.renderBody(); } } }, "Editor"),
      h("button", { class: this.tab === "yaml" ? "active" : "", on: { click: () => { this.tab = "yaml"; this.renderBody(); } } }, "YAML (advanced)"),
      h("button", { class: this.tab === "history" ? "active" : "", on: { click: () => { this.tab = "history"; this.renderBody(); } } }, "Versions"));
    if (this.tab === "yaml") return this.el.body.replaceChildren(tabs, this.yamlTab());
    if (this.tab === "history") {
      const box = h("section", { class: "card" }, h("p", { class: "muted" }, "Loading…"));
      this.el.body.replaceChildren(tabs, box);
      versionsOf(this.item).then((vs) => box.replaceChildren(
        h("p", { class: "small muted" }, "Every save that changes the building is kept. Results remember the exact version they ran on."),
        versionsPanel(vs, () => this.yaml(), (text, v) => {
          this.doc = this.parse(text);
          this.tab = "form";
          this.changed(["all"]);
          this.restoredFrom = v.n;
        })));
      return;
    }
    for (const k of ["general", "wings", "access", "matrix", "floors"]) this.el[k] = h("div");
    this.el.body.replaceChildren(tabs,
      h("section", { class: "card" }, h("h2", null, "Floors"), this.el.general),
      h("section", { class: "card" }, h("h2", null, "Wings and elevators"), this.el.wings),
      h("section", { class: "card" }, h("h2", null, "Sky lobbies and restricted floors"), this.el.access),
      h("section", { class: "card" }, h("h2", null, "Served floors"),
        h("p", { class: "small muted" }, "Click a cell to toggle whether an elevator stops at a floor, or drag to paint several."),
        h("div", { class: "table-wrap" }, this.el.matrix)),
      h("section", { class: "card" }, h("h2", null, "Population and usage per floor"),
        h("p", { class: "small muted" }, "Select floors (shift-click for a range), then set their usage profile or population in one go. ",
          h("b", null, "auto"), " shares whatever is left of the normal capacity."),
        this.el.floors));
    for (const k of ["general", "wings", "access", "matrix", "floors"]) this.redraw(k);
  }

  yamlTab() {
    const ta = h("textarea", { class: "code", spellcheck: false, value: this.yaml() });
    const err = h("div");
    return h("section", { class: "card" },
      h("p", { class: "small muted" }, "Everything the form doesn't show lives here: keypads and special codes (",
        h("code", null, "keypads:"), "), elevator defaults, inline usage profiles (", h("code", null, "profiles:"),
        "). Comments are not kept."),
      ta, err,
      h("div", { class: "row", style: "margin-top:8px" },
        h("button", { class: "primary", on: { click: () => {
          try {
            this.doc = this.parse(ta.value);
            this.tab = "form";
            this.changed(["all"]);
          } catch (e: any) {
            err.replaceChildren(h("div", { class: "msg error" }, icon("error"), `YAML error: ${e.message}`));
          }
        } } }, "Apply and go back to the editor")));
  }

  num(value: any, onChange: (v: number | undefined) => void, attrs: any = {}) {
    return h("input", { type: "number", value: value ?? "", ...attrs, on: { change: (ev: Event) => {
      const t = (ev.target as HTMLInputElement).value;
      onChange(t === "" ? undefined : Number(t));
    } } });
  }

  general() {
    const d = this.doc;
    const setRange = (key: "lowest" | "highest", v: number | undefined) => {
      if (v === undefined) return;
      const old = this.map;
      d.floors[key] = Math.round(v);
      this.map = new Map();
      for (let f = this.lo(); f <= this.hi(); f++) this.map.set(f, old.get(f) ?? {});
      this.selected.clear();
      this.changed(["matrix", "floors"]);
    };
    return [h("div", { class: "fields" },
      h("label", { class: "field" }, "Lowest floor", this.num(d.floors.lowest, (v) => setRange("lowest", v), { step: 1, title: "Negative = basements" })),
      h("label", { class: "field" }, "Highest floor", this.num(d.floors.highest, (v) => setRange("highest", v), { step: 1 })),
      h("label", { class: "field" }, "Floor height (m)", this.num(d.floor_height_m, (v) => { v === undefined ? delete d.floor_height_m : (d.floor_height_m = v); this.changed([]); }, { step: 0.1, placeholder: "3.5" })),
      h("label", { class: "field" }, "Normal capacity (people)", this.num(d.normal_capacity, (v) => { v === undefined ? delete d.normal_capacity : (d.normal_capacity = v); this.changed(["floors"]); }, { step: 1, min: 0 })),
      h("label", { class: "field" }, "Lobby floors", h("input", { class: "mono", value: d.lobby_floors ?? "", placeholder: "floors with profile 'lobby'",
        on: { change: (ev: Event) => { const t = (ev.target as HTMLInputElement).value.trim(); t ? (d.lobby_floors = t) : delete d.lobby_floors; this.changed(["matrix", "floors"]); } } })),
    )];
  }

  wings() {
    const d = this.doc;
    d.defaults ??= {};
    const keypads = ["standard", ...Object.keys(d.keypads ?? {}).filter((k) => k !== "standard")];
    const defaultsRow = h("details", { style: "margin-bottom:12px" },
      h("summary", null, "Defaults for all elevators"),
      h("div", { class: "fields", style: "margin-top:8px" }, ELEVATOR_FIELDS.map((f) =>
        h("label", { class: "field" }, f.label, this.num(d.defaults[f.key], (v) => {
          v === undefined ? delete d.defaults[f.key] : (d.defaults[f.key] = v);
          this.changed(["wings"]);
        }, { step: f.step, placeholder: String(f.def) })))));
    const wingCards = d.wings.map((w: any, wi: number) => {
      const rows = w.elevators.map((e: any, ei: number) => h("tr", null,
        h("td", null, h("input", { class: "id mono", value: e.id ?? "", "aria-label": `Id of elevator ${ei + 1} in wing ${wi + 1}`,
          on: { change: (ev: Event) => { e.id = (ev.target as HTMLInputElement).value.trim(); this.changed(["matrix", "floors"]); } } })),
        ...ELEVATOR_FIELDS.map((f) => h("td", null, this.num(e[f.key], (v) => {
          v === undefined ? delete e[f.key] : (e[f.key] = v);
          this.changed([]);
        }, { step: f.step, placeholder: String(d.defaults[f.key] ?? f.def), "aria-label": `${f.label} of elevator ${ei + 1} in wing ${wi + 1}` }))),
        h("td", null, h("input", { class: "served", value: e.served_floors ?? "all", "aria-label": `Served floors of elevator ${ei + 1} in wing ${wi + 1}`,
          on: { change: (ev: Event) => { e.served_floors = (ev.target as HTMLInputElement).value.trim() || "all"; this.changed(["matrix", "floors"]); } } })),
        h("td", null, this.num(e.start_floor, (v) => { v === undefined ? delete e.start_floor : (e.start_floor = v); this.changed([]); },
          { step: 1, placeholder: "lobby", class: "narrow", "aria-label": `Start floor of elevator ${ei + 1} in wing ${wi + 1}` })),
        h("td", null, h("select", { "aria-label": `What elevator ${ei + 1} in wing ${wi + 1} carries`, on: { change: (ev: Event) => {
          const v = (ev.target as HTMLSelectElement).value;
          v === "passengers" ? delete e.use : (e.use = v);
          this.changed(["matrix"]);
        } } }, USES.map(([v, label]) => h("option", { value: v, selected: (e.use ?? "passengers") === v }, label)))),
        h("td", null, h("button", { class: "small ghost danger", title: "Remove elevator", on: { click: () => {
          w.elevators.splice(ei, 1);
          this.changed(["wings", "matrix", "floors"]);
        } } }, "Remove")),
      ));
      return h("div", { class: "wing" },
        h("div", { class: "head" },
          h("label", { class: "field" }, "Wing id", h("input", { class: "narrow mono", value: w.id ?? "",
            on: { change: (ev: Event) => { w.id = (ev.target as HTMLInputElement).value.trim(); this.changed(["matrix"]); } } })),
          h("label", { class: "field" }, "Call mode", h("select", { on: { change: (ev: Event) => {
            w.call_mode = (ev.target as HTMLSelectElement).value;
            this.changed(["wings"]);
          } } }, CALL_MODES.map(([v, label]) => h("option", { value: v, selected: (w.call_mode ?? "up_down") === v }, label)))),
          (w.call_mode === "keypad" || w.call_mode === "hybrid") && h("label", { class: "field" }, "Keypad",
            h("select", { on: { change: (ev: Event) => { w.keypad = (ev.target as HTMLSelectElement).value; this.changed([]); } } },
              keypads.map((k) => h("option", { value: k, selected: (w.keypad ?? "standard") === k }, k)))),
          w.call_mode === "hybrid" && h("label", { class: "field" }, "Keypad floors", h("input", { class: "mono", value: w.keypad_floors ?? "",
            placeholder: "lobby + basements", on: { change: (ev: Event) => {
              const t = (ev.target as HTMLInputElement).value.trim(); t ? (w.keypad_floors = t) : delete w.keypad_floors; this.changed([]);
            } } })),
          h("div", { style: "flex:1" }),
          h("button", { class: "small", on: { click: () => {
            const n = w.elevators.length + 1;
            w.elevators.push({ id: `${w.id ?? "E"}${n}`, served_floors: "all" });
            this.changed(["wings", "matrix", "floors"]);
          } } }, "+ Elevator"),
          h("button", { class: "small ghost danger", on: { click: () => {
            if (!confirm(`Remove wing ${w.id} and its ${w.elevators.length} elevators?`)) return;
            d.wings.splice(wi, 1);
            this.changed(["wings", "matrix", "floors"]);
          } } }, "Remove wing")),
        h("div", { class: "table-wrap" }, h("table", null,
          h("thead", null, h("tr", null, h("th", null, "Id"), ...ELEVATOR_FIELDS.map((f) => h("th", null, f.label)),
            h("th", null, "Served floors"), h("th", null, "Start"), h("th", { title: "Freight rides alone and only in freight or people + freight elevators" }, "Carries"), h("th"))),
          h("tbody", null, rows.length ? rows : h("tr", null, h("td", { colspan: 11, class: "empty" }, "No elevators yet"))))),
      );
    });
    return [defaultsRow, ...wingCards, h("button", { on: { click: () => {
      const used = new Set(d.wings.map((w: any) => w.id));
      let c = 65;
      while (used.has(String.fromCharCode(c))) c++;
      const wid = String.fromCharCode(c);
      d.wings.push({ id: wid, call_mode: "up_down", elevators: [{ id: `${wid}1`, served_floors: "all" }] });
      this.changed(["wings", "matrix", "floors"]);
    } } }, "+ Wing")];
  }

  /** Sky lobbies (transfer floors) and badge-only floors. */
  access() {
    const d = this.doc;
    const text = (value: any, label: string, placeholder: string, set: (t: string) => void, cls = "mono") =>
      h("input", { class: cls, value: value ?? "", placeholder, "aria-label": label,
        on: { change: (ev: Event) => set((ev.target as HTMLInputElement).value.trim()) } });
    const zones: any[] = d.restricted_floors ?? [];
    const zoneRows = zones.map((z: any, i: number) => h("tr", null,
      h("td", null, text(z.floors, `Restricted floors ${i + 1}`, "e.g. 28..29", (t) => { z.floors = t; this.changed(["matrix"]); })),
      h("td", null, text(z.access, `Who may go to restricted zone ${i + 1}`, "its own floors", (t) => { t ? (z.access = t) : delete z.access; this.changed([]); })),
      h("td", null, text(Array.isArray(z.elevators) ? z.elevators.join(", ") : z.elevators, `Elevators stopping at restricted zone ${i + 1}`, "all that serve it",
        (t) => { t ? (z.elevators = t.split(/[\s,]+/).filter(Boolean)) : delete z.elevators; this.changed(["matrix"]); })),
      h("td", null, h("input", { type: "checkbox", checked: z.visitors !== false, "aria-label": `Visitors allowed in restricted zone ${i + 1}`,
        on: { change: (ev: Event) => { (ev.target as HTMLInputElement).checked ? delete z.visitors : (z.visitors = false); this.changed([]); } } })),
      h("td", null, h("button", { class: "small ghost danger", on: { click: () => {
        zones.splice(i, 1);
        if (!zones.length) delete d.restricted_floors;
        this.changed(["access", "matrix"]);
      } } }, "Remove"))));
    return [
      h("div", { class: "fields" },
        h("label", { class: "field", title: "Floors where people may change elevators when no single elevator goes all the way" },
          "Transfer floors (sky lobbies)", text(d.transfer_floors, "Transfer floors", "none, e.g. 0,20",
            (t) => { t ? (d.transfer_floors = t) : delete d.transfer_floors; this.changed([]); })),
        h("label", { class: "field" }, "Walk between elevators (s)", this.num(d.transfer_walk_s, (v) => {
          v === undefined ? delete d.transfer_walk_s : (d.transfer_walk_s = v); this.changed([]);
        }, { step: 1, min: 0, placeholder: "20", "aria-label": "Transfer walk seconds" }))),
      h("p", { class: "small muted" }, "With transfer floors, a trip no single elevator can make goes in legs (e.g. lobby → sky lobby → floor 30). ",
        "Waiting time counts every leg."),
      h("h3", { style: "margin-top:12px" }, "Restricted floors"),
      h("p", { class: "small muted" }, "Badge-only floors: only people from the “who may go” floors travel there, and only the listed elevators stop there."),
      zones.length ? h("div", { class: "table-wrap" }, h("table", null,
        h("thead", null, h("tr", null, h("th", null, "Floors"), h("th", null, "Who may go (home floors)"), h("th", null, "Elevators that stop"),
          h("th", null, "Visitors"), h("th"))),
        h("tbody", null, zoneRows))) : null,
      h("button", { class: "small", style: "margin-top:8px", on: { click: () => {
        (d.restricted_floors ??= []).push({ floors: String(this.hi()) });
        this.changed(["access", "matrix"]);
      } } }, "+ Restricted zone"),
    ];
  }

  served(e: any): Set<number> {
    return new Set(parseFloorSet(e.served_floors ?? "all", this.lo(), this.hi()));
  }

  setServed(e: any, set: Set<number>) {
    const all = this.hi() - this.lo() + 1;
    e.served_floors = set.size === all ? "all" : formatFloorSet(set);
  }

  matrix() {
    const cars = this.elevators();
    if (!cars.length) return [h("p", { class: "empty" }, "Add an elevator first.")];
    const lobby = new Set(this.validation?.building?.lobby_floors ?? []);
    const header1 = h("tr", null, h("th"), ...this.doc.wings.flatMap((w: any, i: number) => [
      i ? h("th", { class: "gap" }) : null,
      h("th", { class: "wing-label", colspan: w.elevators.length }, `Wing ${w.id}`),
    ]));
    const header2 = h("tr", null, h("th"), ...this.doc.wings.flatMap((w: any, i: number) => [
      i ? h("th", { class: "gap" }) : null,
      ...w.elevators.map((e: any) => h("th", { class: "car" }, e.id)),
    ]));
    const cells = new Map<string, HTMLElement>();
    const paint = (e: any, f: number, value: boolean) => {
      const set = sets.get(e)!;
      value ? set.add(f) : set.delete(f);
      const cell = cells.get(`${e.id}|${f}`);
      cell?.classList.toggle("on", value);
      cell?.setAttribute("aria-checked", String(value));
      this.setServed(e, set);
    };
    const sets = new Map<any, Set<number>>(cars.map(({ e }: any) => [e, this.served(e)] as [any, Set<number>]));
    const stop = () => {
      if (!this.painting) return;
      this.painting = null;
      window.removeEventListener("pointerup", stop);
      this.changed(["wings", "floors"]);
    };
    const body = this.floors().map((f) => h("tr", { class: lobby.has(f) ? "lobby" : "" },
      h("th", { class: "floor" }, String(f)),
      ...this.doc.wings.flatMap((w: any, i: number) => [
        i ? h("td", { class: "gap" }) : null,
        ...w.elevators.map((e: any) => {
          const set = sets.get(e)!;
          const cell = h("td", { class: set.has(f) ? "cell on" : "cell", title: `${e.id} · floor ${f}`,
            role: "checkbox", "aria-checked": String(set.has(f)), "aria-label": `${e.id} stops at floor ${f}` });
          cells.set(`${e.id}|${f}`, cell);
          cell.addEventListener("pointerdown", (ev) => {
            ev.preventDefault();
            (ev.target as Element).releasePointerCapture?.((ev as PointerEvent).pointerId);
            this.painting = { value: !set.has(f), e, last: f };
            paint(e, f, this.painting.value);
            window.addEventListener("pointerup", stop);
          });
          cell.addEventListener("pointerenter", () => {
            const p = this.painting;
            if (!p) return;
            // fill every floor between the last painted cell and this one (fast drags skip cells)
            const from = p.e === e ? p.last : f;
            for (let x = Math.min(from, f); x <= Math.max(from, f); x++) paint(e, x, p.value);
            p.e = e;
            p.last = f;
          });
          return cell;
        }),
      ]),
    ));
    return [h("table", { class: "matrix" }, h("thead", null, header1, header2), h("tbody", null, body))];
  }

  floorsSection() {
    const v = this.validation?.building;
    const effective = new Map<number, any>((v?.floors ?? []).map((x: any) => [x.floor, x]));
    const sel = this.selected;
    const profiles = this.profiles();
    const apply = (fn: (s: FloorSetting) => FloorSetting) => {
      for (const f of sel) this.map.set(f, fn({ ...this.map.get(f) }));
      this.changed(["floors"]);
    };
    const profileSel = h("select", null, h("option", { value: "" }, "(no profile)"), profiles.map((p) => h("option", { value: p }, p)));
    const popInput = h("input", { class: "pop", placeholder: "people", "aria-label": "Population per floor" });
    const spreadInput = h("input", { type: "number", min: 0, placeholder: "total", "aria-label": "Total people to spread" });
    const rangeInput = h("input", { class: "narrow mono", placeholder: "2..15", "aria-label": "Floor range" });
    const batch = h("div", { class: "batchbar" }, h("div", { class: "row" },
      h("b", null, sel.size ? `${sel.size} floor${sel.size > 1 ? "s" : ""} selected` : "No floors selected"),
      h("span", { class: "muted" }, "·"),
      h("span", null, "Select"),
      rangeInput,
      h("button", { class: "small", on: { click: () => {
        const fs = parseFloorSet(rangeInput.value, this.lo(), this.hi());
        fs.forEach((f) => sel.add(f));
        this.redraw("floors");
      } } }, "Add"),
      h("button", { class: "small", on: { click: () => { this.floors().forEach((f) => sel.add(f)); this.redraw("floors"); } } }, "All"),
      h("button", { class: "small", on: { click: () => { sel.clear(); this.redraw("floors"); } } }, "None"),
    ), sel.size ? h("div", { class: "row", style: "margin-top:6px" },
      profileSel,
      h("button", { class: "small primary", on: { click: () => apply((s) => ({ ...s, profile: profileSel.value || undefined })) } }, "Set profile"),
      h("span", { class: "muted" }, "·"),
      popInput,
      h("button", { class: "small primary", on: { click: () => {
        const t = popInput.value.trim().toLowerCase();
        if (t !== "auto" && !/^\d+$/.test(t)) return alert("Population must be a whole number or 'auto'.");
        apply((s) => ({ ...s, population: t === "auto" ? "auto" : Number(t) }));
      } } }, "Set people per floor"),
      h("button", { class: "small", on: { click: () => apply((s) => ({ ...s, population: "auto" })) } }, "auto"),
      h("span", { class: "muted" }, "·"),
      spreadInput,
      h("button", { class: "small", title: "Split this many people evenly over the selected floors", on: { click: () => {
        const total = Number(spreadInput.value);
        if (!Number.isFinite(total) || total < 0) return;
        const fs = [...sel].sort((a, b) => a - b);
        const each = Math.floor(total / fs.length);
        let extra = total - each * fs.length;
        for (const f of fs) this.map.set(f, { ...this.map.get(f), population: each + (extra-- > 0 ? 1 : 0) });
        this.changed(["floors"]);
      } } }, "Spread evenly"),
    ) : null);

    const toggle = (f: number, ev: MouseEvent) => {
      if (ev.shiftKey && this.anchor !== null) {
        const [a, b] = [Math.min(this.anchor, f), Math.max(this.anchor, f)];
        for (let x = a; x <= b; x++) sel.add(x);
      } else {
        sel.has(f) ? sel.delete(f) : sel.add(f);
        this.anchor = f;
      }
      this.redraw("floors");
    };
    const lobby = new Set(v?.lobby_floors ?? []);
    const maxPop = Math.max(1, ...[...effective.values()].map((x: any) => x.population));
    const rows = this.floors().map((f) => {
      const s = this.map.get(f) ?? {};
      const eff = effective.get(f);
      return h("tr", { class: sel.has(f) ? "selected" : "" },
        h("td", null, h("input", { type: "checkbox", checked: sel.has(f), "aria-label": `Select floor ${f}`,
          on: { click: (ev: MouseEvent) => { ev.preventDefault(); toggle(f, ev); } } })),
        h("td", { class: "num mono", style: "cursor:pointer", on: { click: (ev: MouseEvent) => toggle(f, ev) } },
          String(f), lobby.has(f) ? h("span", { class: "tag", style: "margin-left:6px" }, "lobby") : null,
          f < 0 ? h("span", { class: "tag", style: "margin-left:6px" }, "basement") : null),
        h("td", null, h("select", { "aria-label": `Profile of floor ${f}`, on: { change: (ev: Event) => {
          this.map.set(f, { ...s, profile: (ev.target as HTMLSelectElement).value || undefined });
          this.changed(["floors"]);
        } } }, h("option", { value: "" }, "—"), profiles.map((p) => h("option", { value: p, selected: s.profile === p }, p)),
          s.profile && !profiles.includes(s.profile) ? h("option", { value: s.profile, selected: true }, `${s.profile} (unknown)`) : null)),
        h("td", null, h("input", { class: "pop", value: s.population ?? "", placeholder: "0", "aria-label": `People on floor ${f}`,
          on: { change: (ev: Event) => {
            const t = (ev.target as HTMLInputElement).value.trim().toLowerCase();
            const pop = t === "" ? undefined : t === "auto" ? "auto" : Number.isFinite(Number(t)) ? Math.max(0, Math.round(Number(t))) : undefined;
            this.map.set(f, { ...s, population: pop });
            this.changed(["floors"]);
          } } })),
        h("td", { class: "num" }, eff ? String(eff.population) : "–"),
        h("td", null, eff ? h("div", { class: "bar-track", title: `${eff.population} people` },
          h("div", { class: "bar-fill", style: `width:${(100 * eff.population) / maxPop}%` })) : null),
        h("td", { class: "small muted mono" }, eff ? (eff.served_by.length ? eff.served_by.join(" ") : h("span", { style: "color:var(--critical-ink)" }, "no elevator")) : ""),
      );
    });
    const total = v?.total_population;
    const cap = Number(this.doc.normal_capacity ?? 0);
    const summary = h("p", { class: "small" }, total === undefined ? "" : [
      h("b", null, `${total.toLocaleString()} people`), " on all floors",
      cap ? [" · normal capacity ", h("b", null, cap.toLocaleString()), total === cap ? " ✓" : h("span", { style: "color:var(--warning-ink)" }, ` (${total > cap ? "+" : ""}${fmt(total - cap, 0)})`)] : "",
    ]);
    return [batch, summary, h("div", { class: "table-wrap" }, h("table", { class: "floors-table" },
      h("thead", null, h("tr", null, h("th"), h("th", { class: "num" }, "Floor"), h("th", null, "Usage profile"),
        h("th", null, "People (set)"), h("th", { class: "num" }, "People (actual)"), h("th"), h("th", null, "Served by"))),
      h("tbody", null, rows)))];
  }
}

import { batchView } from "../components/results";
import { BuildingView, HallRef } from "../components/building-view";
import { fmt, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { Frame, Intervention, LiveEvent, LivePlayer, STATE } from "../engine/live";
import { setDirtyCheck } from "../guard";
import { get, list, save } from "../storage/repo";

const SPEEDS = [1, 5, 20, 60, 200];

function hms(seconds: number) {
  const s = Math.max(0, Math.floor(seconds));
  return `${String(Math.floor(s / 3600) % 24).padStart(2, "0")}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

function describe(e: LiveEvent): string {
  switch (e.kind) {
    case "assign": return `${e.keys ? `${e.keys.join(" ")} → ` : ""}floor ${e.dest} · car ${e.car}${e.code ? ` (code ${e.code})` : ""}`;
    case "invalid_entry": return `Invalid keypad entry at floor ${e.origin} (wing ${e.wing}), typing again`;
    case "refused": return `Car ${e.car} full: someone left behind at floor ${e.floor}`;
    case "out_of_service": return `Car ${e.car} out of service`;
    case "back_in_service": return `Car ${e.car} back in service`;
    case "evicted": return `Person left broken car ${e.car} at floor ${e.floor}`;
    case "stranded": return `Person stranded at floor ${e.floor}: no wing can take them`;
    case "mode_changed": return `Wing ${e.wing} switched to ${e.mode.replace("_", "/")}`;
    case "changed_wing": return `Person walked to wing ${e.wing}`;
    case "unassigned": return `No working car in wing ${e.wing}: waiting for a repair`;
    case "intervention":
      if (e.what === "crowd") return `You: crowd of ${e.n} at floor ${e.origin}${e.dest !== null && e.dest !== undefined ? ` → floor ${e.dest}` : ""}`;
      return `You: car ${e.car} ${e.what === "car_out" ? "taken out of service" : "returned to service"}`;
    default: return e.kind;
  }
}

export async function renderLive(root: HTMLElement, params: URLSearchParams) {
  // a saved live run: reload its source and interventions
  let interventions: Intervention[] = [];
  if (params.get("result")) {
    const res = await get(params.get("result")!);
    const d = res?.data;
    if (!d) throw new Error("Saved run not found");
    params = new URLSearchParams({ building: d.building_id, scenario: d.scenario_id, algorithm: d.algorithm_ids?.[0] ?? "",
      replication: String(d.replication ?? 0), seed: String(d.batch?.seed ?? "") });
    interventions = d.interventions ?? [];
  }
  if (!params.get("building") || !params.get("scenario") || !params.get("algorithm")) return renderSetup(root, params);
  const [b, sc, al] = await Promise.all([get(params.get("building")!), get(params.get("scenario")!), get(params.get("algorithm")!)]);
  if (!b || !sc || !al) throw new Error("Building, scenario or algorithm not found (deleted?)");
  const replication = Number(params.get("replication") ?? 0);
  const seed = params.get("seed") ? Number(params.get("seed")) : undefined;

  const player = new LivePlayer({ building: b.text, scenario: sc.text, algorithm: { name: `${al.name}.py`, code: al.text }, replication, seed }, interventions);
  const status = h("div");
  const stage = h("div", { class: "live-stage" }, h("p", { class: "muted" }, "Starting the Python engine…"));
  const side = h("div", { class: "live-side" });
  const controls = h("div", { class: "live-controls" });
  const resultBox = h("div");
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" },
      h("div", { class: "small muted" }, h("a", { href: "#/" }, "Library"), " / ", h("a", { href: "#/live" }, "Live")),
      h("h1", null, `${b.name} · ${al.name}`),
      h("p", { class: "muted small" }, `${sc.name} · simulated day ${replication}${seed !== undefined ? ` · seed ${seed}` : ""}`))),
    status, controls, h("div", { class: "live-grid" }, stage, side), resultBox);

  // replays of saved results: warn if the building or algorithm changed since
  const bh = params.get("bh"), ah = params.get("ah");
  if (bh || ah) {
    Promise.all([editorEngine().call("validate", b.text), editorEngine().call("check_algorithm", al.text, `${al.name}.py`)]).then(([v, a]) => {
      const changed = [bh && !v.building.config_hash.startsWith(bh) ? "the building" : null,
                       ah && !a.code_hash.startsWith(ah) ? "the algorithm" : null].filter(Boolean);
      if (changed.length) status.append(h("div", { class: "msg warn" }, icon("warn"),
        h("span", null, h("b", null, "Not the same day as the result: "), `${changed.join(" and ")} changed since it was computed.`)));
    }).catch(() => {});
  }

  try {
    await player.start();
  } catch (e: any) {
    stage.replaceChildren(h("div", { class: "msg error" }, icon("error"), h("pre", { style: "margin:0;white-space:pre-wrap;font:inherit" }, e.message)));
    player.dispose();
    return;
  }
  const L = player.layout;
  const view = new BuildingView(L);
  const firstKeypad = L.wings.findIndex((w) => w.start_mode !== "up_down");
  const selWing = L.wings[Math.max(0, firstKeypad)];
  const wingFloors = selWing.cars.flatMap((c: any) => c.served as number[]);
  const lobby = L.lobby_floors.find((f: number) => wingFloors.includes(f));
  view.selected = { wing: Math.max(0, firstKeypad), floor: lobby ?? (wingFloors.length ? Math.min(...wingFloors) : L.lowest) };
  stage.replaceChildren(h("div", { class: "canvas-wrap" }, view.canvas),
    h("p", { class: "small muted" }, "Car: number = people inside (fill = how full), ▲▼ = direction, gap = doors open, ▣ = carrying freight, OUT = out of service. ",
      "Hall: ▲/▼ people waiting to go up/down (orange with seconds = waiting longer than ", `${L.long_wait_s} s), ⌨ typing. Click a hall to see its keypad.`));
  const fit = () => view.resize(stage.clientWidth, Math.max(320, window.innerHeight - 230));
  fit();
  window.addEventListener("resize", fit);

  // ---------------------------------------------------------------- controls
  const playBtn = h("button", { class: "primary", "aria-label": "Play or pause" }, "▶ Play");
  const speedSel = h("select", { "aria-label": "Speed" }, SPEEDS.map((s) => h("option", { value: s, selected: s === player.speed }, `×${s}`)));
  const clock = h("span", { class: "clock mono" });
  const slider = h("input", { type: "range", min: 0, max: L.duration_s + L.drain_s, step: L.tick_s, value: 0, class: "timeline", "aria-label": "Time" });
  const buffered = h("span", { class: "small muted" });
  const busy = h("span", { class: "small" });
  playBtn.addEventListener("click", () => {
    player.playing = !player.playing;
    if (player.done && player.T >= player.computedT) player.T = 0;
  });
  speedSel.addEventListener("change", () => { player.speed = Number(speedSel.value); });
  slider.addEventListener("input", () => player.seek(Number(slider.value)));
  const finishBtn = h("button", { on: { click: async () => {
    player.playing = false;
    finishBtn.disabled = true;
    try {
      const batch = await player.finishAndScore();
      showResult(batch);
    } catch (e: any) {
      resultBox.replaceChildren(h("div", { class: "msg error" }, icon("error"), e.message));
    } finally {
      finishBtn.disabled = false;
    }
  } } }, "Finish day & score");
  controls.replaceChildren(h("div", { class: "row" }, playBtn, speedSel, clock, slider, finishBtn), h("div", { class: "row small" }, buffered, busy));

  function showResult(batch: any) {
    let saved = false;
    setDirtyCheck(() => !saved && player.interventions.length > 0);
    const saveBtn = h("button", { class: "primary", on: { click: async () => {
      const item = await save({ kind: "result", text: "",
        name: `Live · ${batch.algorithm} · ${batch.building} · day ${replication}${player.interventions.length ? ` · ${player.interventions.length} intervention(s)` : ""}`,
        data: { type: "live", batch, interventions: player.interventions, building_id: b!.id, scenario_id: sc!.id,
                algorithm_ids: [al!.id], replication, window_start: L.window_start, tick_s: L.tick_s } });
      saved = true;
      location.hash = `#/result/${item.id}`;
    } } }, "Save this run");
    resultBox.replaceChildren(h("section", { class: "card" },
      h("div", { class: "row spread" }, h("h2", null, "Result of this day"), saveBtn), batchView(batch)));
    resultBox.scrollIntoView({ behavior: "smooth" });
  }

  // ---------------------------------------------------------------- side panels
  const kpiBox = h("div", { class: "card live-kpis" });
  const keypadBox = h("div", { class: "card" });
  const ivBox = h("div", { class: "card" });
  const logBox = h("div", { class: "card" });
  side.replaceChildren(kpiBox, keypadBox, ivBox, logBox);
  view.onSelect = () => { drawSide(true); };

  const allFloors: number[] = [];
  for (let f = L.highest; f >= L.lowest; f--) allFloors.push(f);
  const carIndex: { wing: string; id: string; idx: number }[] = [];
  L.wings.forEach((w) => w.cars.forEach((c) => carIndex.push({ wing: w.id, id: c.id, idx: carIndex.length })));

  function modesAt(t: number) {
    // modes at the start of the day, then every change up to t
    const modes: Record<string, string> = Object.fromEntries(player.layout.wings.map((w) => [w.id, w.start_mode]));
    for (const e of player.events) if (e.kind === "mode_changed" && e.t <= t) modes[e.wing] = e.mode;
    return modes;
  }

  function renderInterventions(frame: Frame | null) {
    const modes = modesAt(player.T);
    const crowdFrom = h("select", { "aria-label": "Crowd floor" }, allFloors.map((f) => h("option", { value: f, selected: f === (L.lobby_floors[0] ?? L.lowest) }, `floor ${f}`)));
    const crowdN = h("input", { type: "number", min: 1, max: 500, value: 30, "aria-label": "Crowd size", class: "narrow" });
    const crowdTo = h("select", { "aria-label": "Crowd destination" }, h("option", { value: "" }, "random floors"),
      allFloors.map((f) => h("option", { value: f }, `→ floor ${f}`)));
    const act = (iv: any) => player.intervene(iv);
    ivBox.replaceChildren(h("div", null,
      h("h2", null, "Steer the day"),
      h("p", { class: "small muted" }, "Changes apply at the current moment. History up to now stays the same, so the run can be replayed exactly."),
      h("h3", null, "Call mode"),
      ...L.wings.map((w) => h("div", { class: "row small", style: "margin-bottom:4px" }, h("span", { style: "width:58px" }, `Wing ${w.id}`),
        h("select", { "aria-label": `Call mode of wing ${w.id}`, on: { change: (ev: Event) => act({ kind: "call_mode", wing: w.id, mode: (ev.target as HTMLSelectElement).value }) } },
          [["up_down", "up/down"], ["keypad", "keypad"], ["hybrid", "hybrid"]].map(([v, l]) => h("option", { value: v, selected: modes[w.id] === v }, l))))),
      h("h3", { style: "margin-top:10px" }, "Elevators"),
      h("div", { class: "row small" }, carIndex.map((c) => {
        const out = frame?.c[c.idx]?.[2] === STATE.OUT;
        return h("button", { class: `small${out ? " danger" : ""}`, title: out ? "Return to service" : "Take out of service",
          on: { click: () => act({ kind: out ? "car_back" : "car_out", car: c.id }) } }, `${c.id} ${out ? "↺ back" : "✕ out"}`);
      })),
      h("h3", { style: "margin-top:10px" }, "Crowd"),
      h("div", { class: "row small" }, crowdN, "people at", crowdFrom, crowdTo,
        h("button", { class: "small", on: { click: () => act({ kind: "crowd", n: Number(crowdN.value) || 1, origin: Number(crowdFrom.value),
          destination: crowdTo.value === "" ? null : Number(crowdTo.value) }) } }, "Send")),
      player.interventions.length ? h("div", { style: "margin-top:10px" }, h("h3", null, "Your interventions"),
        h("ul", { class: "small", style: "margin:0;padding-left:18px" }, player.interventions.map((iv) => h("li", null,
          `${hms(L.window_start + iv.tick * L.tick_s)} · ${iv.kind === "call_mode" ? `wing ${iv.wing} → ${iv.mode}` : iv.kind === "crowd" ? `crowd of ${iv.n} at floor ${iv.origin}` : `${iv.car} ${iv.kind === "car_out" ? "out" : "back"}`}`)))) : null,
    ));
  }

  function renderKeypad(frame: Frame | null) {
    const sel: HallRef = view.selected ?? { wing: 0, floor: L.lowest };
    const wing = L.wings[sel.wing];
    const mode = modesAt(player.T)[wing.id];
    const usesKeypad = mode === "keypad" || (mode === "hybrid" && wing.keypad_floors.includes(sel.floor));
    const entries = player.events.filter((e) => e.kind === "assign" && e.t <= player.T && e.wing === wing.id && e.origin === sel.floor && e.keys);
    const last = entries[entries.length - 1];
    const hall = frame?.w.find((x) => x[0] === sel.wing && x[1] === sel.floor);
    const head = h("h2", null, `Hall · wing ${wing.id} · floor ${sel.floor}`);
    if (!usesKeypad) {
      keypadBox.replaceChildren(head, h("div", { class: "updown" },
        h("span", { class: hall?.[2] ? "lit" : "" }, "▲"), h("span", { class: hall?.[3] ? "lit" : "" }, "▼")),
        h("p", { class: "small muted" }, `Up/down buttons. ${hall ? `${hall[2] + hall[3]} waiting, longest ${fmt(hall[4], 0)} s.` : "Nobody waiting."}`));
      return;
    }
    const pressed = new Set<string>(last?.keys ?? []);
    keypadBox.replaceChildren(h("div", null, head,
      h("div", { class: "keypad", role: "img", "aria-label": "Keypad" }, wing.keys.map((k) =>
        h("div", { class: `key${pressed.has(k) ? " on" : ""}${k.length > 1 ? " wide" : ""}` }, k === "Confirm" ? "Confirm ✓" : k))),
      h("p", { class: "small", style: "margin-top:6px" }, last ? [h("b", null, describe(last)), h("span", { class: "muted" }, ` · ${hms(L.window_start + last.t)}`)] : h("span", { class: "muted" }, "No entries yet at this hall.")),
      entries.length > 1 ? h("ul", { class: "small muted", style: "margin:0;padding-left:18px" },
        entries.slice(-7, -1).reverse().map((e) => h("li", null, `${hms(L.window_start + e.t)} · ${describe(e)}`))) : null,
    ));
  }

  function renderLog() {
    const evs = player.eventsUntil(player.T).filter((e) => e.kind !== "assign").slice(-25).reverse();
    logBox.replaceChildren(h("h2", null, "Events"),
      evs.length ? h("ul", { class: "small log" }, evs.map((e) => h("li", { class: e.kind === "intervention" ? "you" : "" },
        h("span", { class: "mono muted" }, hms(L.window_start + e.t)), " ", describe(e)))) : h("p", { class: "small muted" }, "Nothing notable yet."));
  }

  function renderKpis(frame: Frame | null) {
    const waiting = (frame?.w ?? []).reduce((a, x) => a + x[2] + x[3], 0);
    const longest = (frame?.w ?? []).reduce((a, x) => Math.max(a, x[4]), 0);
    const riding = (frame?.c ?? []).reduce((a, c) => a + c[1], 0);
    const out = (frame?.c ?? []).filter((c) => c[2] === STATE.OUT).length;
    kpiBox.replaceChildren(...[["Waiting now", String(waiting)], ["Longest wait now", `${fmt(longest, 0)} s`],
      ["In cars", String(riding)], ["Cars out", String(out)]].map(([l, v]) => h("div", { class: "kpi" }, h("div", { class: "label" }, l), h("div", { class: "v" }, v))));
  }

  let lastSide = 0;
  function drawSide(force = false) {
    const now = performance.now();
    if (!force && now - lastSide < 300) return;
    lastSide = now;
    const frame = player.frameAt(player.T);
    renderKpis(frame);
    renderKeypad(frame);
    if (!ivBox.contains(document.activeElement)) renderInterventions(frame);
    renderLog();
  }

  player.onChange = () => drawSide(true);
  let prev = performance.now();
  const loop = (now: number) => {
    if (!view.canvas.isConnected) {          // left the page
      player.dispose();
      window.removeEventListener("resize", fit);
      return;
    }
    player.advance(Math.min(1, (now - prev) / 1000));   // background tabs get ~1 frame/s: keep the speed right
    prev = now;
    const frame = player.frameAt(player.T);
    view.draw(frame, modesAt(player.T));
    clock.textContent = hms(L.window_start + player.T);
    if (document.activeElement !== slider) slider.value = String(player.T);
    playBtn.textContent = player.playing ? "❚❚ Pause" : "▶ Play";
    buffered.textContent = player.done ? `Day simulated to the end (${hms(L.window_start + player.computedT)})`
      : `Simulated up to ${hms(L.window_start + player.computedT)}`;
    busy.replaceChildren(player.error ? h("span", { style: "color:var(--critical-ink)" }, player.error)
      : player.busy ? h("span", null, h("span", { class: "dot busy" }), " ", player.busy) : "");
    drawSide();
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  drawSide(true);
}

async function renderSetup(root: HTMLElement, params: URLSearchParams) {
  const [buildings, scenarios, algorithms] = await Promise.all([list("building"), list("scenario"), list("algorithm")]);
  const opt = (items: any[], pick: string | null) => items.map((it) => h("option", { value: it.id, selected: it.id === pick }, `${it.name}${it.library ? "  · library" : ""}`));
  const bSel = h("select", { "aria-label": "Building" }, opt(buildings, params.get("building") ?? "lib:tower_a"));
  const sSel = h("select", { "aria-label": "Scenario" }, opt(scenarios, params.get("scenario") ?? "lib:workday_morning"));
  const aSel = h("select", { "aria-label": "Algorithm" }, opt(algorithms, params.get("algorithm") ?? "lib:nearest_car"));
  const day = h("input", { type: "number", min: 0, value: params.get("replication") ?? 0, "aria-label": "Day" });
  const seed = h("input", { type: "number", min: 0, placeholder: "from scenario", "aria-label": "Seed" });
  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" }, h("h1", null, "Live"),
      h("p", { class: "muted" }, "Watch one simulated day, pause, scrub, and steer it: switch call modes, take elevators out of service, send a crowd. ",
        "Day N here is exactly day N of a batch with the same seed."))),
    h("section", { class: "card" }, h("div", { class: "fields" },
      h("label", { class: "field" }, "Building", bSel), h("label", { class: "field" }, "Scenario", sSel),
      h("label", { class: "field" }, "Algorithm", aSel), h("label", { class: "field" }, "Day (replication)", day),
      h("label", { class: "field" }, "Seed", seed)),
      h("div", { class: "row", style: "margin-top:14px" }, h("button", { class: "primary", on: { click: () => {
        const q = new URLSearchParams({ building: bSel.value, scenario: sSel.value, algorithm: aSel.value, replication: day.value || "0" });
        if (seed.value) q.set("seed", seed.value);
        location.hash = `#/live?${q}`;
      } } }, "Start")),
    ));
}

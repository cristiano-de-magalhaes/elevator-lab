import "./styles.css";
import { h } from "./dom";
import { isDirty, setDirtyCheck } from "./guard";
import { editorEngine, engineManifest } from "./engine/pool";
import { PYODIDE_VERSION } from "./engine/version";
import { renderAlgorithm, renderScenario, renderScore } from "./pages/textdoc";
import { renderLeaderboard } from "./pages/leaderboard";
import { renderBuilding } from "./pages/building";
import { renderHome } from "./pages/home";
import { renderRun } from "./pages/run";
import { renderSweep } from "./pages/sweep";
import { renderLive } from "./pages/live";
import { renderResult } from "./pages/result";
import { renderShare } from "./pages/share";

const app = document.getElementById("app")!;
const chip = h("span", { class: "engine-chip" }, h("span", { class: "dot busy" }), "Starting Python engine…");
const nav = h("nav", null,
  h("a", { href: "#/" }, "Library"),
  h("a", { href: "#/run" }, "Run"),
  h("a", { href: "#/sweep" }, "Sweep"),
  h("a", { href: "#/live" }, "Live"),
  h("a", { href: "#/leaderboard" }, "Leaderboard"),
  h("a", { href: "#/share" }, "Share"),
);
const main = h("main");
app.append(
  h("header", { class: "top" },
    h("a", { class: "brand", href: "#/" }, h("span", { "aria-hidden": "true" }, "▤"), "Elevator Lab"),
    nav, chip),
  main,
);

engineManifest().then((m) => {
  editorEngine().ready.then(
    () => chip.replaceChildren(h("span", { class: "dot ok" }),
      `Engine ready · elevlab ${m.version} · Python via Pyodide ${PYODIDE_VERSION}`),
    (e) => chip.replaceChildren(h("span", { class: "dot err" }), `Engine failed: ${e.message}`),
  );
});

let currentHash = location.hash;

async function route() {
  if (isDirty() && !confirm("You have unsaved changes. Leave this page anyway?")) {
    history.replaceState(null, "", currentHash);
    return;
  }
  setDirtyCheck(null);
  currentHash = location.hash;
  const [path, query = ""] = (location.hash || "#/").slice(1).split("?");
  const [, page = "", ...rest] = path.split("/");
  const id = decodeURIComponent(rest.join("/"));
  for (const a of nav.querySelectorAll("a")) {
    const target = a.getAttribute("href")!.slice(2);
    a.classList.toggle("active", target === page || (target === "" && ["building", "scenario", "algorithm", "score"].includes(page)));
  }
  main.replaceChildren(h("p", { class: "muted" }, "Loading…"));
  window.scrollTo(0, 0);
  try {
    if (page === "building") await renderBuilding(main, id);
    else if (page === "scenario") await renderScenario(main, id);
    else if (page === "algorithm") await renderAlgorithm(main, id);
    else if (page === "score") await renderScore(main, id);
    else if (page === "leaderboard") await renderLeaderboard(main, id, new URLSearchParams(query));
    else if (page === "run") await renderRun(main, new URLSearchParams(query));
    else if (page === "sweep") await renderSweep(main, new URLSearchParams(query));
    else if (page === "live") await renderLive(main, new URLSearchParams(query));
    else if (page === "result") await renderResult(main, id);
    else if (page === "share") await renderShare(main, new URLSearchParams(query));
    else await renderHome(main);
  } catch (e: any) {
    main.replaceChildren(h("div", { class: "msg error" }, String(e?.message ?? e)));
    console.error(e);
  }
}

window.addEventListener("hashchange", route);
window.addEventListener("beforeunload", (ev) => {
  if (isDirty()) ev.preventDefault();
});
route();

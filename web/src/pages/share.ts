// Share: publish items and results from this browser to the GitHub repository, so everyone using
// the site sees them. A bundle goes to inbox/; the library workflow checks every item with the
// engine, writes it under shared/, runs official benchmarks for new algorithms and redeploys.
import { sourceTag } from "../components/tags";
import { download, fill, h, icon } from "../dom";
import { editorEngine } from "../engine/pool";
import { INBOX_UPLOAD_URL, keepToken, LIBRARY_RUNS_URL, publishBundle, REPO, REPO_URL, savedToken, TOKEN_URL,
         tokenRemembered } from "../storage/github";
import { exportBundle, Item, Kind, listMine, sha256, versionsOf } from "../storage/repo";

const KIND_TITLES: Record<Kind, string> = { building: "Buildings", scenario: "Scenarios", algorithm: "Algorithms",
                                            score: "Score profiles", result: "Results" };
const AUTHOR_KEY = "elevlab.author";

function remembered(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function remember(key: string, value: string) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* not remembered */
  }
}

/** The ids of the items a result depends on (only ones saved in this browser need to travel with it). */
function dependencies(r: Item): string[] {
  const d = r.data ?? {};
  return [d.building_id, d.scenario_id, ...(d.algorithm_ids ?? [])].filter((x) => typeof x === "string" && !x.startsWith("lib:"));
}

/** What goes in the bundle: the latest text of each picked item, plus, for results, the exact
 *  algorithm version that ran (a result must point at the code that produced it). */
async function compose(picked: Item[], all: Map<string, Item>): Promise<{ items: any[]; notes: string[] }> {
  const out = new Map<string, any>();
  const notes: string[] = [];
  const strip = (it: Item) => ({ id: it.id, kind: it.kind, name: it.name, text: it.text, ...(it.data ? { data: it.data } : {}) });
  for (const it of picked) out.set(it.id, strip(it));
  for (const r of picked.filter((i) => i.kind === "result")) {
    const d = r.data ?? {};
    const batches: any[] = d.type === "comparison" ? d.batches : [d.batch];
    for (const dep of dependencies(r)) {
      const item = all.get(dep);
      if (!item) continue;
      if (item.kind !== "algorithm") {
        if (!out.has(dep)) { out.set(dep, strip(item)); notes.push(`${item.kind} “${item.name}” (used by a result)`); }
        continue;
      }
      const k = (d.algorithm_ids ?? []).indexOf(dep);
      const ran = batches[Math.max(0, k)]?.algorithm_hash;
      const versions = await versionsOf(item);
      const v = versions.find((x) => x.hash === ran);
      if (!v || v.hash === await sha256(item.text)) {
        if (!out.has(dep)) { out.set(dep, strip(item)); notes.push(`algorithm “${item.name}” (used by a result)`); }
      } else {
        const id = `${dep}@v${v.n}`;                          // an older version ran: share that one too
        if (!out.has(id)) {
          out.set(id, { id, kind: "algorithm", name: `${item.name} v${v.n}`, text: v.text });
          notes.push(`algorithm “${item.name} v${v.n}”, the version that produced the result`);
        }
        const res = out.get(r.id);
        const data = structuredClone(res.data);
        data.algorithm_ids = (data.algorithm_ids ?? []).map((x: string) => (x === dep ? id : x));
        out.set(r.id, { ...res, data });
      }
    }
  }
  return { items: [...out.values()], notes };
}

/** Quick checks in the browser so a bundle isn't rejected later (the workflow checks again). */
async function precheck(items: any[]): Promise<string[]> {
  const errors: string[] = [];
  for (const it of items) {
    try {
      if (it.kind === "algorithm") await editorEngine().call("check_algorithm", it.text, "algorithm.py");
      else if (it.kind === "score") await editorEngine().call("check_score_profile", it.text);
      else if (it.kind === "building") await editorEngine().call("validate", it.text);
      else if (it.kind === "result" && !(it.data?.batch ?? it.data?.batches?.[0])?.benchmark_id)
        throw new Error("made before engine 0.5: re-run it to share it");
    } catch (e: any) {
      errors.push(`${it.kind} “${it.name}”: ${String(e.message).split("\n")[0]}`);
    }
  }
  return errors;
}

function bundleName(author: string) {
  const who = author.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 24) || "anonymous";
  const stamp = new Date().toISOString().slice(0, 16).replace(/[:T]/g, "");
  return `${stamp}-${who}-${Math.random().toString(36).slice(2, 6)}.elevlab.json`;
}

export async function renderShare(root: HTMLElement, params: URLSearchParams) {
  const mine = await listMine();
  const all = new Map(mine.map((i) => [i.id, i]));
  const preselect = new Set(params.getAll("id"));
  const checks = new Map<string, HTMLInputElement>();
  const summary = h("div", { class: "small" });
  const status = h("div");

  const groups = (["building", "scenario", "algorithm", "score", "result"] as Kind[]).map((kind) => {
    const items = mine.filter((i) => i.kind === kind);
    if (!items.length) return null;
    return h("div", { style: "margin-bottom:10px" }, h("h3", null, KIND_TITLES[kind]),
      h("div", { class: "list" }, items.map((it) => {
        const old = kind === "result" && !(it.data?.batch ?? it.data?.batches?.[0])?.benchmark_id;
        const cb = h("input", { type: "checkbox", checked: preselect.has(it.id) && !old, disabled: old, "aria-label": `Share ${it.name}`,
                                on: { change: () => update() } });
        checks.set(it.id, cb);
        const v = it.versions?.length ? ` · latest version v${it.versions[it.versions.length - 1].n}` : "";
        return h("label", { class: "item", style: "cursor:pointer" }, cb,
          h("div", { class: "name" }, h("b", null, it.name || "(unnamed)"),
            h("div", { class: "small muted" }, `${it.kind}${v} · saved ${new Date(it.updated).toLocaleDateString()}`,
              old ? " · made before engine 0.5, re-run it to share it" : "")),
          sourceTag(it));
      })));
  });

  const picked = () => mine.filter((i) => checks.get(i.id)?.checked);
  let current: { items: any[]; notes: string[] } = { items: [], notes: [] };
  const update = async () => {
    current = await compose(picked(), all);
    fill(summary, current.items.length
      ? [h("b", null, `${current.items.length} item(s) will be published.`),
         current.notes.length ? h("div", { class: "muted" }, "Also included: ", current.notes.join("; "), ".") : null]
      : h("span", { class: "muted" }, "Pick what to share."));
    publishBtn.disabled = uploadBtn.disabled = !current.items.length;
  };

  const author = h("input", { value: remembered(AUTHOR_KEY), placeholder: "e.g. Ana", maxlength: 60, "aria-label": "Your name",
                              on: { change: () => remember(AUTHOR_KEY, author.value.trim()) } });
  const token = h("input", { type: "password", value: savedToken(), placeholder: "github_pat_…", autocomplete: "off",
                             spellcheck: false, "aria-label": "GitHub token", style: "flex:1;min-width:220px" });
  const rememberBox = h("input", { type: "checkbox", checked: tokenRemembered() });

  const ready = async (): Promise<string | null> => {
    status.replaceChildren(h("p", { class: "muted small" }, "Checking items with the engine…"));
    const errors = await precheck(current.items);
    if (errors.length) {
      fill(status, h("div", { class: "msg error" }, icon("error"),
        h("div", null, "Fix these first (the repository would reject the bundle):", h("ul", { style: "margin:4px 0 0;padding-left:18px" },
          errors.map((e) => h("li", null, e))))));
      return null;
    }
    remember(AUTHOR_KEY, author.value.trim());
    return exportBundle(current.items as Item[], author.value.trim() || undefined);
  };

  const publishBtn = h("button", { class: "primary", on: { click: async () => {
    const t = token.value.trim();
    if (!t) { fill(status, h("div", { class: "msg warn" }, icon("warn"), "Paste a GitHub token first, or use the upload option.")); return; }
    publishBtn.disabled = true;
    try {
      const text = await ready();
      if (!text) return;
      keepToken(t, rememberBox.checked);
      status.replaceChildren(h("p", { class: "muted small" }, "Uploading to GitHub…"));
      const r = await publishBundle(t, bundleName(author.value), text);
      fill(status, h("div", { class: "msg ok" }, icon("ok"), h("div", null,
        h("b", null, "Published to the inbox. "), "The library workflow now checks it and adds it to ", h("code", null, "shared/"),
        "; the site updates for everyone in a few minutes (after the deploy). ",
        h("a", { href: r.commitUrl, target: "_blank", rel: "noopener" }, "Commit"), " · ",
        h("a", { href: LIBRARY_RUNS_URL, target: "_blank", rel: "noopener" }, "Workflow runs"))));
    } catch (e: any) {
      fill(status, h("div", { class: "msg error" }, icon("error"), e.message));
    } finally {
      publishBtn.disabled = !current.items.length;
    }
  } } }, "Publish");

  const uploadBtn = h("button", { on: { click: async () => {
    const text = await ready();
    if (!text) return;
    const name = bundleName(author.value);
    download(name, text, "application/json");
    fill(status, h("div", { class: "msg ok" }, icon("ok"), h("div", null,
      `Downloaded ${name}. Now `, h("a", { href: INBOX_UPLOAD_URL, target: "_blank", rel: "noopener" }, "open the inbox upload page"),
      ", drop the file there and commit.")));
  } } }, "Download bundle");

  root.replaceChildren(
    h("div", { class: "page-head" }, h("div", { class: "grow" },
      h("h1", null, "Share"),
      h("p", { class: "muted" }, "Publish your buildings, scenarios, algorithms, score profiles and results to the ",
        h("a", { href: REPO_URL, target: "_blank", rel: "noopener" }, REPO), " repository. Everyone using the site then sees them ",
        "in the library and on the leaderboards. New algorithms also get official benchmark runs (GitHub Actions, CPython)."))),
    h("section", { class: "card" }, h("h2", null, "1. What to share"),
      mine.length ? groups : h("p", { class: "empty" }, "Nothing saved in this browser yet. Make a copy of a library item or run a simulation first."),
      h("div", { style: "margin-top:8px" }, summary),
      h("p", { class: "small muted" }, "The latest saved version of each item is published. Publishing an item with the same name as a shared one replaces it; ",
        "the repository's history keeps the old versions.")),
    h("section", { class: "card" }, h("h2", null, "2. Your name"),
      h("div", { class: "row" }, author, h("span", { class: "small muted" }, "Optional. Shown with your results and in the commit message.")),
      h("p", { class: "small muted" }, "Everything you publish is public: anyone can read the repository.")),
    h("div", { class: "grid2" },
      h("section", { class: "card" }, h("h2", null, "3a. Publish with a GitHub token"),
        h("p", { class: "small" }, "For people who can write to the repository. ",
          h("a", { href: TOKEN_URL, target: "_blank", rel: "noopener" }, "Create a fine-grained token"),
          ": repository access “Only select repositories” → ", h("b", null, REPO), ", permission ", h("b", null, "Contents: Read and write"), "."),
        h("div", { class: "row" }, token),
        h("label", { class: "row small", style: "margin:8px 0" }, rememberBox, "Remember the token on this device (otherwise only for this tab)"),
        h("p", { class: "small muted" }, "The token only goes to api.github.com, never to anyone else."),
        publishBtn),
      h("section", { class: "card" }, h("h2", null, "3b. Upload on GitHub"),
        h("p", { class: "small" }, "No token needed. Download the bundle, then drop it on the ",
          h("a", { href: INBOX_UPLOAD_URL, target: "_blank", rel: "noopener" }, "inbox upload page"), "."),
        h("p", { class: "small muted" }, "If you can't write to the repository, GitHub offers to open a pull request; it's published when the owner merges it."),
        uploadBtn)),
    status,
  );
  await update();
}

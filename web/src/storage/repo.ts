// Where things live:
//  - the library: buildings, scenarios, algorithms and score profiles committed in the GitHub repo
//    (examples/, algorithms/, shared/), read-only here, bundled into library.json at build time
//  - published results: shared/results/ in the repo (results.json, loaded when needed)
//  - "mine": drafts and results saved in this browser (IndexedDB), exportable as a JSON bundle and
//    publishable to the repo (see pages/share.ts)

export type Kind = "building" | "scenario" | "algorithm" | "score" | "result";

export interface Version {
  n: number;
  text: string;
  created: number;
  note?: string;
  hash: string;          // sha256 of the text (for algorithms = the engine's algorithm hash)
}

export interface Item {
  id: string;
  kind: Kind;
  name: string;
  text: string;          // YAML (building, scenario) or Python (algorithm); "" for results
  data?: any;            // results: the batch / comparison JSON
  updated: number;
  from?: string;         // library id it was copied from
  library?: boolean;
  file?: string;
  versions?: Version[];  // every saved text, oldest first (library items have none)
}

export async function sha256(text: string): Promise<string> {
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

/** Version list of an item (items saved before versioning get their text as version 1). */
export async function versionsOf(item: Item): Promise<Version[]> {
  if (item.library) return [];
  if (item.versions?.length) return item.versions;
  return [{ n: 1, text: item.text, created: item.updated, hash: await sha256(item.text) }];
}

const DB_NAME = "elevlab";
const STORE = "items";
let dbPromise: Promise<IDBDatabase | null> | null = null;
const memory = new Map<string, Item>();   // fallback when IndexedDB is unavailable

function db(): Promise<IDBDatabase | null> {
  dbPromise ??= new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id" });
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
  return dbPromise;
}

export async function storageIsPersistent(): Promise<boolean> {
  return (await db()) !== null;
}

function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return db().then((d) => new Promise<T>((resolve, reject) => {
    if (!d) return reject(new Error("no IndexedDB"));
    const req = fn(d.transaction(STORE, mode).objectStore(STORE));
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  }));
}

async function localAll(): Promise<Item[]> {
  try {
    return await tx<Item[]>("readonly", (s) => s.getAll() as IDBRequest<Item[]>);
  } catch {
    return [...memory.values()];
  }
}

let libraryPromise: Promise<Item[]> | null = null;
export function library(): Promise<Item[]> {
  libraryPromise ??= fetch(new URL("library.json", document.baseURI))
    .then((r) => r.json())
    .then((lib) => {
      const items: Item[] = [];
      const add = (kind: Kind, arr: any[]) =>
        arr.forEach((x) => items.push({ id: x.id, kind, name: x.name, text: x.text, file: x.file, updated: 0, library: true }));
      add("building", lib.buildings);
      add("scenario", lib.scenarios);
      add("algorithm", lib.algorithms);
      add("score", lib.scores ?? []);
      return items;
    });
  return libraryPromise;
}

let resultsPromise: Promise<Item[]> | null = null;
/** Results published in the repo (shared/results/): official benchmarks and results people shared. */
export function sharedResults(): Promise<Item[]> {
  resultsPromise ??= fetch(new URL("results.json", document.baseURI))
    .then((r) => (r.ok ? r.json() : { results: [] }))
    .catch(() => ({ results: [] }))
    .then((j) => (j.results ?? []).map((x: any): Item => ({ id: x.id, kind: "result", name: x.name, text: "", data: x.data,
      file: x.file, updated: Date.parse(x.data?.published ?? "") || 0, library: true }))
      .sort((a: Item, b: Item) => b.updated - a.updated));
  return resultsPromise;
}

/** Where an item comes from, for its tag: mine (this browser), shared (published by someone),
 *  official (benchmark run by GitHub Actions) or library (shipped with the project). */
export function sourceOf(it: Item): "mine" | "shared" | "official" | "library" {
  if (!it.library) return "mine";
  if (it.kind === "result") return it.data?.ran_on === "github-actions" ? "official" : "shared";
  return it.file?.startsWith("shared/") ? "shared" : "library";
}

export async function list(kind: Kind): Promise<Item[]> {
  const mine = (await localAll()).filter((i) => i.kind === kind).sort((a, b) => b.updated - a.updated);
  const lib = kind === "result" ? await sharedResults() : (await library()).filter((i) => i.kind === kind);
  return [...mine, ...lib];
}

/** Only what's saved in this browser (what can be exported or published). */
export async function listMine(): Promise<Item[]> {
  return (await localAll()).sort((a, b) => b.updated - a.updated);
}

export async function get(id: string): Promise<Item | undefined> {
  if (id.startsWith("lib:result:")) return (await sharedResults()).find((i) => i.id === id);
  if (id.startsWith("lib:")) return (await library()).find((i) => i.id === id);
  try {
    return await tx<Item | undefined>("readonly", (s) => s.get(id) as IDBRequest<Item | undefined>);
  } catch {
    return memory.get(id);
  }
}

export async function getByKind(kind: Kind, id: string) {
  const all = await library();
  return id.startsWith("lib:") ? all.find((i) => i.id === id && i.kind === kind) : get(id);
}

/** Save an item. For buildings, scenarios, algorithms and score profiles a changed text becomes a new
 *  version (old versions are kept, so results can always point at the exact code they ran). */
export async function save(item: Omit<Item, "id" | "updated"> & { id?: string }, note?: string): Promise<Item> {
  const now = Date.now();
  const full: Item = { ...item, id: item.id && !item.id.startsWith("lib:") ? item.id : crypto.randomUUID(),
                       updated: now, library: false };
  delete (full as any).file;
  if (full.kind !== "result") {
    const fresh = !item.id || item.id.startsWith("lib:");
    const versions = fresh ? [] : [...(await versionsOf({ ...(item as Item), library: false }))];
    const last = versions[versions.length - 1];
    if (!last || last.text !== full.text) {
      versions.push({ n: (last?.n ?? 0) + 1, text: full.text, created: now, note: note?.trim() || undefined,
                      hash: await sha256(full.text) });
    }
    full.versions = versions;
  }
  try {
    await tx("readwrite", (s) => s.put(full));
  } catch {
    memory.set(full.id, full);
  }
  return full;
}

async function putRaw(item: Item) {
  try {
    await tx("readwrite", (s) => s.put(item));
  } catch {
    memory.set(item.id, item);
  }
}

/** content hash -> "Name v3" (or "Name (library)"), to name algorithm versions in results. */
export async function hashLabels(kind: Kind): Promise<Map<string, string>> {
  const out = new Map<string, string>();
  for (const it of await list(kind)) {
    if (it.library) out.set(await sha256(it.text), `${it.name} (${sourceOf(it)})`);
    else for (const v of await versionsOf(it)) out.set(v.hash, `${it.name} v${v.n}`);
  }
  return out;
}

export async function remove(id: string) {
  try {
    await tx("readwrite", (s) => s.delete(id));
  } catch {
    memory.delete(id);
  }
}

export async function exportBundle(items?: Item[], author?: string): Promise<string> {
  return JSON.stringify({ format: "elevlab-bundle", version: 1, exported: new Date().toISOString(),
                          ...(author ? { author } : {}), items: items ?? await localAll() }, null, 1);
}

export async function importBundle(text: string): Promise<number> {
  const data = JSON.parse(text);
  if (data?.format !== "elevlab-bundle" || !Array.isArray(data.items)) throw new Error("Not an Elevator Lab bundle");
  let n = 0;
  for (const it of data.items as Item[]) {
    if (!it?.kind || !["building", "scenario", "algorithm", "score", "result"].includes(it.kind)) continue;
    const exists = await get(it.id);
    await putRaw({ ...it, id: exists ? crypto.randomUUID() : it.id, library: false });   // keeps version history
    n++;
  }
  return n;
}

// Where things live:
//  - the library: buildings, scenarios and algorithms committed in the GitHub repo (read-only here,
//    bundled into library.json at build time)
//  - "mine": drafts and results saved in this browser (IndexedDB), exportable as a JSON bundle

export type Kind = "building" | "scenario" | "algorithm" | "result";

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
      return items;
    });
  return libraryPromise;
}

export async function list(kind: Kind): Promise<Item[]> {
  const mine = (await localAll()).filter((i) => i.kind === kind).sort((a, b) => b.updated - a.updated);
  const lib = (await library()).filter((i) => i.kind === kind);
  return [...mine, ...lib];
}

export async function get(id: string): Promise<Item | undefined> {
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

export async function save(item: Omit<Item, "id" | "updated"> & { id?: string }): Promise<Item> {
  const full: Item = { ...item, id: item.id && !item.id.startsWith("lib:") ? item.id : crypto.randomUUID(),
                       updated: Date.now(), library: false };
  try {
    await tx("readwrite", (s) => s.put(full));
  } catch {
    memory.set(full.id, full);
  }
  return full;
}

export async function remove(id: string) {
  try {
    await tx("readwrite", (s) => s.delete(id));
  } catch {
    memory.delete(id);
  }
}

export async function exportBundle(): Promise<string> {
  const items = await localAll();
  return JSON.stringify({ format: "elevlab-bundle", version: 1, exported: new Date().toISOString(), items }, null, 1);
}

export async function importBundle(text: string): Promise<number> {
  const data = JSON.parse(text);
  if (data?.format !== "elevlab-bundle" || !Array.isArray(data.items)) throw new Error("Not an Elevator Lab bundle");
  let n = 0;
  for (const it of data.items as Item[]) {
    if (!it?.kind || !["building", "scenario", "algorithm", "result"].includes(it.kind)) continue;
    const exists = await get(it.id);
    await save({ ...it, id: exists ? undefined : it.id });
    n++;
  }
  return n;
}

/// <reference lib="webworker" />
// One Pyodide (Python in WebAssembly) instance running the elevlab engine.
// Protocol: {id, fn, args} -> {id, ok, value} | {id, ok: false, error}
// `fn` is a function of elevlab.webapi; it returns a JSON string, which is parsed here.

import { PYODIDE_URL } from "./version";

type Req = { id: number; fn: string; args: unknown[] };

let api: Record<string, (...a: unknown[]) => string> | null = null;
let ready: Promise<void> | null = null;

async function boot(engineUrl: string) {
  const { loadPyodide } = await import(/* @vite-ignore */ `${PYODIDE_URL}pyodide.mjs`);
  const py = await loadPyodide({ indexURL: PYODIDE_URL });
  await py.loadPackage(["numpy", "pyyaml"]);
  const zip = await (await fetch(engineUrl)).arrayBuffer();
  py.unpackArchive(zip, "zip", { extractDir: "/engine" });
  py.runPython("import sys; sys.path.insert(0, '/engine')");
  api = py.pyimport("elevlab.webapi");
}

self.onmessage = async (ev: MessageEvent) => {
  const msg = ev.data;
  if (msg.type === "boot") {
    ready = boot(msg.engineUrl);
    try {
      await ready;
      self.postMessage({ type: "ready" });
    } catch (e) {
      self.postMessage({ type: "boot-error", error: String(e) });
    }
    return;
  }
  const { id, fn, args } = msg as Req;
  try {
    await ready;
    if (!api) throw new Error("engine not loaded");
    const text = api[fn](...args);
    const out = JSON.parse(text);
    if (out.ok === false) self.postMessage({ id, ok: false, error: out.error, trace: out.trace });
    else self.postMessage({ id, ok: true, value: out });
  } catch (e) {
    self.postMessage({ id, ok: false, error: String(e) });
  }
};

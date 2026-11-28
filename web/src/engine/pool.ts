// Engine workers: one "editor" worker for quick calls (validate, check, summarize) and a pool of
// N workers for Monte Carlo batches. Replication i of a seed is always the same simulated day, so
// results don't depend on which worker runs it or in what order.

type Pending = { resolve: (v: any) => void; reject: (e: Error) => void };

export class EngineError extends Error {
  trace?: string;
  constructor(message: string, trace?: string) {
    super(message);
    this.trace = trace;
  }
}

let manifestPromise: Promise<{ version: string; sha256: string }> | null = null;
export function engineManifest() {
  manifestPromise ??= fetch(new URL("engine/manifest.json", document.baseURI)).then((r) => r.json());
  return manifestPromise;
}

export class EngineWorker {
  private worker: Worker;
  private nextId = 1;
  private pending = new Map<number, Pending>();
  readonly ready: Promise<void>;
  busy = false;

  constructor() {
    this.worker = new Worker(new URL("./sim.worker.ts", import.meta.url), { type: "module" });
    this.ready = new Promise((resolve, reject) => {
      this.worker.onmessage = (ev) => {
        const m = ev.data;
        if (m.type === "ready") return resolve();
        if (m.type === "boot-error") return reject(new EngineError(`Couldn't start the Python engine: ${m.error}`));
        const p = this.pending.get(m.id);
        if (!p) return;
        this.pending.delete(m.id);
        m.ok ? p.resolve(m.value) : p.reject(new EngineError(m.error, m.trace));
      };
      this.worker.onerror = (e) => reject(new EngineError(`Engine worker failed: ${e.message}`));
    });
    engineManifest().then((m) => {
      const url = new URL(`engine/elevlab.zip?v=${m.sha256}`, document.baseURI).toString();
      this.worker.postMessage({ type: "boot", engineUrl: url });
    });
  }

  call<T = any>(fn: string, ...args: unknown[]): Promise<T> {
    const id = this.nextId++;
    return new Promise<T>((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.worker.postMessage({ id, fn, args });
    });
  }

  terminate() {
    this.worker.terminate();
    for (const p of this.pending.values()) p.reject(new EngineError("cancelled"));
    this.pending.clear();
  }
}

let editor: EngineWorker | null = null;
/** Shared worker for quick calls from the editors. */
export function editorEngine(): EngineWorker {
  editor ??= new EngineWorker();
  return editor;
}

export interface BatchRequest {
  building: string;        // JSON or YAML text
  scenario: string;        // YAML text
  algorithm: { name: string; code: string };
  replications: number;
  seed?: number;
  scoreProfile?: string;
  workers: number;
}

export interface BatchProgress {
  done: number;
  total: number;
  workersReady: number;
}

/** Workers kept alive across several batches (a sweep runs many), so Python boots only once each. */
export class WorkerPool {
  readonly workers: EngineWorker[];
  constructor(n: number) {
    this.workers = Array.from({ length: Math.max(1, n) }, () => new EngineWorker());
  }
  terminate() {
    this.workers.forEach((w) => w.terminate());
  }
}

export class BatchRunner {
  private workers: EngineWorker[] = [];
  private cancelled = false;

  /** With a pool, its workers are used and left running; without one, workers are made and closed per batch. */
  constructor(private pool?: WorkerPool) {}

  cancel() {
    this.cancelled = true;
    this.workers.forEach((w) => w.terminate());
  }

  async run(req: BatchRequest, onProgress: (p: BatchProgress) => void): Promise<any> {
    const t0 = performance.now();
    const n = req.replications;
    const size = Math.max(1, Math.min(req.workers, n));
    this.workers = this.pool ? this.pool.workers.slice(0, size) : Array.from({ length: size }, () => new EngineWorker());
    let ready = 0;
    const results: any[] = [];
    let next = 0;
    const report = () => onProgress({ done: results.length, total: n, workersReady: ready });
    report();
    const loop = async (w: EngineWorker) => {
      await w.ready;
      ready++;
      report();
      while (!this.cancelled && next < n) {
        const i = next++;
        const out = await w.call("run_replication", req.building, req.scenario, req.algorithm.code,
                                 req.algorithm.name, i, req.seed ?? null);
        results.push(out.result);
        report();
      }
    };
    try {
      await Promise.all(this.workers.map(loop));
    } finally {
      if (!this.pool) this.workers.forEach((w) => w.terminate());
    }
    if (this.cancelled) throw new EngineError("cancelled");
    const first = results[0];
    const out = await editorEngine().call("summarize", JSON.stringify(results), req.building, req.scenario,
      first.algorithm_name, first.algorithm_hash, req.scoreProfile ?? null, req.seed ?? null,
      (performance.now() - t0) / 1000);
    const batch = out.batch;
    batch.traffic_info = first.traffic_info;
    batch.workers = size;
    return batch;
  }
}

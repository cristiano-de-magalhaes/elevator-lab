// Live mode / replay player. The Python engine (in its own worker) simulates ahead of the playback
// head in chunks; the page plays the frames at the chosen speed and interpolates car positions.
// Interventions "rewind": the session restarts with the new intervention list and silently
// re-simulates up to the current moment (identical history, then the change applies).
import { EngineWorker } from "./pool";

export type CarFrame = [number, number, number, number, number, number | null, number, number?];  // last: carrying freight
export interface Frame {
  t: number;
  c: CarFrame[];
  w: [number, number, number, number, number][];
  k: [number, number, number][];
}
export interface LiveEvent { t: number; kind: string; [k: string]: any }
export interface Intervention { tick: number; kind: string; [k: string]: any }
export interface Layout {
  name: string; lowest: number; highest: number; lobby_floors: number[];
  wings: { id: string; call_mode: string; start_mode: string; keypad_floors: number[]; keys: string[]; cars: { id: string; capacity: number; served: number[] }[] }[];
  populated: number[]; tick_s: number; window_start: number; duration_s: number; drain_s: number; long_wait_s: number;
  model: string; scenario: string; algorithm: string; seed: number; replication: number;
}
export interface LiveSource {
  building: string; scenario: string; algorithm: { name: string; code: string };
  replication: number; seed?: number;
}

export const STATE = { IDLE: 0, MOVING: 1, OPENING: 2, OPEN: 3, CLOSING: 4, OUT: 5 };

export class LivePlayer {
  private worker = new EngineWorker();
  layout!: Layout;
  frames: Frame[] = [];
  events: LiveEvent[] = [];
  interventions: Intervention[] = [];
  computedT = 0;
  done = false;
  T = 0;
  speed = 20;
  playing = false;
  busy: string | null = null;        // what the worker is doing (for the UI)
  error: string | null = null;
  private filling = false;
  onChange: () => void = () => {};

  constructor(private src: LiveSource, interventions: Intervention[] = []) {
    this.interventions = [...interventions];
  }

  get ready() { return this.worker.ready; }

  async start() {
    this.busy = "Starting the Python engine…";
    this.onChange();
    await this.worker.ready;
    await this.restart(0);
  }

  private async restart(tick: number) {
    while (this.filling) await new Promise((r) => setTimeout(r, 50));   // no stale chunk after the cut
    const s = this.src;
    const cut = tick * (this.layout?.tick_s ?? 0);
    this.frames = this.frames.filter((f) => f.t < cut);      // history after `tick` is re-simulated
    this.events = this.events.filter((e) => e.t < cut);
    this.busy = tick ? "Re-simulating up to this moment…" : "Preparing the day…";
    this.onChange();
    const r = await this.worker.call("live_start", s.building, s.scenario, s.algorithm.code, s.algorithm.name,
      s.replication, s.seed ?? null, JSON.stringify(this.interventions), tick);
    this.layout = r.layout;
    this.computedT = r.layout.t;
    this.done = false;
    this.busy = null;
    await this.fill(this.computedT + 60);
  }

  /** Make sure frames exist up to `target` seconds. */
  async fill(target: number) {
    if (this.filling || this.done) return;
    this.filling = true;
    try {
      while (!this.done && this.computedT < target) {
        const chunk = Math.min(target, this.computedT + Math.max(120, this.speed * 4));
        const r = await this.worker.call("live_advance", chunk, 2, 6000);
        this.frames.push(...r.frames);
        this.events.push(...r.events);
        this.computedT = r.t;
        this.done = r.done;
        this.onChange();
      }
    } catch (e: any) {
      this.error = e.message;
      this.playing = false;
      this.onChange();
    } finally {
      this.filling = false;
    }
  }

  /** Called every animation frame with the real elapsed seconds. */
  advance(realDt: number) {
    if (this.playing) {
      this.T = Math.min(this.T + realDt * this.speed, this.computedT);
      if (this.done && this.T >= this.computedT) this.playing = false;
    }
    const lead = Math.max(30, this.speed * 4);
    if (!this.done && this.computedT - this.T < lead) this.fill(this.T + 2 * lead);
  }

  async seek(t: number) {
    this.T = Math.max(0, t);
    if (this.T > this.computedT && !this.done) {
      this.busy = "Simulating ahead…";
      this.onChange();
      await this.fill(this.T + 30);
      this.busy = null;
    }
    this.T = Math.min(this.T, this.computedT);
    this.onChange();
  }

  /** Index of the last frame at or before t. */
  private index(t: number) {
    const f = this.frames;
    let lo = 0, hi = f.length - 1;
    if (hi < 0) return -1;
    while (lo < hi) {
      const mid = (lo + hi + 1) >> 1;
      if (f[mid].t <= t) lo = mid; else hi = mid - 1;
    }
    return lo;
  }

  /** The frame at time t, with car positions interpolated between samples. */
  frameAt(t: number): Frame | null {
    const i = this.index(t);
    if (i < 0) return null;
    const a = this.frames[i], b = this.frames[i + 1];
    if (!b || b.t <= a.t) return a;
    const k = Math.min(1, Math.max(0, (t - a.t) / (b.t - a.t)));
    return { ...a, t, c: a.c.map((car, j) => [car[0] + (b.c[j][0] - car[0]) * k, ...car.slice(1)] as CarFrame) };
  }

  eventsUntil(t: number) {
    return this.events.filter((e) => e.t <= t);
  }

  async intervene(iv: Omit<Intervention, "tick">) {
    const tick = Math.round(this.T / this.layout.tick_s);
    const cut = tick * this.layout.tick_s;
    const wasPlaying = this.playing;
    this.playing = false;
    this.interventions.push({ tick, ...iv } as Intervention);
    try {
      await this.restart(tick);
      this.T = cut;
      this.playing = wasPlaying;
    } catch (e: any) {
      this.interventions.pop();
      this.error = e.message;
      this.busy = null;
      await this.restart(tick).catch(() => {});
    }
    this.onChange();
  }

  /** Simulate the rest of the day (keeping its frames for playback) and score it. */
  async finishAndScore(scoreProfile?: string) {
    this.busy = "Simulating the rest of the day…";
    this.onChange();
    try {
      while (this.filling) await new Promise((r) => setTimeout(r, 50));   // let a background chunk finish
      await this.fill(Number.POSITIVE_INFINITY);
      this.busy = "Scoring…";
      this.onChange();
      const r = await this.worker.call("live_result", scoreProfile ?? null);
      return r.batch;
    } finally {
      this.busy = null;
      this.onChange();
    }
  }

  dispose() {
    this.worker.terminate();
  }
}

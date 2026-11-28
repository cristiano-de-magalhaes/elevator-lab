// Canvas drawing of the building: floors as rows; per wing a hall column (people waiting, ▲ up / ▼ down,
// ⌨ typing) and one shaft per elevator. Cars show their load, doors, direction and service state.
import { Frame, Layout, STATE } from "../engine/live";

const LABEL_W = 46, HALL_W = 78, CAR_W = 44, CAR_GAP = 6, WING_GAP = 22, HEAD_H = 40, PAD = 8;

function cssVar(name: string) {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || "#888";
}

export interface HallRef { wing: number; floor: number }

export class BuildingView {
  canvas: HTMLCanvasElement;
  private ctx: CanvasRenderingContext2D;
  private rowH = 18;
  private scale = 1;
  private xs: { hall: number; cars: number[] }[] = [];
  selected: HallRef | null = null;
  onSelect: (h: HallRef) => void = () => {};

  constructor(private layout: Layout) {
    this.canvas = document.createElement("canvas");
    this.canvas.className = "building-canvas";
    this.canvas.setAttribute("role", "img");
    this.ctx = this.canvas.getContext("2d")!;
    this.canvas.addEventListener("click", (ev) => {
      const hit = this.hit(ev.offsetX / this.scale, ev.offsetY / this.scale);
      if (hit) {
        this.selected = hit;
        this.onSelect(hit);
      }
    });
    this.computeX();
  }

  private computeX() {
    let x = LABEL_W;
    this.xs = this.layout.wings.map((w) => {
      const hall = x;
      x += HALL_W;
      const cars = w.cars.map(() => {
        const cx = x;
        x += CAR_W + CAR_GAP;
        return cx;
      });
      x += WING_GAP;
      return { hall, cars };
    });
  }

  get width() {
    return LABEL_W + this.layout.wings.reduce((a, w) => a + HALL_W + w.cars.length * (CAR_W + CAR_GAP) + WING_GAP, 0);
  }

  private y(floorPos: number) {
    return HEAD_H + (this.layout.highest - floorPos) * this.rowH + this.rowH / 2;
  }

  private hit(x: number, y: number): HallRef | null {
    const floor = Math.round(this.layout.highest - (y - HEAD_H - this.rowH / 2) / this.rowH);
    if (floor < this.layout.lowest || floor > this.layout.highest) return null;
    for (let i = 0; i < this.xs.length; i++) {
      const xs = this.xs[i];
      const end = xs.cars.length ? xs.cars[xs.cars.length - 1] + CAR_W : xs.hall + HALL_W;
      if (x >= xs.hall && x <= end) return { wing: i, floor };
    }
    return null;
  }

  /** Fit to the container: width as given, row height from the available height. */
  resize(containerW: number, maxH: number) {
    const floors = this.layout.highest - this.layout.lowest + 1;
    this.rowH = Math.max(11, Math.min(26, Math.floor((maxH - HEAD_H - PAD) / floors)));
    const w = this.width, h = HEAD_H + floors * this.rowH + PAD;
    this.scale = Math.min(1, containerW / w);
    const dpr = window.devicePixelRatio || 1;
    this.canvas.width = Math.round(w * this.scale * dpr);
    this.canvas.height = Math.round(h * this.scale * dpr);
    this.canvas.style.width = `${Math.round(w * this.scale)}px`;
    this.canvas.style.height = `${Math.round(h * this.scale)}px`;
    this.ctx.setTransform(dpr * this.scale, 0, 0, dpr * this.scale, 0, 0);
  }

  draw(frame: Frame | null, callModes: Record<string, string>) {
    const L = this.layout, ctx = this.ctx, r = this.rowH;
    const c = {
      surface: cssVar("--surface"), surface2: cssVar("--surface-2"), grid: cssVar("--grid"), text: cssVar("--text"),
      text2: cssVar("--text-2"), text3: cssVar("--text-3"), accent: cssVar("--accent"), series: cssVar("--series-1"),
      critical: cssVar("--critical"), criticalInk: cssVar("--critical-ink"), warningInk: cssVar("--warning-ink"),
      border: cssVar("--border-strong"), accentInk: cssVar("--accent-ink"),
    };
    const W = this.width, H = HEAD_H + (L.highest - L.lowest + 1) * r + PAD;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = c.surface;
    ctx.fillRect(0, 0, W, H);
    ctx.textBaseline = "middle";
    const font = (size: number, weight = 400) => `${weight} ${size}px system-ui, -apple-system, sans-serif`;
    const lobby = new Set(L.lobby_floors);

    // floors
    for (let f = L.lowest; f <= L.highest; f++) {
      const y = this.y(f);
      ctx.strokeStyle = c.grid;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(LABEL_W - 4, y + r / 2);
      ctx.lineTo(W, y + r / 2);
      ctx.stroke();
      ctx.fillStyle = lobby.has(f) ? c.accentInk : c.text2;
      ctx.font = font(Math.min(12, r - 3), lobby.has(f) ? 700 : 400);
      ctx.textAlign = "right";
      ctx.fillText(String(f), LABEL_W - 10, y);
    }
    if (this.selected) {
      const xs = this.xs[this.selected.wing];
      ctx.strokeStyle = c.accent;
      ctx.lineWidth = 2;
      ctx.strokeRect(xs.hall + 1, this.y(this.selected.floor) - r / 2 + 1, HALL_W - 6, r - 2);
    }

    const halls = new Map<string, [number, number, number]>();
    for (const [wi, f, up, down, longest] of frame?.w ?? []) halls.set(`${wi}|${f}`, [up, down, longest]);
    const typing = new Map<string, number>();
    for (const [wi, f, n] of frame?.k ?? []) typing.set(`${wi}|${f}`, n);

    L.wings.forEach((wing, wi) => {
      const xs = this.xs[wi];
      // wing header
      ctx.textAlign = "left";
      ctx.fillStyle = c.text;
      ctx.font = font(12, 700);
      ctx.fillText(`Wing ${wing.id}`, xs.hall, 12);
      ctx.fillStyle = c.text2;
      ctx.font = font(11);
      const mode = callModes[wing.id] ?? wing.call_mode;
      ctx.fillText({ up_down: "up/down buttons", keypad: "keypad", hybrid: "hybrid" }[mode] ?? mode, xs.hall, 27);
      wing.cars.forEach((car, ci) => {
        ctx.textAlign = "center";
        ctx.fillStyle = c.text2;
        ctx.font = font(11, 600);
        ctx.fillText(car.id, xs.cars[ci] + CAR_W / 2, 27);
      });

      // halls
      ctx.textAlign = "left";
      for (let f = L.lowest; f <= L.highest; f++) {
        const h = halls.get(`${wi}|${f}`), k = typing.get(`${wi}|${f}`);
        if (!h && !k) continue;
        const y = this.y(f);
        let x = xs.hall + 2;
        ctx.font = font(Math.min(11, r - 4), 600);
        if (h) {
          const late = h[2] > L.long_wait_s;
          ctx.fillStyle = late ? c.warningInk : c.text;
          const label = `${h[0] ? `▲${h[0]}` : ""}${h[0] && h[1] ? " " : ""}${h[1] ? `▼${h[1]}` : ""}`;
          ctx.fillText(label, x, y);
          x += ctx.measureText(label).width + 4;
          if (late) {
            ctx.font = font(Math.min(10, r - 5));
            const s = `${Math.round(h[2])}s`;
            ctx.fillText(s, x, y);
            x += ctx.measureText(s).width + 4;
          }
        }
        if (k && x < xs.hall + HALL_W - 18) {
          ctx.fillStyle = c.text3;
          ctx.font = font(Math.min(10, r - 5));
          ctx.fillText(`⌨${k}`, x, y);
        }
      }

      // shafts and cars
      wing.cars.forEach((car, ci) => {
        const x = xs.cars[ci];
        const served = new Set(car.served);
        for (let f = L.lowest; f <= L.highest; f++) {
          ctx.fillStyle = served.has(f) ? c.surface2 : c.surface;
          ctx.fillRect(x, this.y(f) - r / 2 + 1, CAR_W, r - 1);
        }
        ctx.strokeStyle = c.grid;
        ctx.lineWidth = 1;
        ctx.strokeRect(x + 0.5, HEAD_H + 0.5, CAR_W - 1, (L.highest - L.lowest + 1) * r);
        const cf = frame?.c[L.wings.slice(0, wi).reduce((a, w) => a + w.cars.length, 0) + ci];
        if (!cf) return;
        const [pos, load, state, dir, announced, target, , freight] = cf;
        if (target !== null && state === STATE.MOVING) {
          ctx.fillStyle = c.accent;
          ctx.beginPath();
          ctx.arc(x + CAR_W / 2, this.y(target), 3, 0, Math.PI * 2);
          ctx.fill();
        }
        const cy = this.y(pos), ch = Math.max(9, r - 3), top = cy - ch / 2, cx = x + 3, cw = CAR_W - 6;
        const out = state === STATE.OUT;
        const open = state === STATE.OPEN || state === STATE.OPENING;
        ctx.fillStyle = c.surface;
        ctx.fillRect(cx, top, cw, ch);
        const frac = freight ? 1 : Math.min(1, load / car.capacity);     // freight rides alone and fills the car
        if (frac > 0) {
          ctx.fillStyle = c.series;
          ctx.fillRect(cx, top + ch * (1 - frac), cw, ch * frac);
        }
        ctx.lineWidth = open ? 2.5 : 1.5;
        ctx.strokeStyle = out ? c.critical : open ? c.accent : c.text;
        ctx.strokeRect(cx, top, cw, ch);
        if (open) {                     // a gap in the middle = doors open
          ctx.fillStyle = c.surface;
          ctx.fillRect(cx + cw / 2 - 2, top + 1.5, 4, ch - 3);
        }
        if (out) {
          ctx.strokeStyle = c.critical;
          ctx.beginPath();
          ctx.moveTo(cx, top);
          ctx.lineTo(cx + cw, top + ch);
          ctx.moveTo(cx + cw, top);
          ctx.lineTo(cx, top + ch);
          ctx.stroke();
        }
        ctx.textAlign = "center";
        ctx.font = font(Math.min(11, ch - 2), 700);
        ctx.fillStyle = out ? c.criticalInk : frac > 0.55 ? "#ffffff" : c.text;
        const arrow = (state === STATE.MOVING ? dir : announced) > 0 ? "▲" : (state === STATE.MOVING ? dir : announced) < 0 ? "▼" : "";
        ctx.fillText(out ? "OUT" : freight ? `${arrow}▣` : `${arrow}${load}`, cx + cw / 2, cy + 0.5);
      });
    });
  }
}

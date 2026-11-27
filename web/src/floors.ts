// Floor-set notation, same as the engine: "0", "-2..15", "0,16..29", "all".

export function parseFloorSet(spec: unknown, lowest: number, highest: number): number[] {
  const out = new Set<number>();
  const add = (a: number, b: number) => {
    for (let f = Math.max(a, lowest); f <= Math.min(b, highest); f++) out.add(f);
  };
  const walk = (v: unknown) => {
    if (v === null || v === undefined) return;
    if (typeof v === "number") return add(v, v);
    if (Array.isArray(v)) return v.forEach(walk);
    const text = String(v).trim();
    if (text.toLowerCase() === "all") return add(lowest, highest);
    for (const part of text.split(",")) {
      const p = part.trim();
      if (!p) continue;
      const m = p.match(/^(-?\d+)\.\.(-?\d+)$/);
      if (m) add(Number(m[1]), Number(m[2]));
      else if (/^-?\d+$/.test(p)) add(Number(p), Number(p));
    }
  };
  walk(spec);
  return [...out].sort((a, b) => a - b);
}

export function formatFloorSet(floors: Iterable<number>): string {
  const fs = [...new Set(floors)].sort((a, b) => a - b);
  const parts: string[] = [];
  let i = 0;
  while (i < fs.length) {
    let j = i;
    while (j + 1 < fs.length && fs[j + 1] === fs[j] + 1) j++;
    parts.push(i === j ? `${fs[i]}` : `${fs[i]}..${fs[j]}`);
    i = j + 1;
  }
  return parts.join(",");
}

export type FloorSetting = { profile?: string; population?: number | "auto" };

/** floor_groups (later groups override earlier ones) -> per-floor settings. */
export function expandGroups(groups: any[] | undefined, lowest: number, highest: number): Map<number, FloorSetting> {
  const map = new Map<number, FloorSetting>();
  for (let f = lowest; f <= highest; f++) map.set(f, {});
  for (const g of groups ?? []) {
    for (const f of parseFloorSet(g?.floors, lowest, highest)) {
      const cur = { ...map.get(f) };
      if (g.profile !== undefined) cur.profile = g.profile ?? undefined;
      if (g.population !== undefined) cur.population = g.population === "auto" ? "auto" : Number(g.population);
      map.set(f, cur);
    }
  }
  return map;
}

/** Per-floor settings -> compact floor_groups (consecutive identical floors merged). */
export function compressGroups(map: Map<number, FloorSetting>): any[] {
  const floors = [...map.keys()].sort((a, b) => a - b);
  const key = (s: FloorSetting) => `${s.profile ?? ""}|${s.population ?? ""}`;
  const out: any[] = [];
  let i = 0;
  while (i < floors.length) {
    const s0 = map.get(floors[i])!;
    let j = i;
    while (j + 1 < floors.length && floors[j + 1] === floors[j] + 1 && key(map.get(floors[j + 1])!) === key(s0)) j++;
    if (s0.profile !== undefined || (s0.population !== undefined && s0.population !== 0)) {
      const g: any = { floors: i === j ? `${floors[i]}` : `${floors[i]}..${floors[j]}` };
      if (s0.profile !== undefined) g.profile = s0.profile;
      g.population = s0.population ?? 0;
      out.push(g);
    }
    i = j + 1;
  }
  return out;
}

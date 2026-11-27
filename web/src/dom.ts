// Tiny DOM helpers: h("div", {class: "x", on: {click: fn}}, child, ...) and s(...) for SVG.

export type Child = Node | string | number | null | undefined | false | Child[];
export type Attrs = Record<string, any> & { on?: Record<string, (ev: any) => void> };

const PROPS = new Set(["value", "checked", "disabled", "selected", "indeterminate", "readOnly", "spellcheck"]);

function append(el: Element, children: Child[]) {
  for (const c of children) {
    if (c === null || c === undefined || c === false) continue;
    if (Array.isArray(c)) append(el, c);
    else el.append(c instanceof Node ? c : String(c));
  }
}

function apply(el: Element, attrs: Attrs | null | undefined) {
  if (!attrs) return;
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "on") {
      for (const [ev, fn] of Object.entries(v as Record<string, any>)) el.addEventListener(ev, fn);
    } else if (PROPS.has(k)) {
      (el as any)[k] = v;
    } else if (v === true) {
      el.setAttribute(k, "");
    } else if (v !== false && v !== null && v !== undefined) {
      el.setAttribute(k, String(v));
    }
  }
}

export function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs?: Attrs | null, ...children: Child[]) {
  const el = document.createElement(tag);
  apply(el, attrs);
  append(el, children);
  return el;
}

export function s(tag: string, attrs?: Attrs | null, ...children: Child[]): SVGElement {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  apply(el, attrs);
  append(el, children);
  return el;
}

export function icon(name: "ok" | "warn" | "error" | "info"): HTMLElement {
  const glyph = { ok: "✓", warn: "!", error: "×", info: "i" }[name];
  return h("span", { class: `icon icon-${name}`, "aria-hidden": "true" }, glyph);
}

export function fmt(v: number | null | undefined, digits = 1): string {
  if (v === null || v === undefined || Number.isNaN(v)) return "–";
  return v.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function pct(v: number | null | undefined): string {
  return v === null || v === undefined ? "–" : `${fmt(100 * v, 1)} %`;
}

export function clock(seconds: number): string {
  const s = Math.round(seconds);
  return `${String(Math.floor(s / 3600)).padStart(2, "0")}:${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}`;
}

export function download(filename: string, text: string, type = "text/plain") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const a = h("a", { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function debounce<T extends (...a: any[]) => void>(fn: T, ms: number): T {
  let t: number | undefined;
  return ((...a: any[]) => {
    clearTimeout(t);
    t = window.setTimeout(() => fn(...a), ms);
  }) as T;
}

/** replaceChildren that skips null/false children (like h() does). */
export function fill(el: Element, ...children: Child[]) {
  el.replaceChildren();
  append(el, children);
}

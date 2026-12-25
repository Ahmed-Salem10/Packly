import type { Gradient, Layer, Stroke } from "./model";
import { newId, pathLayer } from "./model";
import type { Matrix, Seg } from "./paths";
import { IDENTITY, at, boundsOf, boxed, parsePath, pathText, times, transformed } from "./paths";

/**
 * Reads an SVG into plain outlines. The file itself is never shown, kept or
 * sent: only shapes from the list below come out of it, as numbers, so a
 * script, a link or a style inside the file has no way through.
 */
export interface SvgPart {
  segs: Seg[];
  fill: string | null;
  gradient: Gradient | null;
  rule: "nonzero" | "evenodd";
  stroke: string | null;
  strokeWidth: number;
  dashed: boolean;
  opacity: number;
  /** Names of the element and its groups, to tell cut lines from folds. */
  label: string;
}
export interface SvgDrawing {
  w: number;
  h: number;
  /** The physical size, when the file states one. */
  mm: { w: number; h: number } | null;
  parts: SvgPart[];
  /** What was left out, in Arabic. */
  skipped: string[];
}
export class SvgError extends Error {}

export const MAX_SVG_BYTES = 3 * 1_048_576;
const MAX_ELEMENTS = 20_000;
const MM: Record<string, number> = { mm: 1, cm: 10, in: 25.4, pt: 25.4 / 72, pc: 25.4 / 6 };
const SKIPPED: Record<string, string> = {
  text: "نصوص", image: "صور", foreignObject: "محتوى خارجي", mask: "أقنعة", clipPath: "أقنعة قص", filter: "تأثيرات", pattern: "نقوش",
};
const NAMED: Record<string, string> = {
  black: "#000000", white: "#ffffff", red: "#ff0000", green: "#008000", lime: "#00ff00", blue: "#0000ff", yellow: "#ffff00", cyan: "#00ffff",
  magenta: "#ff00ff", gray: "#808080", grey: "#808080", orange: "#ffa500", purple: "#800080", brown: "#a52a2a", pink: "#ffc0cb", navy: "#000080",
  gold: "#ffd700", silver: "#c0c0c0", maroon: "#800000", teal: "#008080", olive: "#808000",
};
const hex2 = (v: number) => Math.round(Math.min(255, Math.max(0, v))).toString(16).padStart(2, "0");

/** `null` for none, `undefined` when it cannot be read. */
export function readColor(value: string, current = "#000000"): string | null | undefined {
  const v = value.trim().toLowerCase();
  if (v === "none" || v === "transparent") return null;
  if (v === "currentcolor") return current;
  if (/^#[0-9a-f]{3,4}$/.test(v)) return `#${v.slice(1, 4).replace(/./g, "$&$&")}`;
  if (/^#[0-9a-f]{6}([0-9a-f]{2})?$/.test(v)) return v.slice(0, 7);
  const rgb = /^rgba?\(\s*([\d.]+)(%?)[\s,]+([\d.]+)%?[\s,]+([\d.]+)%?/.exec(v);
  if (rgb) return `#${[rgb[1], rgb[3], rgb[4]].map((n) => hex2(Number(n) * (rgb[2] ? 2.55 : 1))).join("")}`;
  return NAMED[v];
}

function readTransform(value: string | null): Matrix {
  let m = IDENTITY;
  for (const [, name, args = ""] of (value ?? "").matchAll(/(\w+)\s*\(([^)]*)\)/g)) {
    const n = (args.match(/[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?/g) ?? []).map(Number);
    const [a = 0, b, c = 0] = n;
    const r = (a * Math.PI) / 180;
    if (name === "matrix" && n.length === 6) m = times(m, n as unknown as Matrix);
    else if (name === "translate") m = times(m, [1, 0, 0, 1, a, b ?? 0]);
    else if (name === "scale") m = times(m, [a, 0, 0, b ?? a, 0, 0]);
    else if (name === "rotate") m = times(times(times(m, [1, 0, 0, 1, b ?? 0, c]), [Math.cos(r), Math.sin(r), -Math.sin(r), Math.cos(r), 0, 0]), [1, 0, 0, 1, -(b ?? 0), -c]);
    else if (name === "skewX") m = times(m, [1, 0, Math.tan(r), 1, 0, 0]);
    else if (name === "skewY") m = times(m, [1, Math.tan(r), 0, 1, 0, 0]);
  }
  return m;
}

/** Simple rules only (`.a`, `#a`, `path`): what drawing programs write. */
function readRules(root: Element): [string, Map<string, string>][] {
  const rules: [string, Map<string, string>][] = [];
  for (const style of root.getElementsByTagName("style"))
    for (const [, selectors = "", body = ""] of (style.textContent).replace(/\/\*[\s\S]*?\*\//g, "").matchAll(/([^{}]+)\{([^{}]*)\}/g))
      for (const selector of selectors.split(",")) if (/^[.#]?[\w-]+$/.test(selector.trim())) rules.push([selector.trim(), declarations(body)]);
  return rules;
}
const declarations = (text: string) =>
  new Map(text.split(";").flatMap((d): [string, string][] => {
    const i = d.indexOf(":");
    return i < 0 ? [] : [[d.slice(0, i).trim().toLowerCase(), d.slice(i + 1).replace("!important", "").trim()]];
  }));

interface Look {
  color: string;
  fill: string;
  stroke: string;
  width: number;
  dash: string;
  rule: string;
  opacity: number;
  fillOpacity: number;
  strokeOpacity: number;
}
const START: Look = { color: "#000000", fill: "#000000", stroke: "none", width: 1, dash: "none", rule: "nonzero", opacity: 1, fillOpacity: 1, strokeOpacity: 1 };

export function readSvg(text: string): SvgDrawing {
  if (text.length > MAX_SVG_BYTES) throw new SvgError("ملف SVG أكبر من 3 ميجابايت. بسّطه من برنامج الرسم ثم حاول مرة أخرى.");
  const root = new DOMParser().parseFromString(text, "image/svg+xml").documentElement;
  if (root.localName !== "svg" || root.getElementsByTagName("parsererror").length > 0) throw new SvgError("الملف ليس SVG سليماً.");
  if (root.getElementsByTagName("*").length > MAX_ELEMENTS) throw new SvgError("الرسم معقد جداً. بسّطه من برنامج الرسم ثم حاول مرة أخرى.");
  const rules = readRules(root);
  const skipped = new Set<string>();
  const parts: SvgPart[] = [];
  const byId = (href: string | null) => (href?.startsWith("#") ? root.querySelector(`[id="${CSS.escape(href.slice(1))}"]`) : null);
  const number = (el: Element, name: string) => {
    const v = parseFloat(el.getAttribute(name) ?? "0");
    return Number.isFinite(v) ? v : 0;
  };

  const lookOf = (el: Element, up: Look): Look | null => {
    const classes = (el.getAttribute("class") ?? "").split(/\s+/);
    const matching = rules.filter(([s]) => (s.startsWith(".") ? classes.includes(s.slice(1)) : s.startsWith("#") ? el.id === s.slice(1) : el.localName === s));
    const inline = declarations(el.getAttribute("style") ?? "");
    const get = (name: string) => inline.get(name) ?? matching.findLast(([, d]) => d.has(name))?.[1].get(name) ?? el.getAttribute(name) ?? undefined;
    if (get("display") === "none" || get("visibility") === "hidden") return null;
    const part = (name: string, inherited: number) => {
      const v = get(name);
      if (v === undefined) return inherited;
      const n = parseFloat(v) / (v.endsWith("%") ? 100 : 1);
      return Number.isFinite(n) ? Math.min(1, Math.max(0, n)) : inherited;
    };
    const width = parseFloat(get("stroke-width") ?? "");
    const kept = (name: string, inherited: string) => {
      const v = get(name);
      return v === undefined || v === "inherit" ? inherited : v;
    };
    return {
      color: readColor(kept("color", up.color), up.color) ?? up.color,
      fill: kept("fill", up.fill), stroke: kept("stroke", up.stroke), dash: kept("stroke-dasharray", up.dash), rule: kept("fill-rule", up.rule),
      width: Number.isFinite(width) ? Math.max(0, width) : up.width,
      // Group opacity is multiplied down: right unless its shapes overlap.
      opacity: up.opacity * part("opacity", 1),
      fillOpacity: part("fill-opacity", up.fillOpacity), strokeOpacity: part("stroke-opacity", up.strokeOpacity),
    };
  };

  const paint = (value: string, look: Look): { color: string | null; gradient: Gradient | null } => {
    const url = /^url\(\s*["']?(#[^"')]+)["']?\s*\)/.exec(value);
    if (!url) return { color: readColor(value, look.color) ?? (value.trim() === "none" || value.trim() === "transparent" ? null : "#000000"), gradient: null };
    const el = byId(url[1] ?? null);
    if (!el || !/Gradient$/.test(el.localName)) {
      if (el) skipped.add(SKIPPED[el.localName] ?? "تعبئة خاصة");
      return { color: "#808080", gradient: null };
    }
    const holder = el.getElementsByTagName("stop").length > 0 ? el : byId(el.getAttribute("href") ?? el.getAttribute("xlink:href"));
    const all = [...(holder?.getElementsByTagName("stop") ?? [])].map((s) => {
      const own = declarations(s.getAttribute("style") ?? "");
      const raw = s.getAttribute("offset") ?? "0";
      const offset = parseFloat(raw) / (raw.endsWith("%") ? 100 : 1);
      return { at: Math.min(1, Math.max(0, Number.isFinite(offset) ? offset : 0)), color: readColor(own.get("stop-color") ?? s.getAttribute("stop-color") ?? "#000000") ?? "#000000" };
    });
    const stops = all.length > 5 ? [0, 1, 2, 3, 4].map((i) => all[Math.round((i * (all.length - 1)) / 4)]).filter((s) => s !== undefined) : all;
    const first = stops[0];
    if (!first || stops.length < 2) return { color: first?.color ?? "#808080", gradient: null };
    const coordinate = (name: string, fallback: number) => {
      const v = el.getAttribute(name);
      return v === null ? fallback : parseFloat(v) / (v.endsWith("%") ? 100 : 1);
    };
    const angle = (Math.atan2(coordinate("y2", 0) - coordinate("y1", 0), coordinate("x2", 1) - coordinate("x1", 0)) * 180) / Math.PI;
    return { color: first.color, gradient: { kind: el.localName === "radialGradient" ? "radial" : "linear", angle: Number.isFinite(angle) ? Math.round(angle) : 0, stops } };
  };

  const outline = (el: Element): Seg[] | null => {
    const n = (name: string) => number(el, name);
    const ellipse = (cx: number, cy: number, rx: number, ry: number) => (rx > 0 && ry > 0 ? parsePath(`M${String(cx - rx)} ${String(cy)}a${String(rx)} ${String(ry)} 0 1 0 ${String(2 * rx)} 0a${String(rx)} ${String(ry)} 0 1 0 ${String(-2 * rx)} 0Z`) : []);
    switch (el.localName) {
      case "path": return parsePath(el.getAttribute("d") ?? "");
      case "rect": {
        const [x, y, w, h] = [n("x"), n("y"), n("width"), n("height")];
        if (w <= 0 || h <= 0) return [];
        const rx = Math.min(el.hasAttribute("rx") ? n("rx") : n("ry"), w / 2);
        const ry = Math.min(el.hasAttribute("ry") ? n("ry") : n("rx"), h / 2);
        if (rx <= 0 || ry <= 0) return [["M", x, y], ["L", x + w, y], ["L", x + w, y + h], ["L", x, y + h], ["Z"]];
        const arc = (dx: number, dy: number) => `a${String(rx)} ${String(ry)} 0 0 1 ${String(dx)} ${String(dy)}`;
        return parsePath(`M${String(x + rx)} ${String(y)}h${String(w - 2 * rx)}${arc(rx, ry)}v${String(h - 2 * ry)}${arc(-rx, ry)}h${String(2 * rx - w)}${arc(-rx, -ry)}v${String(2 * ry - h)}${arc(rx, -ry)}Z`);
      }
      case "circle": return ellipse(n("cx"), n("cy"), n("r"), n("r"));
      case "ellipse": return ellipse(n("cx"), n("cy"), n("rx"), n("ry"));
      case "line": return [["M", n("x1"), n("y1")], ["L", n("x2"), n("y2")]];
      case "polyline":
      case "polygon": return parsePath(`M${el.getAttribute("points") ?? ""}${el.localName === "polygon" ? "Z" : ""}`);
      default: return null;
    }
  };

  const walk = (el: Element, m: Matrix, up: Look, label: string, depth: number) => {
    if (depth > 60 || parts.length > MAX_ELEMENTS) return;
    const name = el.localName;
    if (SKIPPED[name] !== undefined) {
      if (name !== "clipPath" && name !== "mask" && name !== "filter" && name !== "pattern") skipped.add(SKIPPED[name]);
      return;
    }
    const container = name === "g" || name === "a" || name === "switch" || (name === "svg" && depth === 0);
    const segs = container || name === "use" ? null : outline(el);
    if (!container && name !== "use" && segs === null) return;
    const look = lookOf(el, up);
    if (!look) return;
    for (const effect of ["clip-path", "mask", "filter"]) if (el.hasAttribute(effect)) skipped.add(effect === "filter" ? "تأثيرات" : "أقنعة قص");
    const matrix = times(m, readTransform(el.getAttribute("transform")));
    const own = `${label} ${el.id} ${el.getAttribute("class") ?? ""} ${el.getAttribute("inkscape:label") ?? ""} ${el.getAttribute("data-name") ?? ""}`;
    if (container) {
      for (const child of el.children) walk(child, matrix, look, own, depth + 1);
      return;
    }
    if (name === "use") {
      const target = byId(el.getAttribute("href") ?? el.getAttribute("xlink:href"));
      const moved = times(matrix, [1, 0, 0, 1, number(el, "x"), number(el, "y")]);
      if (target?.localName === "symbol") for (const child of target.children) walk(child, moved, look, own, depth + 1);
      else if (target && !target.contains(el)) walk(target, moved, look, own, depth + 1);
      return;
    }
    if (!segs || segs.length < 2) return;
    const fill = paint(look.fill, look);
    const stroke = look.width > 0 ? paint(look.stroke, look).color : null;
    if ((!fill.color || look.fillOpacity === 0) && !stroke) return;
    const opacity = look.opacity * (fill.color ? look.fillOpacity : look.strokeOpacity);
    if (opacity <= 0) return;
    parts.push({
      segs: transformed(segs, matrix), fill: look.fillOpacity === 0 ? null : fill.color, gradient: fill.gradient,
      rule: look.rule === "evenodd" ? "evenodd" : "nonzero", stroke, strokeWidth: look.width * Math.sqrt(Math.abs(matrix[0] * matrix[3] - matrix[1] * matrix[2])),
      dashed: /[1-9]/.test(look.dash), opacity, label: own.trim().toLowerCase(),
    });
  };

  const view = (root.getAttribute("viewBox") ?? "").trim().split(/[\s,]+/).map(Number);
  const [vx = 0, vy = 0, vw = 0, vh = 0] = view.length === 4 && view.every(Number.isFinite) ? view : [];
  walk(root, [1, 0, 0, 1, -vx, -vy], START, "", 0);
  if (parts.length === 0) throw new SvgError(skipped.size > 0 ? `لم نجد أشكالاً في الملف، بل ${[...skipped].join(" و")} فقط. حوّل النصوص إلى مسارات (Outlines) ثم صدّره من جديد.` : "لم نجد أشكالاً في الملف.");
  const length = (name: string) => {
    const found = /^\s*([\d.]+)\s*(mm|cm|in|pt|pc)\s*$/.exec(root.getAttribute(name) ?? "");
    return found ? Number(found[1]) * (MM[found[2] ?? ""] ?? 0) : 0;
  };
  const box = boundsOf(parts.flatMap((p) => p.segs));
  const w = vw > 0 ? vw : parseFloat(root.getAttribute("width") ?? "") || box.r;
  const h = vh > 0 ? vh : parseFloat(root.getAttribute("height") ?? "") || box.b;
  const mm = { w: length("width"), h: length("height") };
  return { w, h, mm: mm.w > 0 && mm.h > 0 ? mm : null, parts, skipped: [...skipped] };
}

/** The drawing as one group of layers in the middle of a side. */
export function svgLayers(drawing: SvgDrawing, side: { w: number; h: number }, name: string, room: number): Layer[] {
  if (drawing.parts.length > room) throw new SvgError(`في الرسم ${String(drawing.parts.length)} شكل، والمتاح على هذا الوجه ${String(room)}. ادمج الأشكال في برنامج الرسم، أو أضفه كصورة.`);
  const box = boundsOf(drawing.parts.flatMap((p) => p.segs));
  const unit = Math.min(side.w, side.h);
  // Millimetres of the packaging for one unit of the drawing.
  const k = (unit * 0.6) / Math.max(box.r - box.l, box.b - box.t, 1e-6);
  const group = drawing.parts.length > 1 ? newId() : null;
  return drawing.parts.flatMap((part, i): Layer[] => {
    const shape = boxed(part.segs);
    if (!shape) return [];
    if (shape.d.length > 60_000) throw new SvgError("في الرسم شكل مفصل جداً. بسّطه من برنامج الرسم، أو أضفه كصورة.");
    const stroke: Stroke | null = part.stroke ? { color: part.stroke, width: Math.min(0.3, Math.max(0.0005, (part.strokeWidth * k) / unit)), dashed: part.dashed } : null;
    return [pathLayer(shape.d, {
      name: drawing.parts.length > 1 ? `${name} ${String(i + 1)}`.slice(0, 60) : name.slice(0, 60),
      color: part.fill, gradient: part.gradient, rule: part.rule, stroke, opacity: Math.max(0.05, part.opacity), group,
      w: Math.min(6, Math.max(0.0001, (shape.w * k) / unit)), h: Math.min(6, Math.max(0.0001, (shape.h * k) / unit)),
      x: 0.5 + ((shape.box.l + shape.w / 2 - (box.l + box.r) / 2) * k) / side.w,
      y: 0.5 + ((shape.box.t + shape.h / 2 - (box.t + box.b) / 2) * k) / side.h,
    })];
  });
}

// ───────────── a factory's cutting drawing ─────────────

export type LineUse = "cut" | "crease" | "ignore";
export interface LineKind {
  key: string;
  color: string;
  dashed: boolean;
  count: number;
  guess: LineUse;
  parts: SvgPart[];
}

/** Lines that look the same mean the same; the buyer confirms what each means. */
export function lineKinds(drawing: SvgDrawing): LineKind[] {
  const kinds = new Map<string, LineKind>();
  for (const part of drawing.parts) {
    const color = part.stroke ?? part.fill ?? "#000000";
    const fold = /crease|fold|score|bend|perf|ثني|طي|كسر/.test(part.label);
    const cut = /cut|die|knife|قص/.test(part.label);
    const key = `${color}${part.dashed ? "-" : ""}${fold ? "f" : cut ? "c" : ""}`;
    const known = kinds.get(key);
    if (known) {
      known.count += 1;
      known.parts.push(part);
    } else kinds.set(key, { key, color, dashed: part.dashed, count: 1, guess: fold || (part.dashed && !cut) ? "crease" : "cut", parts: [part] });
  }
  return [...kinds.values()];
}

/** Lines in millimetres from the sheet's corner. `width` is the drawing's own width in millimetres. */
export function dielineOf(kinds: LineKind[], uses: Record<string, LineUse>, drawing: SvgDrawing, width: number): { cut: string; crease: string; w: number; h: number } {
  const chosen = (use: LineUse) => kinds.filter((k) => (uses[k.key] ?? k.guess) === use).flatMap((k) => k.parts.flatMap((p) => p.segs));
  const [cut, crease] = [chosen("cut"), chosen("crease")];
  if (cut.length + crease.length === 0) throw new SvgError("اختر خطوط القص أو الثني أولاً.");
  const k = width / drawing.w;
  const box = boundsOf([...cut, ...crease]);
  const m: Matrix = [k, 0, 0, k, -box.l * k, -box.t * k];
  const [w, h] = at(m, box.r, box.b);
  if (w < 10 || h < 10 || w > 2000 || h > 2000) throw new SvgError("مقاس القالب يجب أن يكون بين 10 و2000 مم. راجع العرض.");
  const text = { cut: pathText(transformed(cut, m)), crease: pathText(transformed(crease, m)) };
  if (text.cut.length > 200_000 || text.crease.length > 200_000) throw new SvgError("القالب مفصل جداً. اطلب من المصنع نسخة بخطوط القص والثني فقط.");
  return { ...text, w: Math.ceil(w), h: Math.ceil(h) };
}

import { layerBox } from "./draw";
import type { Layer, LayerChange } from "./model";
import { copyLayers, newId } from "./model";
import type { Bounds } from "./paths";

/**
 * What can be done to chosen layers, without the screen: moving, sizing,
 * grouping, ordering, lining up. `Sheet` is the side in any one unit
 * (pixels or millimetres); layers keep fractions of it.
 */
export interface Sheet {
  w: number;
  h: number;
  ctx: CanvasRenderingContext2D | null;
}
type Ids = ReadonlySet<string>;

export const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));
/** Middles stay close enough to the side to be found again. */
const place = (v: number) => clamp(v, -0.5, 1.5);
const change = (layer: Layer, to: LayerChange): Layer => ({ ...layer, ...to }) as Layer;
const turnOf = (degrees: number) => Math.round((((degrees + 540) % 360) - 180) * 100) / 100;

/** The upright box around a layer, turned or not. */
export function frameOf(sheet: Sheet, layer: Layer): Bounds {
  const box = layerBox(sheet.ctx, layer, Math.min(sheet.w, sheet.h));
  const a = (layer.rotation * Math.PI) / 180;
  const [cos, sin] = [Math.abs(Math.cos(a)), Math.abs(Math.sin(a))];
  const [hw, hh] = [(box.w * cos + box.h * sin) / 2, (box.w * sin + box.h * cos) / 2];
  const [x, y] = [layer.x * sheet.w, layer.y * sheet.h];
  return { l: x - hw, t: y - hh, r: x + hw, b: y + hh };
}
export function around(frames: Bounds[]): Bounds {
  return {
    l: Math.min(...frames.map((f) => f.l)), t: Math.min(...frames.map((f) => f.t)),
    r: Math.max(...frames.map((f) => f.r)), b: Math.max(...frames.map((f) => f.b)),
  };
}

/** Choosing one layer of a group chooses the group. */
export function withGroups(layers: Layer[], ids: Iterable<string>): string[] {
  const wanted = new Set(ids);
  const groups = new Set(layers.filter((l) => wanted.has(l.id) && l.group).map((l) => l.group));
  return layers.filter((l) => wanted.has(l.id) || (l.group && groups.has(l.group))).map((l) => l.id);
}

export const editable = (l: Layer) => !l.locked && !l.hidden;

export function moveBy(layers: Layer[], ids: Ids, dx: number, dy: number): Layer[] {
  return layers.map((l) => (ids.has(l.id) && !l.locked ? change(l, { x: place(l.x + dx), y: place(l.y + dy) }) : l));
}

/** Scale by `k`, within what the server accepts. */
export function scaled(layer: Layer, k: number): LayerChange {
  if (layer.type === "text")
    return { size: clamp(layer.size * k, 0.01, 4), ...(layer.width ? { width: clamp(layer.width * k, 0.02, 6) } : {}) };
  const by = clamp(k, 0.01 / Math.min(layer.w, layer.h), 6 / Math.max(layer.w, layer.h));
  return { w: clamp(layer.w * by, 0.003, 6), h: clamp(layer.h * by, 0.003, 6) };
}

/** Scale around a point given in the sheet's unit. */
export function scaleAround(sheet: Sheet, layers: Layer[], ids: Ids, k: number, from: { x: number; y: number }): Layer[] {
  return layers.map((l) => {
    if (!ids.has(l.id) || l.locked) return l;
    return change(l, {
      ...scaled(l, k),
      x: place((from.x + (l.x * sheet.w - from.x) * k) / sheet.w),
      y: place((from.y + (l.y * sheet.h - from.y) * k) / sheet.h),
    });
  });
}

export function turnAround(sheet: Sheet, layers: Layer[], ids: Ids, degrees: number, from: { x: number; y: number }): Layer[] {
  const a = (degrees * Math.PI) / 180;
  return layers.map((l) => {
    if (!ids.has(l.id) || l.locked) return l;
    const [dx, dy] = [l.x * sheet.w - from.x, l.y * sheet.h - from.y];
    return change(l, {
      rotation: turnOf(l.rotation + degrees),
      x: place((from.x + dx * Math.cos(a) - dy * Math.sin(a)) / sheet.w),
      y: place((from.y + dx * Math.sin(a) + dy * Math.cos(a)) / sheet.h),
    });
  });
}

/** Mirror the chosen layers, each and as one picture. */
export function flip(sheet: Sheet, layers: Layer[], ids: Ids, axis: "x" | "y"): Layer[] {
  const chosen = layers.filter((l) => ids.has(l.id));
  if (chosen.length === 0) return layers;
  const box = around(chosen.map((l) => frameOf(sheet, l)));
  const middle = axis === "x" ? (box.l + box.r) / sheet.w : (box.t + box.b) / sheet.h;
  return layers.map((l) => {
    if (!ids.has(l.id) || l.locked) return l;
    return change(l, axis === "x"
      ? { flip_x: !l.flip_x, x: place(middle - l.x), rotation: turnOf(-l.rotation) }
      : { flip_y: !l.flip_y, y: place(middle - l.y), rotation: turnOf(-l.rotation) });
  });
}

// ───────────── lining up ─────────────

export type Align = "left" | "center" | "right" | "top" | "middle" | "bottom";

/** A group counts as one thing. */
function units(sheet: Sheet, layers: Layer[], ids: Ids): { ids: Set<string>; box: Bounds }[] {
  const by = new Map<string, Layer[]>();
  for (const l of layers) if (ids.has(l.id) && !l.locked) by.set(l.group ?? l.id, [...(by.get(l.group ?? l.id) ?? []), l]);
  return [...by.values()].map((all) => ({ ids: new Set(all.map((l) => l.id)), box: around(all.map((l) => frameOf(sheet, l))) }));
}

/** To each other, or to the side when only one thing is chosen. */
export function align(sheet: Sheet, layers: Layer[], ids: Ids, how: Align): Layer[] {
  const all = units(sheet, layers, ids);
  const to = all.length > 1 ? around(all.map((u) => u.box)) : { l: 0, t: 0, r: sheet.w, b: sheet.h };
  return all.reduce((next, { ids: some, box }) => {
    const dx = how === "left" ? to.l - box.l : how === "right" ? to.r - box.r : how === "center" ? (to.l + to.r - box.l - box.r) / 2 : 0;
    const dy = how === "top" ? to.t - box.t : how === "bottom" ? to.b - box.b : how === "middle" ? (to.t + to.b - box.t - box.b) / 2 : 0;
    return moveBy(next, some, dx / sheet.w, dy / sheet.h);
  }, layers);
}

/** Equal gaps between three things or more; the outer two stay. */
export function distribute(sheet: Sheet, layers: Layer[], ids: Ids, axis: "x" | "y"): Layer[] {
  const [low, high, size] = axis === "x" ? (["l", "r", sheet.w] as const) : (["t", "b", sheet.h] as const);
  const all = units(sheet, layers, ids).sort((a, b) => a.box[low] + a.box[high] - b.box[low] - b.box[high]);
  const [first, last] = [all[0], all.at(-1)];
  if (!first || !last || all.length < 3) return layers;
  const filled = all.reduce((sum, u) => sum + u.box[high] - u.box[low], 0);
  const gap = (last.box[high] - first.box[low] - filled) / (all.length - 1);
  let from = first.box[low];
  let next = layers;
  for (const u of all) {
    const by = (from - u.box[low]) / size;
    next = axis === "x" ? moveBy(next, u.ids, by, 0) : moveBy(next, u.ids, 0, by);
    from += u.box[high] - u.box[low] + gap;
  }
  return next;
}

// ───────────── order and groups ─────────────

export type Order = "front" | "forward" | "backward" | "back";

/** The last layer is nearest the viewer. The chosen ones keep their own order. */
export function reorder(layers: Layer[], ids: Ids, to: Order): Layer[] {
  const chosen = layers.filter((l) => ids.has(l.id));
  const rest = layers.filter((l) => !ids.has(l.id));
  if (chosen.length === 0 || rest.length === 0) return layers;
  if (to === "front") return [...rest, ...chosen];
  if (to === "back") return [...chosen, ...rest];
  const edge = to === "forward" ? layers.findLastIndex((l) => ids.has(l.id)) : layers.findIndex((l) => ids.has(l.id));
  const below = layers.slice(0, edge).filter((l) => !ids.has(l.id)).length;
  // Past the neighbour, and past the whole group the neighbour belongs to.
  const step = to === "forward" ? 1 : -1;
  let place = clamp(below + step, 0, rest.length);
  const inside = (i: number) => {
    const [a, b] = [rest[i - 1], rest[i]];
    return Boolean(a?.group && a.group === b?.group);
  };
  while (inside(place)) place += step;
  return [...rest.slice(0, place), ...chosen, ...rest.slice(place)];
}

export function group(layers: Layer[], ids: Ids): Layer[] {
  if (layers.filter((l) => ids.has(l.id)).length < 2) return layers;
  const id = newId();
  const top = layers.findLastIndex((l) => ids.has(l.id));
  const joined = layers.filter((l) => ids.has(l.id)).map((l) => change(l, { group: id }));
  return [...layers.slice(0, top + 1).filter((l) => !ids.has(l.id)), ...joined, ...layers.slice(top + 1)];
}
export const ungroup = (layers: Layer[], ids: Ids): Layer[] => layers.map((l) => (ids.has(l.id) && l.group ? change(l, { group: null }) : l));

/** Copies on top, a little to the side. */
export function pasted(layers: Layer[], shift = 0.03): Layer[] {
  return copyLayers(layers).map((l) => change(l, { x: place(l.x + shift), y: place(l.y + shift), locked: null }));
}

// ───────────── snapping ─────────────

export interface Guides {
  x: number[];
  y: number[];
}
/** Lines worth stopping at: the side, its safe area, and the other layers. */
export function linesOf(sheet: Sheet, others: Layer[], inset: number): Guides {
  const x = [0, sheet.w / 2, sheet.w];
  const y = [0, sheet.h / 2, sheet.h];
  if (inset > 0) {
    x.push(inset, sheet.w - inset);
    y.push(inset, sheet.h - inset);
  }
  for (const l of others) {
    const f = frameOf(sheet, l);
    x.push(f.l, (f.l + f.r) / 2, f.r);
    y.push(f.t, (f.t + f.b) / 2, f.b);
  }
  return { x, y };
}

/** How far to nudge a moving box so that an edge or its middle meets a line. */
export function snap(box: Bounds, lines: Guides, within: number): { dx: number; dy: number; guides: Guides } {
  const one = (marks: number[], targets: number[]) => {
    let best = within;
    let by = 0;
    for (const m of marks) for (const t of targets) if (Math.abs(t - m) < best) [best, by] = [Math.abs(t - m), t - m];
    const hit = best < within ? targets.filter((t) => marks.some((m) => Math.abs(m + by - t) < 0.01)) : [];
    return { by, hit: [...new Set(hit)] };
  };
  const x = one([box.l, (box.l + box.r) / 2, box.r], lines.x);
  const y = one([box.t, (box.t + box.b) / 2, box.b], lines.y);
  return { dx: x.by, dy: y.by, guides: { x: x.hit, y: y.hit } };
}

import type { Layer, PathLayer } from "./model";
import { newId } from "./model";
import type { Matrix } from "./paths";
import { boxed, parsePath, pathText, times, transformed } from "./paths";
import { SHAPES } from "./shapes";

export type Join = "unite" | "subtract" | "intersect" | "exclude";
export const joinable = (l: Layer) => (l.type === "shape" && l.shape in SHAPES) || (l.type === "path" && l.color !== null);

/** A layer's outline in millimetres on its side. */
export function outlineOf(layer: Layer, side: { w: number; h: number }) {
  if (layer.type !== "shape" && layer.type !== "path") return [];
  const unit = Math.min(side.w, side.h);
  const a = (layer.rotation * Math.PI) / 180;
  const turn: Matrix = [Math.cos(a), Math.sin(a), -Math.sin(a), Math.cos(a), layer.x * side.w, layer.y * side.h];
  const size: Matrix = [((layer.flip_x ? -1 : 1) * layer.w * unit) / 100, 0, 0, ((layer.flip_y ? -1 : 1) * layer.h * unit) / 100, 0, 0];
  return transformed(parsePath(layer.type === "path" ? layer.d : (SHAPES[layer.shape] ?? "")), times(times(turn, size), [1, 0, 0, 1, -50, -50]));
}

/**
 * Joins outlines into one new shape that looks like the lowest of them.
 * Paper.js only calculates here; it never draws on the page.
 */
export async function join(layers: Layer[], how: Join, side: { w: number; h: number }): Promise<PathLayer | null> {
  const { default: paper } = await import("paper/dist/paper-core");
  const scope = new paper.PaperScope();
  scope.setup(new scope.Size(1, 1));
  try {
    const items = layers.map((layer) => {
      const item = new scope.CompoundPath(pathText(outlineOf(layer, side), 4));
      item.fillRule = layer.type === "path" ? layer.rule : "evenodd";
      return item;
    });
    const [first, ...rest] = items;
    const base = layers[0];
    if (!first || !base || base.type === "text" || base.type === "image") return null;
    const result = rest.reduce<paper.PathItem>((a, b) => a[how](b), first);
    const shape = boxed(parsePath(result.pathData));
    if (!shape || shape.d.length > 60_000) return null;
    const unit = Math.min(side.w, side.h);
    return {
      id: newId(), type: "path", d: shape.d, rule: "evenodd", color: base.color, gradient: base.gradient ?? null, stroke: base.stroke ?? null, finish: base.finish ?? null,
      opacity: base.opacity, rotation: 0, w: shape.w / unit, h: shape.h / unit,
      x: (shape.box.l + shape.w / 2) / side.w, y: (shape.box.t + shape.h / 2) / side.h,
    };
  } finally {
    scope.project.remove();
  }
}

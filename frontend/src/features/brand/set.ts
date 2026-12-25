import { fontOf } from "../designs/fonts";
import type { PackCode } from "./packs";
import { PACKS, SELLS } from "./packs";
import { modelOf } from "./render";
import type { Look } from "./starter";
import { packaging } from "./starter";

/** How tall each stands in a group, as a part of the stage: near life, evened out so small things still show. */
const RISE: Record<PackCode, number> = {
  box: 0.42, serum: 0.42, perfume: 0.42, jewel: 0.32, gift: 0.44, shoe: 0.3, soap: 0.36, mailer: 0.27, shipping: 0.42, pizza: 0.2, burger: 0.29, sandwich_box: 0.24, cake: 0.33, sweets: 0.23,
  sandwich: 0.18, wrap: 0.2, bag: 0.62, bag_small: 0.52, takeaway: 0.6, bakery: 0.54, pouch: 0.5, coffee_pouch: 0.52, sachet: 0.38, cup: 0.43, cup_large: 0.47, cup_small: 0.27,
};
const WIDE = new Set<PackCode>(["shoe", "mailer", "pizza", "burger", "sandwich_box", "cake", "sweets", "sandwich", "wrap"]);
/** Back left, back right, the middle, and in front: where each one's foot is. */
const SPOTS = [[0.26, 0.83, -0.42], [0.76, 0.82, -0.6], [0.52, 0.89, -0.3], [0.33, 0.97, -0.22]] as const;

export interface Place {
  code: PackCode;
  yaw: number;
  /** The canvas it is drawn on, in the stage's pixels. */
  x: number;
  y: number;
  w: number;
  h: number;
}
/** What a trade starts with. */
export const setOf = (sells: keyof typeof SELLS): PackCode[] => SELLS[sells].packs.slice(0, 4);

export function placesOf(packs: PackCode[], width: number, height: number): Place[] {
  const spread = Math.min(width, height * 1.35);
  // A narrow stage makes everything smaller, not closer.
  const size = Math.min(height, width * 1.02);
  const floor = (height - size) * 0.7;
  return [...packs].sort((a, b) => RISE[b] - RISE[a]).map((code, i) => {
    const [sx, sy, yaw] = SPOTS[i % SPOTS.length] as (typeof SPOTS)[number];
    const h = RISE[code] * size * 1.06;
    const w = h * (WIDE.has(code) ? 3.8 : 2.4);
    return { code, yaw: PACKS[code].product === "paper_cup" || PACKS[code].product === "pouch" ? 0 : yaw, w, h, x: width / 2 + (sx - 0.5) * spread - w / 2, y: floor + sy * size - h * 0.97 };
  });
}
export const SET_PITCH = 0.2;

export function drawPlace(ctx: CanvasRenderingContext2D, look: Look, { code, yaw }: Place, w: number, h: number, px = 800): void {
  const model = modelOf(packaging(look, code), code, px);
  model.draw(ctx, w, h, yaw, SET_PITCH);
  model.dispose();
}

let pen: CanvasRenderingContext2D | null | undefined;
/**
 * The name as large as a place allows, by its ink: tall scripts are not cut.
 * Two words may take two lines. `y` is each line's baseline.
 */
export function wallName({ name, face }: Pick<Look, "name" | "face">, width: number, height: number): { size: number; lines: { text: string; y: number }[] } {
  pen ??= document.createElement("canvas").getContext("2d");
  if (pen) pen.font = fontOf(face, true, 100);
  const fit = (texts: string[]) => {
    const ink = texts.map((t) => pen?.measureText(t));
    const up = (ink[0]?.actualBoundingBoxAscent ?? 75) / 100;
    const down = (ink.at(-1)?.actualBoundingBoxDescent ?? 25) / 100;
    const tall = up + down + texts.length - 1;
    const size = Math.max(1, Math.min((width * 100) / Math.max(1, ...ink.map((m) => m?.width ?? 300)), (height * (texts.length > 1 ? 0.85 : 1)) / tall));
    return { size, lines: texts.map((text, i) => ({ text, y: (height - tall * size) / 2 + (up + i) * size })) };
  };
  const words = name.split(/\s+/);
  const one = fit([name]);
  if (words.length < 2) return one;
  const half = Math.ceil(words.length / 2);
  const two = fit([words.slice(0, half).join(" "), words.slice(half).join(" ")]);
  return two.size > one.size * 1.15 ? two : one;
}

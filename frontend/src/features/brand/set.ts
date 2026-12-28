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
  cup_clear: 0.5, cup_dome: 0.5, cup_u: 0.5, cup_frost: 0.52, cup_square: 0.42, cup_paw: 0.5, cup_torch: 0.48, cup_black: 0.42, cup_cold: 0.5, cup_ripple: 0.42, cup_double: 0.38, cup_sleeve: 0.42, carrier: 0.36, can_latte: 0.46, can_matcha: 0.46, can_orange: 0.46, can_berry: 0.46,
  sos_bag: 0.54, twist_bag: 0.6, cake_bag: 0.56, v_bag: 0.52, flat_pouch: 0.44, dori_bag: 0.6, loop_bag: 0.58,
  rope_bag: 0.52, drape_bag: 0.52, trim_bag: 0.52, bow_bag: 0.6, knot_bag: 0.46, slot_bag: 0.5, slot_box: 0.44, bar_bag: 0.48,
  ice_cream: 0.3, dessert: 0.32, soup: 0.33, bowl: 0.25, bowl_lid: 0.27, bowl_square: 0.27, deli: 0.28, noodle: 0.42, takeaway_box: 0.3, meal_box: 0.25, fries: 0.4, bag_film: 0.6,
  yogurt: 0.3, gable: 0.42, dropper: 0.44, pump: 0.54, cream_jar: 0.25, tube: 0.5, perfume_bottle: 0.42, lipstick: 0.38, drawer: 0.26, magnet: 0.3, ribbon_box: 0.38, hat_box: 0.38, flower_box: 0.46,
  tin: 0.4, jar: 0.42, candle_jar: 0.36, dust_bag: 0.54, ribbon_bag: 0.58, poly: 0.54, bouquet: 0.66, hang_box: 0.44,
  diecut_bag: 0.6, wave_bag: 0.6, tshirt_bag: 0.62, frost_bag: 0.6, tote: 0.66, market_tote: 0.6, jute_bag: 0.56, felt_bag: 0.56, rope_tote: 0.6, zip_tote: 0.58, fold_tote: 0.62, boutique: 0.54, cooler_bag: 0.54, lunch_bag: 0.44, paper_mailer: 0.52, padded_mailer: 0.5, envelope: 0.38, handle_mailer: 0.56,
  carrier_two: 0.5, carrier_four: 0.5, carrier_six: 0.48, bottle_bag: 0.6, bottle_tote: 0.56, produce_bag: 0.56, produce_roll: 0.46, greens_bag: 0.46, net_sack: 0.54, net_bag: 0.54, window_bag: 0.56, wicket_bags: 0.5, zip_clear: 0.4, apparel_box: 0.26, open_box: 0.46, band_box: 0.28, garment_bag: 0.7, garment_cover: 0.7,
  egg_box: 0.36, milk_carton: 0.5, juice_box: 0.42, milk_bottle: 0.54, yogurt_drink: 0.46, water_bottle: 0.58, oil_bottle: 0.6, sauce_bottle: 0.48, cleaner_jug: 0.52, spray_bottle: 0.58, pill_bottle: 0.38, deodorant: 0.4, food_can: 0.36, honey_jar: 0.36, clip_jar: 0.42, pail: 0.52, bucket: 0.46, paper_tube: 0.48, hex_box: 0.32, pyramid_box: 0.44, pillow_box: 0.22, petal_box: 0.32, handle_box: 0.42, choco_box: 0.46, window_box: 0.46, display_box: 0.4, wood_box: 0.3, cloth_wrap: 0.44, fruit_tray: 0.28, meal_sleeve: 0.24, chips: 0.52, choco_bar: 0.2, big_sack: 0.64, spout_pouch: 0.48, drink_pouch: 0.44, stick_packs: 0.4, blister: 0.46, wax_wrap: 0.2,
};
const WIDE = new Set<PackCode>(["shoe", "mailer", "pizza", "burger", "sandwich_box", "cake", "sweets", "sandwich", "wrap", "carrier", "bowl", "bowl_lid", "bowl_square", "takeaway_box", "meal_box", "drawer", "magnet", "ribbon_box", "hat_box", "flower_box", "bouquet", "cream_jar",
  "cake_bag", "loop_bag", "rope_bag", "drape_bag", "trim_bag", "bow_bag", "knot_bag", "slot_bag", "slot_box", "bar_bag", "market_tote", "jute_bag", "felt_bag", "rope_tote", "zip_tote", "boutique", "cooler_bag", "lunch_bag", "envelope", "carrier_six", "produce_roll", "zip_clear", "apparel_box", "open_box", "band_box",
  "egg_box", "hex_box", "pillow_box", "petal_box", "handle_box", "display_box", "wood_box", "cloth_wrap", "fruit_tray", "meal_sleeve", "choco_bar", "wax_wrap"]);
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

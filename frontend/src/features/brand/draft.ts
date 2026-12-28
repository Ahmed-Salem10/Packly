import { z } from "zod";
import { PREFIX } from "../designs/recovery";

/**
 * What a visitor chose on `/start`, kept on this device only until it is saved
 * to an account. It shares the design drafts' prefix, so signing out removes
 * it too. Kept apart from the drawing code: the sign-up page reads it.
 */
const four = z.int().min(0).max(3);
const colour = z.int().min(0).max(9);
export const SELL_CODES = [
  "sandwiches", "burger", "pizza", "bakery", "cakes", "sweets", "coffee", "juice", "restaurant", "snacks", "spices", "produce", "dairy", "tea",
  "care", "perfume", "makeup", "soap", "clothes", "shoes", "bags", "jewelry",
  "candles", "gifts", "flowers", "home", "cleaning", "kids", "pets", "books", "tech", "store", "pharmacy", "optics",
] as const;
export const PACK_CODES = [
  "box", "serum", "perfume", "jewel", "gift", "shoe", "soap", "mailer", "shipping",
  "pizza", "burger", "sandwich_box", "cake", "sweets", "sandwich", "wrap",
  "bag", "bag_small", "takeaway", "bakery", "pouch", "coffee_pouch", "sachet", "cup", "cup_large", "cup_small",
  "cup_clear", "cup_dome", "cup_u", "cup_frost", "cup_square", "cup_paw", "cup_torch", "cup_black", "cup_cold", "cup_ripple", "cup_double", "cup_sleeve", "carrier", "can_latte", "can_matcha", "can_orange", "can_berry",
  "ice_cream", "dessert", "soup", "bowl", "bowl_lid", "bowl_square", "deli", "noodle", "takeaway_box", "meal_box", "fries", "bag_film", "yogurt", "gable",
  "dropper", "pump", "cream_jar", "tube", "perfume_bottle", "lipstick", "drawer", "magnet", "ribbon_box", "hat_box", "flower_box", "tin", "jar", "candle_jar",
  "dust_bag", "ribbon_bag", "poly", "bouquet", "hang_box",
  "diecut_bag", "wave_bag", "tshirt_bag", "frost_bag", "tote", "market_tote", "jute_bag", "felt_bag", "rope_tote", "zip_tote", "fold_tote", "boutique", "cooler_bag", "lunch_bag", "paper_mailer", "padded_mailer", "envelope", "handle_mailer",
  "carrier_two", "carrier_four", "carrier_six", "bottle_bag", "bottle_tote", "produce_bag", "produce_roll", "greens_bag", "net_sack", "net_bag", "window_bag", "wicket_bags", "zip_clear", "apparel_box", "open_box", "band_box", "garment_bag", "garment_cover",
  "egg_box", "milk_carton", "juice_box", "milk_bottle", "yogurt_drink", "water_bottle", "oil_bottle", "sauce_bottle", "cleaner_jug", "spray_bottle", "pill_bottle", "deodorant", "food_can", "honey_jar", "clip_jar", "pail", "bucket", "paper_tube", "hex_box",
  "pyramid_box", "pillow_box", "petal_box", "handle_box", "choco_box", "window_box", "display_box", "wood_box", "cloth_wrap", "fruit_tray", "meal_sleeve", "chips", "choco_bar", "big_sack", "spout_pouch", "drink_pouch", "stick_packs", "blister", "wax_wrap",
  "rope_bag", "drape_bag", "trim_bag", "bow_bag", "knot_bag", "slot_bag", "slot_box", "bar_bag",
  "sos_bag", "twist_bag", "cake_bag", "v_bag", "flat_pouch", "dori_bag", "loop_bag",
] as const;
export const ART_CODES = ["plain", "waves", "shapes", "leaves", "flowers", "scene", "sun", "arches", "blocks", "stars", "liquid", "toss", "checks", "stripes", "dots", "ribbon", "khayameya", "egypt", "season", "lines", "marble", "palm", "sprig", "etching", "giant", "hem", "garden", "letters"] as const;
/** Where the packaging is pictured; `studio` is a room in the brand's own colour, `wall` its colour and its name. */
export const SCENE_CODES = ["studio", "wall", "cafe", "diner", "bar", "kitchen", "bakery", "souk", "shop", "shoes", "jewel", "vanity", "home", "flowers", "kids", "desk", "stock"] as const;
/** Finished designs with a photograph of their own (`ready.ts`), the most different ones first. */
export const READY_CODES = ["cookie", "gold", "nuts", "wave", "cafe", "donut", "palm", "navy", "spice", "panettone", "red", "tiles", "burger", "earth", "choco", "deer", "ritual", "mask"] as const;
export type ReadyCode = (typeof READY_CODES)[number];
export const brandSchema = z.object({
  name: z.string().max(18),
  sells: z.enum(SELL_CODES),
  style: z.enum(["natural", "bold", "retro", "cute", "calm", "luxe"]),
  /** The colour the looks start from. */
  first: colour,
  /** Each round mixes the style's colours, letters and marks differently. */
  round: z.int().min(0),
  pick: four,
  color: colour,
  font: four,
  mark: z.enum(["word", "icon", "seal", "letter", "tag"]),
  layout: z.enum(["classic", "cropped", "label", "tonal"]),
  /** What is printed around the logo, which of its four versions, and the direction it was picked from. Brands kept before it existed are plain. */
  art: z.enum(ART_CODES).default("plain"),
  twist: four.default(0),
  way: z.enum(["mix", "shapes", "nature", "prints", "egypt", "season", "letters", "plain"]).default("mix"),
  pack: z.enum(PACK_CODES),
  /** Everything the trade starts with, or only `pack`. */
  set: z.boolean(),
  /** `null`: the one that suits the trade. Brands kept before it existed have none. */
  scene: z.enum(SCENE_CODES).nullable().default(null),
  quantity: z.int().positive().nullable(),
  /** The finished design it follows; its picture goes with the request. */
  ready: z.enum(READY_CODES).nullable().default(null),
  step: z.enum(["idea", "looks", "brand", "share"]),
});
export type Brand = z.infer<typeof brandSchema>;

/** Where a new account comes back to, to save the brand. */
export const SAVE_PATH = "/start/save";
const KEY = `${PREFIX}brand-starter`;
const KEEP_MS = 14 * 86_400_000;
const keptSchema = z.object({ at: z.number(), brand: brandSchema });

export function keepBrand(brand: Brand): void {
  try {
    localStorage.setItem(KEY, JSON.stringify({ at: Date.now(), brand }));
  } catch {
    // Full or blocked storage: the brand lasts for this visit.
  }
}
export function readBrand(): Brand | null {
  try {
    const kept = keptSchema.safeParse(JSON.parse(localStorage.getItem(KEY) ?? "null"));
    return kept.success && Date.now() - kept.data.at < KEEP_MS ? kept.data.brand : null;
  } catch {
    return null;
  }
}
export function dropBrand(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Nothing was kept.
  }
}

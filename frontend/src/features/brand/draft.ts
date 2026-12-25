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
  "sandwiches", "burger", "pizza", "bakery", "cakes", "sweets", "coffee", "juice", "restaurant", "snacks", "spices", "tea",
  "care", "perfume", "makeup", "soap", "clothes", "shoes", "bags", "jewelry",
  "candles", "gifts", "flowers", "home", "kids", "pets", "books", "tech", "store",
] as const;
export const PACK_CODES = [
  "box", "serum", "perfume", "jewel", "gift", "shoe", "soap", "mailer", "shipping",
  "pizza", "burger", "sandwich_box", "cake", "sweets", "sandwich", "wrap",
  "bag", "bag_small", "takeaway", "bakery", "pouch", "coffee_pouch", "sachet", "cup", "cup_large", "cup_small",
] as const;
export const brandSchema = z.object({
  name: z.string().max(18),
  sells: z.enum(SELL_CODES),
  style: z.enum(["bold", "retro", "cute", "calm", "luxe"]),
  /** The colour the looks start from. */
  first: colour,
  /** Each round mixes the style's colours, letters and marks differently. */
  round: z.int().min(0),
  pick: four,
  color: colour,
  font: four,
  mark: z.enum(["word", "icon", "seal", "letter", "tag"]),
  layout: z.enum(["classic", "cropped", "label", "tonal"]),
  pack: z.enum(PACK_CODES),
  /** Everything the trade starts with, or only `pack`. */
  set: z.boolean(),
  quantity: z.int().positive().nullable(),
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

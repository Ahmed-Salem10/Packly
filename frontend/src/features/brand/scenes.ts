import type { Brand } from "./draft";
import { fontOf, loadFonts } from "../designs/fonts";
import type { PackCode } from "./packs";
import { PACKS, SELLS } from "./packs";
import type { PlaceCode } from "./photo";
import { photograph } from "./photo";
import { drawGround, modelOf } from "./render";
import { SET_PITCH, drawPlace, placesOf, wallName } from "./set";
import type { Look } from "./starter";
import { isArabic, packaging, png, sheet } from "./starter";
import { worldOf } from "./world";

/**
 * The packaging where it is used: a photograph of the place with an empty
 * table, and the packaging standing on it in the same light.
 */
export type SceneCode = Exclude<Brand["scene"], null>;
export type { PlaceCode };
export const SCENES: Record<SceneCode, string> = {
  studio: "استوديو", cafe: "كافيه", diner: "مطعم", bar: "بار عصاير", kitchen: "مطبخ", bakery: "مخبز", souk: "عطارة", shop: "محل لبس", shoes: "محل جزم", jewel: "فاترينة", vanity: "تسريحة", home: "بيت", flowers: "محل ورد", kids: "أوضة أطفال", desk: "مكتب", stock: "مخزن شحن", wall: "لون براندك",
};
/** Where each trade is at home, the best place first. */
const HOMES: Record<Brand["sells"], PlaceCode[]> = {
  sandwiches: ["diner", "kitchen", "cafe"], burger: ["diner", "kitchen", "cafe"], pizza: ["diner", "kitchen", "bakery"], restaurant: ["kitchen", "diner", "home"], bakery: ["bakery", "cafe", "kitchen"], cakes: ["bakery", "cafe", "home"],
  sweets: ["bakery", "bar", "home"], coffee: ["cafe", "bakery", "desk"], juice: ["bar", "kitchen", "diner"], tea: ["home", "souk", "cafe"], snacks: ["souk", "kitchen", "home"], dairy: ["kitchen", "bakery", "home"], cleaning: ["kitchen", "home", "stock"], pharmacy: ["vanity", "desk", "home"], optics: ["jewel", "shop", "desk"], produce: ["kitchen", "souk", "bar"], spices: ["souk", "kitchen", "home"],
  care: ["vanity", "home", "flowers"], perfume: ["vanity", "jewel", "home"], makeup: ["vanity", "jewel", "shop"], soap: ["vanity", "home", "flowers"],
  clothes: ["shop", "stock", "home"], shoes: ["shoes", "shop", "stock"], bags: ["shop", "jewel", "shoes"], jewelry: ["jewel", "vanity", "shop"],
  candles: ["home", "vanity", "flowers"], gifts: ["home", "flowers", "kids"], flowers: ["flowers", "home", "cafe"], home: ["home", "stock", "desk"], kids: ["kids", "home", "shop"], pets: ["home", "stock", "kids"],
  books: ["desk", "home", "cafe"], tech: ["desk", "stock", "shop"], store: ["stock", "desk", "shop"],
};
/** The trade's own three places, and then everywhere else. */
export function placesFor(sells: Brand["sells"]): PlaceCode[] {
  const first = HOMES[sells];
  return [...first, ...(Object.keys(SCENES) as SceneCode[]).filter((s): s is PlaceCode => s !== "wall" && s !== "studio" && !first.includes(s))];
}
/** A studio in the brand's own colour, until another place is picked. */
export const sceneOf = ({ scene }: Pick<Brand, "scene">): SceneCode => scene ?? "studio";
/** Who stands on the table: what the trade uses most, as many as fit in one picture. */
export const castOf = (sells: Brand["sells"], scene?: SceneCode): PackCode[] => SELLS[sells].packs.slice(0, scene === "studio" ? 3 : 5);

/** The brand's own wall: its name, with the packaging in front. */
function drawWall(ctx: CanvasRenderingContext2D, W: number, H: number, look: Look, packs: PackCode[]): void {
  drawGround(ctx, W, H, look.stage);
  const { lines, size } = wallName(look, W * 0.9, H * 0.36);
  ctx.fillStyle = worldOf(look).name;
  ctx.textAlign = "center";
  ctx.direction = isArabic(look.name) ? "rtl" : "ltr";
  ctx.font = fontOf(look.face, true, size);
  for (const { text, y } of lines) ctx.fillText(text, W / 2, H * 0.06 + y);
  const [only] = packs;
  if (packs.length === 1 && only) {
    const model = modelOf(packaging(look, only), only, 1600);
    ctx.save();
    ctx.translate(0, H * 0.3);
    model.draw(ctx, W, H * 0.62, PACKS[only].angle[0], Math.max(SET_PITCH, PACKS[only].angle[1] - 0.2));
    ctx.restore();
    model.dispose();
    return;
  }
  for (const place of placesOf(packs.slice(0, 4), W, H * 0.92)) {
    ctx.save();
    ctx.translate(place.x, place.y);
    drawPlace(ctx, look, place, place.w, place.h);
    ctx.restore();
  }
}

/** The picture people post: the packaging in its place, or in front of its name, and a small signature. */
export async function shareFile(look: Look, packs: PackCode[], scene: SceneCode, signal: AbortSignal): Promise<File> {
  await Promise.all([loadFonts(packs.map((p) => packaging(look, p))), document.fonts.load(fontOf("cairo", true, 30), "اتعمل Packly")]);
  const [W, H] = [1080, 1350];
  const [canvas, ctx] = sheet(W, H);
  if (scene === "wall" || !(await photograph(ctx, W, H, look, packs, scene, { px: 1200, signal }))) drawWall(ctx, W, H, look, packs);
  // The choice has changed: nobody waits for this one.
  signal.throwIfAborted();
  // On a photograph the signature needs its own shade.
  const dark = ctx.createLinearGradient(0, H - 150, 0, H);
  dark.addColorStop(0, "rgba(0,0,0,0)");
  dark.addColorStop(1, "rgba(0,0,0,.6)");
  const own = scene === "wall" || scene === "studio";
  if (!own) {
    ctx.fillStyle = dark;
    ctx.fillRect(0, H - 150, W, 150);
  }
  ctx.textAlign = "center";
  ctx.fillStyle = own ? worldOf(look).onWall : "#ffffff";
  ctx.direction = "rtl";
  ctx.font = fontOf("cairo", true, 28);
  ctx.fillText("اتعمل على Packly", W / 2, H - 42);
  return png(canvas, "packly-brand.png");
}

import { fontOf } from "../designs/fonts";
import type { ReadyCode, Brand } from "./draft";
import type { PackCode } from "./packs";
import type { Look } from "./starter";
import { isArabic, png, sheet } from "./starter";

type Point = [number, number];
/** Where a name was printed, as parts of the picture: its start, its end and the line under it. */
interface Mark { ink: string; at: [Point, Point, Point] }
interface Ready { name: string; pack: PackCode; sells: Brand["sells"]; style: Brand["style"]; marks: Mark[] }

/**
 * Finished packaging, photographed: the prints, the place and the shadows stay
 * as they are, and the visitor's own name is printed where a name goes. The
 * pictures were given to Packly by their designer.
 */
export const READY: Record<ReadyCode, Ready> = {
  cookie: {
    name: "علبة كوكيز بغطا", pack: "bakery", sells: "sweets", style: "cute",
    marks: [
      { ink: "#e8cf9c", at: [[0.354, 0.396], [0.580, 0.261], [0.354, 0.492]] },
      { ink: "#4b342e", at: [[0.098, 0.396], [0.298, 0.277], [0.117, 0.482]] },
      { ink: "#4b342e", at: [[0.702, 0.314], [0.917, 0.380], [0.702, 0.383]] },
    ],
  },
  donut: {
    name: "طقم دوناتس", pack: "cake", sells: "bakery", style: "cute",
    marks: [
      { ink: "#5a4040", at: [[0.463, 0.423], [0.610, 0.489], [0.463, 0.472]] },
      { ink: "#e9dcd6", at: [[0.566, 0.567], [0.666, 0.603], [0.566, 0.629]] },
      { ink: "#5a4a40", at: [[0.317, 0.775], [0.410, 0.775], [0.317, 0.827]] },
    ],
  },
  gold: {
    name: "هوية مطعم فخم", pack: "boutique", sells: "restaurant", style: "luxe",
    marks: [
      { ink: "#e9b23a", at: [[0.088, 0.582], [0.384, 0.582], [0.088, 0.739]] },
      { ink: "#3c2a10", at: [[0.453, 0.141], [0.513, 0.141], [0.453, 0.199]] },
      { ink: "#c9a24a", at: [[0.092, 0.918], [0.156, 0.918], [0.092, 0.977]] },
    ],
  },
  nuts: {
    name: "أكياس مكسرات", pack: "pouch", sells: "snacks", style: "retro",
    marks: [
      { ink: "#8a2244", at: [[0.513, 0.043], [0.660, -0.003], [0.521, 0.089]] },
      { ink: "#1f4a3e", at: [[0.284, 0.502], [0.433, 0.452], [0.291, 0.548]] },
      { ink: "#233a5e", at: [[0.623, 0.624], [0.775, 0.571], [0.631, 0.670]] },
      { ink: "#5a2a5e", at: [[0.056, 0.964], [0.205, 0.914], [0.064, 1.010]] },
      { ink: "#4d5a1c", at: [[0.863, 0.221], [1.010, 0.172], [0.870, 0.267]] },
    ],
  },
  spice: {
    name: "علب توابل", pack: "box", sells: "spices", style: "bold",
    marks: [
      { ink: "#f4f1e6", at: [[0.059, 0.248], [0.120, 0.248], [0.059, 0.291]] },
      { ink: "#f4f1e6", at: [[0.413, 0.219], [0.472, 0.219], [0.413, 0.258]] },
      { ink: "#f4f1e6", at: [[0.616, 0.225], [0.677, 0.225], [0.616, 0.268]] },
      { ink: "#f4f1e6", at: [[0.880, 0.239], [0.939, 0.239], [0.880, 0.278]] },
      { ink: "#f4f1e6", at: [[0.240, 0.546], [0.306, 0.546], [0.240, 0.585]] },
      { ink: "#f4f1e6", at: [[0.746, 0.549], [0.809, 0.549], [0.746, 0.588]] },
    ],
  },
  cafe: {
    name: "طقم كافيه", pack: "cup", sells: "coffee", style: "calm",
    marks: [
      { ink: "#5a1f2e", at: [[0.181, 0.467], [0.426, 0.451], [0.181, 0.549]] },
      { ink: "#5a1f2e", at: [[0.554, 0.395], [0.882, 0.421], [0.554, 0.497]] },
      { ink: "#5a1f2e", at: [[0.181, 0.780], [0.262, 0.780], [0.181, 0.829]] },
      { ink: "#f3e9df", at: [[0.353, 0.743], [0.441, 0.743], [0.353, 0.793]] },
      { ink: "#f3e9df", at: [[0.534, 0.740], [0.623, 0.740], [0.534, 0.789]] },
      { ink: "#5a1f2e", at: [[0.738, 0.855], [0.804, 0.855], [0.738, 0.895]] },
    ],
  },
  earth: {
    name: "كرتون بنقشة مرسومة", pack: "shipping", sells: "home", style: "natural",
    marks: [
      { ink: "#b0563f", at: [[0.367, 0.752], [0.640, 0.680], [0.367, 0.858]] },
      { ink: "#7a3a2d", at: [[0.713, 0.660], [0.956, 0.584], [0.713, 0.746]] },
    ],
  },
  palm: {
    name: "علبة بنقشة نخل", pack: "magnet", sells: "sweets", style: "retro",
    marks: [
      { ink: "#a1474a", at: [[0.450, 0.294], [0.601, 0.311], [0.450, 0.415]] },
    ],
  },
  ritual: {
    name: "علبة عناية بيضا", pack: "serum", sells: "care", style: "calm",
    marks: [
      { ink: "#1c1c1e", at: [[0.313, 0.288], [0.441, 0.271], [0.315, 0.359]] },
    ],
  },
  panettone: {
    name: "علبة هدايا بحبل", pack: "handle_box", sells: "gifts", style: "luxe",
    marks: [
      { ink: "#f0b65c", at: [[0.626, 0.743], [0.880, 0.730], [0.626, 0.866]] },
      { ink: "#7a5320", at: [[0.399, 0.603], [0.577, 0.625], [0.399, 0.720]] },
    ],
  },
  wave: {
    name: "علبة أحذية بموجة", pack: "shoe", sells: "shoes", style: "bold",
    marks: [
      { ink: "#2a3fae", at: [[0.510, 0.152], [0.617, 0.218], [0.495, 0.168]] },
      { ink: "#2a3fae", at: [[0.678, 0.521], [0.763, 0.505], [0.678, 0.564]] },
      { ink: "#efe6d8", at: [[0.178, 0.264], [0.254, 0.350], [0.178, 0.320]] },
    ],
  },
  deer: {
    name: "شنط وعلب هدايا", pack: "ribbon_bag", sells: "perfume", style: "luxe",
    marks: [
      { ink: "#8fb0d8", at: [[0.152, 0.564], [0.362, 0.564], [0.152, 0.648]] },
      { ink: "#8fb0d8", at: [[0.641, 0.694], [0.831, 0.707], [0.641, 0.765]] },
    ],
  },
  red: {
    name: "علب حمرا جريئة", pack: "box", sells: "optics", style: "bold",
    marks: [
      { ink: "#0d0a0a", at: [[0.220, 0.370], [0.220, 0.904], [0.173, 0.370]] },
      { ink: "#0d0a0a", at: [[0.485, 0.165], [0.610, 0.627], [0.415, 0.205]] },
      { ink: "#d92017", at: [[0.607, 0.815], [0.683, 0.792], [0.607, 0.851]] },
    ],
  },
  tiles: {
    name: "علب شحن بمربعات", pack: "mailer", sells: "store", style: "natural",
    marks: [
      { ink: "#3a3338", at: [[0.637, 0.749], [0.732, 0.749], [0.637, 0.835]] },
      { ink: "#f5efe8", at: [[0.317, 0.518], [0.349, 0.531], [0.317, 0.561]] },
    ],
  },
  navy: {
    name: "شنطة كحلي بحبل", pack: "bag", sells: "clothes", style: "luxe",
    marks: [
      { ink: "#d6e4f2", at: [[0.364, 0.759], [0.612, 0.743], [0.364, 0.838]] },
    ],
  },
  mask: {
    name: "علبة ماسكات", pack: "box", sells: "care", style: "natural",
    marks: [
      { ink: "#ece9df", at: [[0.363, 0.270], [0.539, 0.332], [0.363, 0.316]] },
    ],
  },
  choco: {
    name: "علبة شوكولاتة", pack: "choco_box", sells: "sweets", style: "cute",
    marks: [
      { ink: "#4a3350", at: [[0.357, 0.357], [0.645, 0.357], [0.357, 0.505]] },
    ],
  },
  burger: {
    name: "علب برجر بشخصيات", pack: "burger", sells: "burger", style: "bold",
    marks: [
      { ink: "#ffffff", at: [[0.374, 0.310], [0.594, 0.195], [0.389, 0.353]] },
    ],
  },};

/** Of every picture, in its pixels, close enough: they differ by a few. */
export const READY_RATIO = 818 / 608;

const pictures = new Map<ReadyCode, Promise<HTMLImageElement>>();
function pictureOf(code: ReadyCode): Promise<HTMLImageElement> {
  const known = pictures.get(code);
  if (known) return known;
  const image = new Image();
  image.src = `/images/ready/${code}.webp`;
  const loaded = image.decode().then(() => image);
  pictures.set(code, loaded);
  // Asked for again the next time.
  loaded.catch(() => pictures.delete(code));
  return loaded;
}

const TALL = 200;
/** The name in one colour, as large as its place allows. */
function nameSheet(look: Look, ink: string, ratio: number): HTMLCanvasElement {
  const [canvas, ctx] = sheet(Math.round(TALL * ratio), TALL);
  ctx.direction = isArabic(look.name) ? "rtl" : "ltr";
  ctx.textAlign = "center";
  ctx.fillStyle = ink;
  ctx.font = fontOf(look.face, true, 100);
  const { width, actualBoundingBoxAscent: up, actualBoundingBoxDescent: down } = ctx.measureText(look.name);
  const k = Math.min(canvas.width / Math.max(1, width), TALL / Math.max(1, up + down)) * 0.94;
  ctx.font = fontOf(look.face, true, 100 * k);
  ctx.fillText(look.name, canvas.width / 2, TALL / 2 + ((up - down) * k) / 2);
  return canvas;
}

/** The picture over the whole canvas, with the look's name on the packaging in it. */
export async function drawReady(ctx: CanvasRenderingContext2D, w: number, h: number, code: ReadyCode, look: Look, stale: () => boolean = () => false): Promise<void> {
  const image = await pictureOf(code);
  if (stale()) return;
  const k = Math.max(w / image.naturalWidth, h / image.naturalHeight);
  const [iw, ih] = [image.naturalWidth * k, image.naturalHeight * k];
  ctx.save();
  ctx.translate((w - iw) / 2, (h - ih) / 2);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(image, 0, 0, iw, ih);
  if (look.name)
    for (const { ink, at } of READY[code].marks) {
      const [[ax, ay], [bx, by], [cx, cy]] = at.map(([x, y]) => [x * iw, y * ih]) as [Point, Point, Point];
      const name = nameSheet(look, ink, Math.hypot(bx - ax, by - ay) / Math.max(1, Math.hypot(cx - ax, cy - ay)));
      ctx.save();
      // Ink lets a little of the paper through.
      ctx.globalAlpha = 0.93;
      ctx.transform((bx - ax) / name.width, (by - ay) / name.width, (cx - ax) / name.height, (cy - ay) / name.height, ax, ay);
      ctx.drawImage(name, 0, 0);
      ctx.restore();
    }
  ctx.restore();
}

/** The same as a file, to keep or to send with a request. */
export async function readyFile(code: ReadyCode, look: Look): Promise<File> {
  const image = await pictureOf(code);
  const [canvas, ctx] = sheet(image.naturalWidth, image.naturalHeight);
  await drawReady(ctx, canvas.width, canvas.height, code, look);
  return png(canvas, "packly-design.png");
}

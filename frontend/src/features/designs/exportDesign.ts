import { track } from "../../lib/analytics";
import type { Images } from "./draw";
import { canvasOf, drawDieline, drawFinish, drawFlat, drawLayer, drawModel, drawSide, drawGround, layerBox, outlineText, renderFaces } from "./draw";
import { loadFonts } from "./fonts";
import type { Doc, Gradient, Layer, Side } from "./model";
import { COATINGS, FINISHES, MATERIALS, PRODUCTS, artOf, colorsOf, finishesOf, isPlain, sideName, sideSize, sidesOf, structureOf } from "./model";
import type { PdfPage } from "./pdf";
import { buildPdf, namesScript } from "./pdf";

const [W, H] = [1754, 1240]; // A4 landscape at 150 dots per inch
const INK = "#10253f";
const GREY = "#8a99ad"; // shows on dark and light packaging alike
const NOTE = "مرجع للتصميم وليس ملف طباعة نهائياً. يراجع المصنع مقاسات القص والطي والألوان قبل الإنتاج.";

async function blobOf(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((b) => { if (b) resolve(b); else reject(new Error("canvas export failed")); }, type, quality);
  });
}

async function jpegOf(canvas: HTMLCanvasElement, mm?: { w: number; h: number }): Promise<PdfPage> {
  for (let quality = 0.92; ; quality -= 0.01) {
    const jpeg = new Uint8Array(await (await blobOf(canvas, "image/jpeg", quality)).arrayBuffer());
    if (!namesScript(jpeg) || quality < 0.8) return { jpeg, width: canvas.width, height: canvas.height, ...(mm ? { mm } : {}) };
  }
}

export function sizeText(doc: Doc): string {
  if (doc.product === "custom_dieline") return `القالب ${String(doc.size.length_mm)} × ${String(doc.size.width_mm)} مم`;
  return PRODUCTS[doc.product].fields.map(([key, label]) => `${label} ${String(doc.size[key])} مم`).join(" · ");
}
/** Coating, finishes and the buyer's notes, in one line; empty when there are none. */
export function finishText(doc: Doc): string {
  return [
    ...(doc.coating ? [`طلاء ${COATINGS[doc.coating]}`] : []),
    ...finishesOf(doc).map((f) => FINISHES[f]),
    ...(doc.finish_notes?.trim() ? [doc.finish_notes.trim()] : []),
  ].join(" · ");
}

const safeName = (name: string) => name.replace(/[\\/:*?"<>|\p{Cc}]+/gu, " ").trim().slice(0, 80) || "design";
const ready = (doc: Doc) => Promise.all([loadFonts([doc]), "fonts" in document ? document.fonts.load('700 40px "Cairo"', "أa") : null]);

/**
 * The file factories receive: a cover, the flat view, each designed side and
 * where each finish goes. `version` names the frozen copy it was made from.
 */
export async function designPdf(name: string, doc: Doc, images: Images, version?: { number: number; sha256: string }): Promise<File> {
  await ready(doc);
  const faces = renderFaces(doc, images, 1400);
  const pages: PdfPage[] = [];
  const foot = version ? `النسخة ${String(version.number)} · ${version.sha256.slice(0, 12)}` : "";
  const page = async (title: string, detail: string, draw: (ctx: CanvasRenderingContext2D) => void) => {
    const [canvas, ctx] = canvasOf(W, H);
    if (!ctx) throw new Error("no canvas");
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, W, H);
    const text = (value: string, y: number, px: number, weight: string, color = INK) => {
      ctx.font = `${weight} ${String(px)}px "Cairo", sans-serif`;
      ctx.fillStyle = color;
      ctx.direction = "rtl";
      ctx.textAlign = "right";
      ctx.textBaseline = "middle";
      ctx.fillText(value, W - 80, y, W - 160);
    };
    text(title, 90, 46, "700");
    text(detail, 150, 27, "400", "#4b5e78");
    ctx.save();
    draw(ctx);
    ctx.restore();
    text(NOTE, H - 50, 22, "400", "#4b5e78");
    ctx.textAlign = "left";
    ctx.fillText(foot, 80, H - 50);
    pages.push(await jpegOf(canvas));
  };
  const info = PRODUCTS[doc.product];
  const colors = colorsOf(doc);
  const finishing = finishText(doc);
  await page(name, `${info.name} · ${structureOf(doc).name} · ${sizeText(doc)} · الخامة: ${MATERIALS[doc.material].name}`, (ctx) => {
    ctx.font = '400 24px "Cairo", sans-serif';
    ctx.direction = "rtl";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillStyle = INK;
    if (finishing) ctx.fillText(`التشطيب: ${finishing}`, W - 80, 196, W - 160);
    ctx.translate(60, 220);
    drawModel(ctx, 800, 770, doc, faces, -0.6, 0.42);
    ctx.translate(834, 0);
    drawModel(ctx, 800, 770, doc, faces, Math.PI - 0.6, 0.42);
    ctx.translate(-834, 810);
    ctx.font = '400 22px "Cairo", sans-serif';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.direction = "ltr";
    colors.slice(0, 9).forEach((color, i) => {
      ctx.fillStyle = color;
      ctx.fillRect(20 + i * 180, 0, 44, 44);
      ctx.strokeStyle = GREY;
      ctx.strokeRect(20 + i * 180, 0, 44, 44);
      ctx.fillStyle = INK;
      ctx.fillText(color.toUpperCase(), 74 + i * 180, 22);
    });
  });
  if (sidesOf(doc).length > 1 || doc.dieline)
    await page(doc.dieline ? `قالب القص: ${doc.dieline.name}` : "الشكل المفرود (توضيحي)", doc.dieline ? `${sizeText(doc)} · الخط المتصل قص، والمتقطع ثني` : sizeText(doc), (ctx) => {
      ctx.translate(60, 190);
      drawFlat(ctx, W - 120, H - 290, doc, faces, GREY);
    });
  const margins = doc.print ? ` · زيادة القص ${String(doc.print.bleed_mm)} مم · مسافة الأمان ${String(doc.print.safe_mm)} مم${doc.print.from_factory ? "" : " (من المشتري، تُراجع)"}` : "";
  for (const side of sidesOf(doc)) {
    if (isPlain(artOf(doc, side))) continue;
    const { w, h } = sideSize(doc, side);
    const k = Math.min((W - 160) / w, (H - 300) / h);
    const place = (ctx: CanvasRenderingContext2D) => { ctx.translate((W - w * k) / 2, 200); };
    const border = (ctx: CanvasRenderingContext2D) => {
      ctx.strokeStyle = GREY;
      ctx.strokeRect(0, 0, w * k, h * k);
    };
    await page(sideName(doc, side), `${String(w)} × ${String(h)} مم${margins}`, (ctx) => {
      place(ctx);
      drawSide(ctx, doc, side, w * k, h * k, images);
      border(ctx);
    });
    for (const finish of new Set(artOf(doc, side).layers.flatMap((l) => (l.finish && !l.hidden ? [l.finish] : []))))
      await page(`${sideName(doc, side)}: ${FINISHES[finish]}`, "المساحة السوداء هي مكان التشطيب فقط.", (ctx) => {
        place(ctx);
        drawFinish(ctx, doc, side, w * k, h * k, { finish, color: "#000000" });
        border(ctx);
      });
  }
  return new File([buildPdf(pages)], `${safeName(name)}.pdf`, { type: "application/pdf" });
}

/** A picture of the finished packaging, to share. */
export async function designPng(name: string, doc: Doc, images: Images, yaw: number, pitch: number, background: string | null = "#eef3fa"): Promise<File> {
  await loadFonts([doc]);
  const [canvas, ctx] = canvasOf(1600, 1600);
  if (!ctx) throw new Error("no canvas");
  if (background) {
    ctx.fillStyle = background;
    ctx.fillRect(0, 0, 1600, 1600);
  }
  drawModel(ctx, 1600, 1600, doc, renderFaces(doc, images, 1600), yaw, pitch);
  return new File([await blobOf(canvas, "image/png")], `${safeName(name)}.png`, { type: "image/png" });
}

/** The artwork of one side, flat. */
export async function sidePng(name: string, doc: Doc, side: Side, images: Images, longest: number, bare: boolean): Promise<File> {
  await loadFonts([doc]);
  const { w, h } = sideSize(doc, side);
  const k = longest / Math.max(w, h);
  const [canvas, ctx] = canvasOf(w * k, h * k);
  if (!ctx) throw new Error("no canvas");
  drawSide(ctx, doc, side, canvas.width, canvas.height, images, { bare });
  return new File([await blobOf(canvas, "image/png")], `${safeName(`${name} ${sideName(doc, side)}`)}.png`, { type: "image/png" });
}

// ───────────── real size ─────────────

const MARKS = 8; // millimetres of paper around the artwork for the marks
// About what a phone can hold; larger sides get fewer dots per inch.
const MOST_PIXELS = 36_000_000;
const LONGEST = 11_000;

/** Dots per inch each printed side of the real-size file will have. */
export function realSizeDpi(doc: Doc, side: Side): number {
  const { w, h } = sideSize(doc, side);
  const out = 2 * ((doc.print?.bleed_mm ?? 0) + MARKS);
  const [pw, ph] = [(w + out) / 25.4, (h + out) / 25.4];
  return Math.floor(Math.min(300, Math.sqrt(MOST_PIXELS / (pw * ph)), LONGEST / Math.max(pw, ph)));
}

/**
 * Each printed side at its real size, with the bleed and crop marks when the
 * buyer entered them, then one page for each finish and the factory's lines.
 * RGB pictures, not separated inks: the factory still prepares the plates.
 */
export async function realSizePdf(name: string, doc: Doc, images: Images): Promise<File> {
  await ready(doc);
  const pages: PdfPage[] = [];
  const bleed = doc.print?.bleed_mm ?? 0;
  for (const side of sidesOf(doc)) {
    const art = artOf(doc, side);
    if (isPlain(art) && !doc.dieline) continue;
    const mm = sideSize(doc, side);
    const out = bleed + MARKS;
    const sheet = { w: mm.w + 2 * out, h: mm.h + 2 * out };
    const k = realSizeDpi(doc, side) / 25.4;
    const page = async (title: string, draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void) => {
      const [canvas, ctx] = canvasOf(sheet.w * k, sheet.h * k);
      if (!ctx) throw new Error("no canvas");
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.translate(out * k, out * k);
      const [w, h] = [mm.w * k, mm.h * k];
      ctx.save();
      draw(ctx, w, h);
      ctx.restore();
      ctx.strokeStyle = "#000000";
      ctx.lineWidth = Math.max(1, 0.1 * k);
      ctx.beginPath();
      const [near, far] = [(bleed + 1) * k, (bleed + MARKS - 2) * k];
      for (const x of [0, w]) for (const [a, b] of [[-near, -far], [h + near, h + far]] as const) { ctx.moveTo(x, a); ctx.lineTo(x, b); }
      for (const y of [0, h]) for (const [a, b] of [[-near, -far], [w + near, w + far]] as const) { ctx.moveTo(a, y); ctx.lineTo(b, y); }
      ctx.stroke();
      ctx.font = `600 ${(2.6 * k).toFixed(1)}px "Cairo", sans-serif`;
      ctx.fillStyle = "#000000";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.direction = "rtl";
      ctx.fillText(title, w / 2, h + (bleed + MARKS / 2) * k, w * 0.8);
      pages.push(await jpegOf(canvas, sheet));
      // Give the memory back before the next large page.
      canvas.width = canvas.height = 1;
    };
    const label = sideName(doc, side);
    await page(`${label} · ${String(mm.w)} × ${String(mm.h)} مم`, (ctx, w, h) => { drawSide(ctx, doc, side, w, h, images, { bleed: bleed * k }); });
    for (const finish of new Set(art.layers.flatMap((l) => (l.finish && !l.hidden ? [l.finish] : []))))
      await page(`${label} · ${FINISHES[finish]}`, (ctx, w, h) => { drawFinish(ctx, doc, side, w, h, { finish, color: "#000000" }, bleed * k); });
    const { dieline } = doc;
    if (dieline) await page(`${label} · خطوط القص والثني`, (ctx) => { drawDieline(ctx, dieline, k); });
  }
  return new File([buildPdf(pages)], `${safeName(`${name} مقاس حقيقي`)}.pdf`, { type: "application/pdf" });
}

// ───────────── SVG ─────────────

const xml = (s: string) => s.replace(/[<>&"]/g, (c) => `&#${String(c.charCodeAt(0))};`);
const n = (v: number) => String(Number(v.toFixed(4)));

/**
 * One side as SVG in millimetres. Shapes stay outlines; text, photos and
 * patterns are sharp pictures inside it, so Arabic letters look exactly as in
 * the editor on every machine.
 */
export async function sideSvg(name: string, doc: Doc, side: Side, images: Images): Promise<File> {
  await loadFonts([doc]);
  const { w, h } = sideSize(doc, side);
  const unit = Math.min(w, h);
  const art = artOf(doc, side);
  const defs: string[] = [];
  const picture = (bw: number, bh: number, draw: (ctx: CanvasRenderingContext2D, k: number) => void) => {
    const k = Math.min(600 / 25.4, 6000 / Math.max(bw, bh));
    const [canvas, ctx] = canvasOf(bw * k, bh * k);
    if (!ctx) throw new Error("no canvas");
    draw(ctx, k);
    return `<image x="0" y="0" width="${n(bw)}" height="${n(bh)}" preserveAspectRatio="none" href="${canvas.toDataURL("image/png")}"/>`;
  };
  const gradient = (g: Gradient, bw: number, bh: number, fit = "") => {
    const id = `g${String(defs.length)}`;
    const a = (g.angle * Math.PI) / 180;
    const half = (Math.abs(bw * Math.cos(a)) + Math.abs(bh * Math.sin(a))) / 2;
    const [cx, cy, dx, dy] = [bw / 2, bh / 2, Math.cos(a) * half, Math.sin(a) * half];
    const stops = g.stops.map((s) => `<stop offset="${n(s.at)}" stop-color="${s.color}"/>`).join("");
    defs.push(g.kind === "radial"
      ? `<radialGradient id="${id}"${fit} gradientUnits="userSpaceOnUse" cx="${n(cx)}" cy="${n(cy)}" r="${n(Math.max(bw, bh) / 2)}">${stops}</radialGradient>`
      : `<linearGradient id="${id}"${fit} gradientUnits="userSpaceOnUse" x1="${n(cx - dx)}" y1="${n(cy - dy)}" x2="${n(cx + dx)}" y2="${n(cy + dy)}">${stops}</linearGradient>`);
    return `url(#${id})`;
  };
  const [, measure] = canvasOf(1, 1);
  const layerSvg = (layer: Layer): string => {
    if (layer.hidden) return "";
    const box = layerBox(measure, layer, unit);
    const flip = layer.flip_x || layer.flip_y ? ` scale(${layer.flip_x ? "-1" : "1"} ${layer.flip_y ? "-1" : "1"})` : "";
    const open = `<g id="${xml(layer.id)}" opacity="${n(layer.opacity)}"${layer.finish ? ` data-finish="${layer.finish}"` : ""} transform="translate(${n(layer.x * w)} ${n(layer.y * h)}) rotate(${n(layer.rotation)})${flip} translate(${n(-box.w / 2)} ${n(-box.h / 2)})">`;
    if (layer.type === "shape" || layer.type === "path") {
      // The outline is stretched, and the pen is not.
      const fill = layer.gradient ? gradient(layer.gradient, box.w, box.h, ` gradientTransform="scale(${n(100 / box.w)} ${n(100 / box.h)})"`) : (layer.color ?? "none");
      const pen = layer.stroke ? ` stroke="${layer.stroke.color}" stroke-width="${n(layer.stroke.width * unit)}" stroke-linejoin="round" vector-effect="non-scaling-stroke"${layer.stroke.dashed ? ` stroke-dasharray="${n(layer.stroke.width * unit * 3)} ${n(layer.stroke.width * unit * 2)}"` : ""}` : "";
      return `${open}<path transform="scale(${n(box.w / 100)} ${n(box.h / 100)})" d="${outlineText(layer)}" fill="${fill}" fill-rule="${layer.type === "path" ? layer.rule : "evenodd"}"${pen}/></g>`;
    }
    // Room around the letters for tall marks and outlines.
    const room = layer.type === "text" ? layer.size * unit * 0.6 : 0;
    const flat = { ...layer, x: 0.5, y: 0.5, rotation: 0, opacity: 1, flip_x: null, flip_y: null, finish: null } as Layer;
    const [bw, bh] = [box.w + 2 * room, box.h + 2 * room];
    const image = picture(bw, bh, (ctx, k) => {
      // The layer's sizes are parts of the side's shorter edge: keep that edge.
      ctx.translate((bw * k) / 2 - (unit * k) / 2, (bh * k) / 2 - (unit * k) / 2);
      drawLayer(ctx, flat, unit * k, unit * k, images);
    });
    return `${open}<g transform="translate(${n(-room)} ${n(-room)})">${image}</g></g>`;
  };
  const ground = art.pattern
    ? picture(w, h, (ctx, k) => { drawGround(ctx, doc, art, w * k, h * k); })
    : `<rect width="${n(w)}" height="${n(h)}" fill="${art.gradient ? gradient(art.gradient, w, h) : (art.background ?? MATERIALS[doc.material].color)}"/>`;
  const body = art.layers.map(layerSvg).join("");
  const lines = doc.dieline
    ? `<g id="dieline" fill="none" stroke-width="0.35">${doc.dieline.cut ? `<path id="cut" stroke="#e0247a" d="${doc.dieline.cut}"/>` : ""}${doc.dieline.crease ? `<path id="crease" stroke="#0a8fd6" stroke-dasharray="2 1.2" d="${doc.dieline.crease}"/>` : ""}</g>`
    : "";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${n(w)}mm" height="${n(h)}mm" viewBox="0 0 ${n(w)} ${n(h)}"><title>${xml(`${name} · ${sideName(doc, side)}`)}</title><defs>${defs.join("")}</defs>${ground}${body}${lines}</svg>`;
  return new File([svg], `${safeName(`${name} ${sideName(doc, side)}`)}.svg`, { type: "image/svg+xml" });
}

export function saveFile(file: File): void {
  track("design_downloaded", { file_type: file.type });
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = file.name;
  link.click();
  setTimeout(() => { URL.revokeObjectURL(url); }, 10_000);
}

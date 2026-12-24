import type { Images } from "./draw";
import { canvasOf, drawFlat, drawModel, drawSide, renderFaces } from "./draw";
import { loadFonts } from "./fonts";
import type { Doc } from "./model";
import { MATERIALS, PRODUCTS, artOf, colorsOf, isPlain, sideName, sideSize, sidesOf } from "./model";
import type { PdfPage } from "./pdf";
import { buildPdf, namesScript } from "./pdf";

const [W, H] = [1754, 1240]; // A4 landscape at 150 dots per inch
const INK = "#10253f";
const NOTE = "مرجع للتصميم وليس ملف طباعة نهائياً. يراجع المصنع مقاسات القص والطي والألوان قبل الإنتاج.";

async function blobOf(canvas: HTMLCanvasElement, type: string, quality?: number): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((b) => { if (b) resolve(b); else reject(new Error("canvas export failed")); }, type, quality);
  });
}

async function jpegOf(canvas: HTMLCanvasElement): Promise<PdfPage> {
  for (let quality = 0.92; ; quality -= 0.01) {
    const jpeg = new Uint8Array(await (await blobOf(canvas, "image/jpeg", quality)).arrayBuffer());
    if (!namesScript(jpeg) || quality < 0.8) return { jpeg, width: canvas.width, height: canvas.height };
  }
}

export function sizeText(doc: Doc): string {
  return PRODUCTS[doc.product].fields.map(([key, label]) => `${label} ${String(doc.size[key])} مم`).join(" · ");
}

const safeName = (name: string) => name.replace(/[\\/:*?"<>|]+/g, " ").trim().slice(0, 80) || "design";

/** The file factories receive: a cover, the flat view and each designed side. */
export async function designPdf(name: string, doc: Doc, images: Images): Promise<File> {
  await Promise.all([loadFonts([doc]), "fonts" in document ? document.fonts.load('700 40px "Cairo"', "أa") : null]);
  const faces = renderFaces(doc, images, 1400);
  const pages: PdfPage[] = [];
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
    pages.push(await jpegOf(canvas));
  };
  const info = PRODUCTS[doc.product];
  const colors = colorsOf(doc);
  await page(name, `${info.name} · ${sizeText(doc)} · الخامة: ${MATERIALS[doc.material].name}`, (ctx) => {
    ctx.translate(60, 210);
    drawModel(ctx, 800, 780, doc, faces, -0.6, 0.42);
    ctx.translate(834, 0);
    drawModel(ctx, 800, 780, doc, faces, Math.PI - 0.6, 0.42);
    ctx.translate(-834, 820);
    ctx.font = '400 22px "Cairo", sans-serif';
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.direction = "ltr";
    colors.slice(0, 9).forEach((color, i) => {
      ctx.fillStyle = color;
      ctx.fillRect(20 + i * 180, 0, 44, 44);
      ctx.strokeStyle = "#8a99ad";
      ctx.strokeRect(20 + i * 180, 0, 44, 44);
      ctx.fillStyle = INK;
      ctx.fillText(color.toUpperCase(), 74 + i * 180, 22);
    });
  });
  if (sidesOf(doc).length > 1)
    await page("الشكل المفرود", sizeText(doc), (ctx) => {
      ctx.translate(60, 190);
      // A grey that shows on dark and light packaging alike.
      drawFlat(ctx, W - 120, H - 290, doc, faces, "#8a99ad");
    });
  for (const side of sidesOf(doc)) {
    if (isPlain(artOf(doc, side))) continue;
    const { w, h } = sideSize(doc, side);
    await page(sideName(doc, side), `${String(w)} × ${String(h)} مم`, (ctx) => {
      const k = Math.min((W - 160) / w, (H - 300) / h);
      ctx.translate((W - w * k) / 2, 200);
      drawSide(ctx, doc, side, w * k, h * k, images);
      ctx.strokeStyle = "#8a99ad";
      ctx.strokeRect(0, 0, w * k, h * k);
    });
  }
  return new File([buildPdf(pages)], `${safeName(name)}.pdf`, { type: "application/pdf" });
}

/** A picture of the finished packaging, to share. */
export async function designPng(name: string, doc: Doc, images: Images, yaw: number, pitch: number): Promise<File> {
  await loadFonts([doc]);
  const [canvas, ctx] = canvasOf(1600, 1600);
  if (!ctx) throw new Error("no canvas");
  ctx.fillStyle = "#eef3fa";
  ctx.fillRect(0, 0, 1600, 1600);
  drawModel(ctx, 1600, 1600, doc, renderFaces(doc, images, 1600), yaw, pitch);
  return new File([await blobOf(canvas, "image/png")], `${safeName(name)}.png`, { type: "image/png" });
}

export function saveFile(file: File): void {
  const url = URL.createObjectURL(file);
  const link = document.createElement("a");
  link.href = url;
  link.download = file.name;
  link.click();
  setTimeout(() => { URL.revokeObjectURL(url); }, 10_000);
}

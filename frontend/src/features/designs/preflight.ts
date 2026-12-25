import type { Images } from "./draw";
import { canvasOf, layerBox } from "./draw";
import type { Sheet } from "./layers";
import { frameOf } from "./layers";
import type { Doc, Side } from "./model";
import { COATINGS, FINISHES, MATERIALS, artOf, contrast, describeLayer, finishesOf, isPlain, sideName, sideSize, sidesOf, structureOf } from "./model";

/** `stop` blocks sending, `warn` needs a look, `note` is for the factory talk. */
export type Level = "stop" | "warn" | "note";
export interface Finding {
  code: string;
  level: Level;
  text: string;
  side?: Side;
  layerId?: string;
}

// Common starting points in print, not a factory's limits. The screen says so.
const LOW_DPI = 150;
const SMALL_PT = 6;
const THIN_MM = 0.1;
const LOW_CONTRAST = 2;

/**
 * What can be checked from the design itself. It cannot say that a design is
 * ready to print: cutting, colours and finishing limits belong to the factory.
 */
export function preflight(doc: Doc, images: Images, missing: ReadonlySet<string> = new Set()): Finding[] {
  const found: Finding[] = [];
  const [, ctx] = canvasOf(1, 1);
  const sides = sidesOf(doc);
  if (sides.every((s) => isPlain(artOf(doc, s)))) found.push({ code: "blank", level: "stop", text: "التصميم فارغ. أضف لوناً أو نصاً أو صورة أولاً." });
  for (const side of sides) {
    const art = artOf(doc, side);
    const mm = sideSize(doc, side);
    const sheet: Sheet = { ...mm, ctx };
    const unit = Math.min(mm.w, mm.h);
    const base = art.background ?? MATERIALS[doc.material].color;
    const safe = doc.print?.safe_mm ?? 0;
    for (const layer of art.layers) {
      if (layer.hidden) {
        found.push({ code: "hidden", level: "note", side, layerId: layer.id, text: `«${describeLayer(layer)}» مخفي ولن يصل للمصنع.` });
        continue;
      }
      const add = (code: string, level: Level, text: string) => { found.push({ code, level, side, layerId: layer.id, text }); };
      const name = `«${describeLayer(layer)}»`;
      const f = frameOf(sheet, layer);
      const outside = f.r <= 0 || f.b <= 0 || f.l >= mm.w || f.t >= mm.h;
      if (outside) add("outside", "warn", `${name} خارج حدود الوجه بالكامل ولن يظهر.`);
      if (layer.type === "text") {
        if (!layer.text.trim()) add("empty_text", "warn", "نص فارغ. اكتب فيه أو احذفه.");
        const pt = ((layer.size * unit) / 25.4) * 72;
        if (pt < SMALL_PT) add("small_text", "warn", `${name} حجمه ${pt.toFixed(1)} نقطة على العبوة، وقد لا يُقرأ بعد الطباعة.`);
        const over = f.l < 0 || f.t < 0 || f.r > mm.w || f.b > mm.h;
        if (!outside && over) add("text_cut", "warn", `${name} يخرج عن حافة الوجه وسيُقص جزء منه.`);
        else if (!outside && safe > 0 && (f.l < safe || f.t < safe || f.r > mm.w - safe || f.b > mm.h - safe)) add("text_unsafe", "warn", `${name} أقرب للحافة من مسافة الأمان (${String(safe)} مم).`);
        // Only over a flat colour: a shape or a photo underneath may change the answer.
        const under = art.layers.slice(0, art.layers.indexOf(layer)).some((l) => !l.hidden && overlaps(frameOf(sheet, l), f));
        if (!under && !art.pattern && !art.gradient && !layer.gradient && !layer.finish && contrast(layer.color, base) < LOW_CONTRAST) add("contrast", "warn", `لون ${name} قريب جداً من لون الخلفية.`);
      }
      if (layer.type === "image") {
        const image = images.get(layer.file_id);
        if (missing.has(layer.file_id)) add("missing_image", "stop", "صورة لم نستطع تحميلها. احذفها أو ارفعها مرة أخرى.");
        else if (image) {
          const box = layerBox(ctx, layer, unit);
          const crop = layer.crop ?? { w: 1, h: 1 };
          const dpi = Math.min((image.width * crop.w) / box.w, (image.height * crop.h) / box.h) * 25.4;
          if (dpi < LOW_DPI) add("low_dpi", "warn", `${name} دقتها ${String(Math.round(dpi))} نقطة في البوصة على هذا المقاس، وقد تظهر مشوشة. صغّرها أو ارفع نسخة أكبر.`);
        }
      }
      if (layer.type !== "image" && layer.stroke && layer.stroke.width * unit < THIN_MM) add("thin_line", "warn", `خط ${name} أرفع من ${String(THIN_MM)} مم وقد لا يظهر.`);
    }
  }
  const plain = sides.filter((s) => isPlain(artOf(doc, s)));
  if (plain.length > 0 && plain.length < sides.length) found.push({ code: "plain_sides", level: "note", text: `أوجه بدون طباعة: ${plain.map((s) => sideName(doc, s)).join("، ")}.` });
  if (!doc.print) found.push({ code: "no_margins", level: "note", text: "لم تحدد مسافة القص والأمان. اسأل المصنع عنهما واكتبهما في «المقاس والشكل»." });
  else if (!doc.print.from_factory) found.push({ code: "own_margins", level: "note", text: "مسافات القص والأمان من عندك وليست من المصنع. أكّدها معه قبل الإنتاج." });
  if (doc.product !== "custom_dieline") found.push({ code: "schematic", level: "note", text: `شكل «${structureOf(doc).name}» توضيحي. قالب القص الحقيقي يأتي من المصنع.` });
  if (doc.material === "kraft") found.push({ code: "kraft", level: "note", text: "الكرافت البني يُغمّق الألوان الفاتحة. اسأل المصنع عن طبقة بيضاء تحت الطباعة." });
  const finishes = finishesOf(doc).map((f) => FINISHES[f]);
  if (doc.coating) finishes.push(COATINGS[doc.coating]);
  if (finishes.length > 0) found.push({ code: "finishes", level: "note", text: `التشطيب المطلوب: ${finishes.join("، ")}. أكّد مع المصنع أنه يقدّمه وأقل سماكة ممكنة.` });
  const order: Level[] = ["stop", "warn", "note"];
  return found.sort((a, b) => order.indexOf(a.level) - order.indexOf(b.level));
}
const overlaps = (a: { l: number; t: number; r: number; b: number }, b: { l: number; t: number; r: number; b: number }) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;

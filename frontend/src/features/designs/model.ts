import type { DesignDocument } from "../../api/http";

/** The document the server stores (`modules/designs/schemas.py`). */
export type Doc = DesignDocument;
export type Product = Doc["product"];
export type Side = "front" | "back" | "left" | "right" | "top" | "bottom" | "wrap" | "sheet";
export type SideArt = Doc["sides"][string];
export type Layer = SideArt["layers"][number];
export type TextLayer = Extract<Layer, { type: "text" }>;
export type ImageLayer = Extract<Layer, { type: "image" }>;
export type ShapeLayer = Extract<Layer, { type: "shape" }>;
export type PathLayer = Extract<Layer, { type: "path" }>;
export type Gradient = NonNullable<SideArt["gradient"]>;
export type Stroke = NonNullable<ShapeLayer["stroke"]>;
export type Finish = NonNullable<Layer["finish"]>;
/** Any field of any kind of layer; callers only set what the layer has. */
export type LayerChange = Partial<Omit<TextLayer, "type">> | Partial<Omit<ImageLayer, "type">> | Partial<Omit<ShapeLayer, "type">> | Partial<Omit<PathLayer, "type">>;
export type Pattern = NonNullable<SideArt["pattern"]>;
type SizeKey = keyof Doc["size"];

export const MAX_LAYERS = 200;

interface ProductInfo {
  name: string;
  /** The packaging type's code in Packly's vocabulary. */
  packaging: string;
  material: Doc["material"];
  size: [length: number, width: number, height: number];
  fields: [SizeKey, string][];
  sides: [Side, string][];
}
interface Structure {
  code: string;
  name: string;
  /** Sides this structure does not have. */
  without?: Side[];
}

const BOX_FIELDS: [SizeKey, string][] = [
  ["length_mm", "الطول"],
  ["width_mm", "العرض"],
  ["height_mm", "الارتفاع"],
];
const BOX_SIDES: [Side, string][] = [
  ["front", "الأمام"],
  ["back", "الخلف"],
  ["right", "الجانب الأيمن"],
  ["left", "الجانب الأيسر"],
  ["top", "الأعلى"],
  ["bottom", "الأسفل"],
];

export const PRODUCTS: Record<Product, ProductInfo> = {
  shipping_box: { name: "علبة شحن", packaging: "box", material: "kraft", size: [300, 220, 180], fields: BOX_FIELDS, sides: BOX_SIDES },
  product_box: { name: "علبة منتج", packaging: "box", material: "white", size: [110, 70, 170], fields: BOX_FIELDS, sides: BOX_SIDES },
  pizza_box: { name: "علبة بيتزا", packaging: "box", material: "kraft", size: [320, 320, 45], fields: BOX_FIELDS, sides: BOX_SIDES },
  paper_bag: { name: "شنطة ورقية", packaging: "bag", material: "kraft", size: [240, 110, 310], fields: BOX_FIELDS, sides: BOX_SIDES.slice(0, 4) },
  paper_cup: {
    name: "كوب ورقي",
    packaging: "cup",
    material: "white",
    size: [90, 60, 110],
    fields: [
      ["length_mm", "قطر الفوهة"],
      ["width_mm", "قطر القاعدة"],
      ["height_mm", "الارتفاع"],
    ],
    sides: [["wrap", "محيط الكوب"]],
  },
  food_wrap: {
    name: "ورق تغليف",
    packaging: "food_wrap",
    material: "white",
    size: [350, 260, 10],
    fields: [
      ["length_mm", "الطول"],
      ["width_mm", "العرض"],
    ],
    sides: [["sheet", "الورقة"]],
  },
  pouch: {
    name: "كيس مرن",
    packaging: "flexible_packaging",
    material: "white",
    size: [160, 70, 230],
    fields: [
      ["length_mm", "العرض"],
      ["width_mm", "عمق القاعدة"],
      ["height_mm", "الارتفاع"],
    ],
    sides: BOX_SIDES.slice(0, 2),
  },
  // Only made by importing a factory's cutting drawing.
  custom_dieline: { name: "قالب قص من المصنع", packaging: "", material: "white", size: [400, 300, 10], fields: [], sides: [["sheet", "القالب المفرود"]] },
};
export const PRODUCT_CODES = (Object.keys(PRODUCTS) as Product[]).filter((p): p is Exclude<Product, "custom_dieline"> => p !== "custom_dieline");

/**
 * How each product is put together. They change the picture and the flat
 * drawing, which stay illustrations: only a factory's file has real cutting
 * dimensions. The first of each list is what a design without a choice has.
 */
export const STRUCTURES: Record<Product, Structure[]> = {
  shipping_box: [{ code: "flaps", name: "قلابات فوق وتحت" }, { code: "open_top", name: "بدون غطاء علوي", without: ["top"] }],
  product_box: [
    { code: "tuck", name: "غطاء وقاعدة بلسان" },
    { code: "open_top", name: "مفتوحة من أعلى", without: ["top"] },
    { code: "sleeve", name: "جراب مفتوح الطرفين", without: ["top", "bottom"] },
  ],
  pizza_box: [{ code: "hinged", name: "غطاء متصل" }],
  paper_bag: [
    { code: "rope", name: "يد حبل" },
    { code: "flat_handle", name: "يد ورق مسطحة" },
    { code: "die_cut", name: "فتحة يد مقصوصة" },
    { code: "no_handle", name: "بدون يد" },
  ],
  paper_cup: [{ code: "open", name: "بدون غطاء" }, { code: "lid", name: "بغطاء" }],
  food_wrap: [{ code: "sheet", name: "ورق مقصوص" }],
  pouch: [{ code: "stand_up", name: "قاعدة واقفة" }, { code: "zip", name: "قاعدة وسوستة" }, { code: "flat", name: "مسطح بدون قاعدة" }],
  custom_dieline: [{ code: "factory", name: "حسب ملف المصنع" }],
};
export function structureOf(doc: Pick<Doc, "product" | "structure">): Structure {
  const all = STRUCTURES[doc.product];
  return all.find((s) => s.code === doc.structure) ?? all[0] ?? { code: "", name: "" };
}
export const MATERIALS: Record<Doc["material"], { name: string; color: string }> = {
  kraft: { name: "كرافت بني", color: "#c99b69" },
  white: { name: "أبيض", color: "#faf9f6" },
};

export const EMPTY_SIDE: SideArt = { background: null, pattern: null, layers: [] };
export const sidesOf = (doc: Doc): Side[] => {
  const without = structureOf(doc).without ?? [];
  return PRODUCTS[doc.product].sides.map(([side]) => side).filter((side) => !without.includes(side));
};
export const sideName = (doc: Doc, side: Side) =>
  PRODUCTS[doc.product].sides.find(([s]) => s === side)?.[1] ?? "";
export const artOf = (doc: Doc, side: Side): SideArt => doc.sides[side] ?? EMPTY_SIDE;
export const isPlain = (art: SideArt) => !art.background && !art.gradient && !art.pattern && art.layers.length === 0;
/** The side people look at first. */
export const mainSide = (product: Product): Side =>
  product === "pizza_box" ? "top" : (PRODUCTS[product].sides[0]?.[0] ?? "front");

/** A side's printed area in millimetres. */
export function sideSize({ product, size }: Pick<Doc, "product" | "size">, side: Side): { w: number; h: number } {
  const { length_mm: l, width_mm: w, height_mm: h } = size;
  if (product === "paper_cup") return { w: Math.round((Math.PI * (l + w)) / 2), h };
  if (side === "sheet" || side === "top" || side === "bottom") return { w: l, h: w };
  return { w: side === "left" || side === "right" ? w : l, h };
}

export function withSide(doc: Doc, side: Side, change: Partial<SideArt>): Doc {
  return { ...doc, sides: { ...doc.sides, [side]: { ...artOf(doc, side), ...change } } };
}

export function withLayer(doc: Doc, side: Side, id: string, change: LayerChange): Doc {
  return withSide(doc, side, {
    layers: artOf(doc, side).layers.map((l) => (l.id === id ? ({ ...l, ...change } as Layer) : l)),
  });
}

/** Up (`1`) is nearer the viewer, as in the layers list. */
export function moveLayer(doc: Doc, side: Side, id: string, by: 1 | -1): Doc {
  const layers = [...artOf(doc, side).layers];
  const from = layers.findIndex((l) => l.id === id);
  const layer = layers[from];
  const to = from + by;
  if (!layer || to < 0 || to >= layers.length) return doc;
  layers.splice(from, 1);
  layers.splice(to, 0, layer);
  return withSide(doc, side, { layers });
}

export const newId = () => crypto.randomUUID();
/** New ids, and new groups, so a copy never moves with its original. */
export function copyLayers(layers: Layer[]): Layer[] {
  const groups = new Map<string, string>();
  return layers.map((l) => {
    if (!l.group) return { ...l, id: newId() };
    const group = groups.get(l.group) ?? newId();
    groups.set(l.group, group);
    return { ...l, id: newId(), group };
  });
}
const copyArt = (art: SideArt): SideArt => ({ ...art, layers: copyLayers(art.layers) });

export function copyToAll(doc: Doc, from: Side): Doc {
  const art = artOf(doc, from);
  return { ...doc, sides: Object.fromEntries(sidesOf(doc).map((s) => [s, s === from ? art : copyArt(art)])) };
}

export function textLayer(text: string, change: Partial<TextLayer> = {}): TextLayer {
  return {
    id: newId(), type: "text", text, font: "cairo", size: 0.14, color: "#10253f", bold: true, align: "center", spacing: 0,
    x: 0.5, y: 0.5, rotation: 0, opacity: 1, ...change,
  };
}
export function shapeLayer(shape: string, change: Partial<ShapeLayer> = {}): ShapeLayer {
  return { id: newId(), type: "shape", shape, color: "#1577e0", w: 0.35, h: 0.35, x: 0.5, y: 0.5, rotation: 0, opacity: 1, ...change };
}
export function pathLayer(d: string, change: Partial<PathLayer> = {}): PathLayer {
  return { id: newId(), type: "path", d, rule: "nonzero", color: "#1577e0", w: 0.35, h: 0.35, x: 0.5, y: 0.5, rotation: 0, opacity: 1, ...change };
}
/** An image as large as fits comfortably, in its own proportions. */
export function imageLayer(fileId: string, width: number, height: number): ImageLayer {
  const k = 0.5 / Math.max(width, height, 1);
  return {
    id: newId(), type: "image", file_id: fileId, w: Math.max(width * k, 0.01), h: Math.max(height * k, 0.01),
    x: 0.5, y: 0.5, rotation: 0, opacity: 1,
  };
}

export function describeLayer(layer: Layer): string {
  if (layer.name) return layer.name;
  if (layer.type === "text") return `نص: ${layer.text.trim().slice(0, 30) || "فارغ"}`;
  if (layer.type === "image") return "صورة";
  return layer.type === "path" ? "رسم" : `شكل: ${SHAPE_NAMES[layer.shape] ?? ""}`;
}

export function imageIds(doc: Doc): string[] {
  const ids = Object.values(doc.sides).flatMap((a) => a.layers.flatMap((l) => (l.type === "image" ? [l.file_id] : [])));
  return [...new Set(ids)].sort();
}

/** The PDFs that pictures were made from; the factory gets them as they are. */
export function sourceIds(doc: Doc): string[] {
  const ids = sidesOf(doc).flatMap((s) => artOf(doc, s).layers.flatMap((l) => (l.type === "image" && !l.hidden && l.source_file_id ? [l.source_file_id] : [])));
  return [...new Set(ids)];
}

/** The chosen colours, without the bare material and without photos. */
export function colorsOf(doc: Doc): string[] {
  const stops = (g: Gradient | null | undefined) => g?.stops.map((s) => s.color) ?? [];
  const colors = sidesOf(doc).flatMap((side) => {
    const art = artOf(doc, side);
    return [
      ...(art.gradient ? stops(art.gradient) : [art.background]),
      art.pattern?.color,
      ...art.layers.flatMap((l) => {
        // Foil is a material of its own, not an ink.
        if (l.type === "image" || l.hidden || l.finish?.startsWith("foil")) return [];
        return [...(l.gradient ? stops(l.gradient) : [l.color]), l.stroke?.color];
      }),
    ];
  });
  return [...new Set(colors.filter((c): c is string => typeof c === "string"))];
}
export const hasGradient = (doc: Doc) =>
  sidesOf(doc).some((s) => artOf(doc, s).gradient ?? artOf(doc, s).layers.some((l) => l.type !== "image" && l.gradient));

export function luminance(color: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((i) => {
    const c = parseInt(color.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
export function contrast(a: string, b: string): number {
  const [x, y] = [luminance(a), luminance(b)];
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
}
/** A text colour that can be read on this side. */
export function inkOn(doc: Doc, side: Side): string {
  const base = artOf(doc, side).background ?? MATERIALS[doc.material].color;
  return contrast("#10253f", base) >= contrast("#ffffff", base) ? "#10253f" : "#ffffff";
}

export const SHAPE_NAMES: Record<string, string | undefined> = {
  rect: "مستطيل", rounded: "مستطيل بحواف دائرية", circle: "دائرة", ring: "حلقة", frame: "إطار", line: "خط",
  triangle: "مثلث", diamond: "معين", hexagon: "سداسي", star: "نجمة", badge: "ختم", sparkle: "لمعة",
  heart: "قلب", leaf: "ورقة شجر", drop: "نقطة", arch: "قوس", ribbon: "شريط", wave: "موجة",
  square_frame: "إطار مربع", pill: "كبسولة", pentagon: "خماسي", octagon: "ثماني", star4: "نجمة رباعية", star8: "نجمة ثمانية", burst: "انفجار",
  plus: "علامة زائد", cross_mark: "علامة خطأ", arrow: "سهم", chevron: "سهم عريض", bubble: "فقاعة كلام", half_circle: "نصف دائرة", quarter: "ربع دائرة",
  trapezoid: "شبه منحرف", parallelogram: "متوازي أضلاع", cloud: "سحابة", crescent: "هلال", flower: "وردة", banner: "راية", ticket: "تذكرة",
  shield: "درع", mihrab: "محراب", scallop: "دائرة مموجة", crown: "تاج",
  this_way_up: "هذا الجانب لأعلى", fragile: "قابل للكسر", keep_dry: "يحفظ جافاً",
};
export const COATINGS: Record<NonNullable<Doc["coating"]>, string> = { matte: "مط", gloss: "لامع", soft_touch: "ملمس ناعم" };
export const FINISHES: Record<Finish, string> = {
  foil_gold: "فويل ذهبي", foil_silver: "فويل فضي", foil_copper: "فويل نحاسي", emboss: "بارز", deboss: "غائر", spot_uv: "لمعة موضعية (Spot UV)",
};
export function finishesOf(doc: Doc): Finish[] {
  return [...new Set(sidesOf(doc).flatMap((s) => artOf(doc, s).layers.flatMap((l) => (l.finish && !l.hidden ? [l.finish] : []))))];
}
export const PATTERNS: Record<string, string | undefined> = {
  dots: "نقط", stripes: "خطوط مائلة", lines: "خطوط أفقية", checks: "مربعات", grid: "شبكة", waves: "موج", triangles: "مثلثات", confetti: "قصاصات",
  stars: "نجوم", zellige: "زخرفة ثمانية", scales: "قشور", chevrons: "زجزاج", herringbone: "سنبلة", plus: "علامات زائد", hearts: "قلوب", leaves: "أوراق شجر",
};

// ───────────── ready starts (Packly's own) ─────────────

export interface Palette {
  name: string;
  base: string;
  ink: string;
  accent: string;
}
export const PALETTES: Palette[] = [
  { name: "كحلي وذهبي", base: "#0b2545", ink: "#ffffff", accent: "#e0b04b" },
  { name: "أزرق Packly", base: "#1577e0", ink: "#ffffff", accent: "#0b2545" },
  { name: "كريمي وبني", base: "#f6ead7", ink: "#4a2c17", accent: "#c4692d" },
  { name: "أخضر طبيعي", base: "#1f5a43", ink: "#f7f3e3", accent: "#a9cf7b" },
  { name: "وردي ناعم", base: "#f8d3d8", ink: "#7a1f3d", accent: "#e5677f" },
  { name: "أصفر مرح", base: "#ffc928", ink: "#1d1d1f", accent: "#ef4b3e" },
  { name: "أسود فاخر", base: "#161616", ink: "#f5f1e8", accent: "#c9a25e" },
  { name: "بنفسجي", base: "#5b3aa8", ink: "#ffffff", accent: "#ffb84d" },
];

export interface Template {
  code: string;
  name: string;
  make: (p: Palette, brand: string) => { main: SideArt; rest: SideArt };
}
const plain = (background: string | null): SideArt => ({ ...EMPTY_SIDE, background });
export const TEMPLATES: Template[] = [
  {
    code: "clean",
    name: "بسيط",
    make: (p, brand) => ({
      main: { ...plain(p.base), layers: [
        textLayer(brand, { size: 0.17, color: p.ink, y: 0.46 }),
        shapeLayer("rect", { color: p.accent, w: 0.28, h: 0.02, y: 0.62 }),
      ] },
      rest: plain(p.base),
    }),
  },
  {
    code: "badge",
    name: "ختم",
    make: (p, brand) => ({
      main: { ...EMPTY_SIDE, layers: [
        shapeLayer("badge", { color: p.base, w: 0.8, h: 0.8 }),
        shapeLayer("ring", { color: p.accent, w: 0.64, h: 0.64 }),
        textLayer(brand, { font: "lalezar", bold: false, size: 0.12, color: p.ink }),
      ] },
      rest: EMPTY_SIDE,
    }),
  },
  {
    code: "dots",
    name: "منقط",
    make: (p, brand) => {
      const pattern: Pattern = { kind: "dots", color: p.accent, scale: 0.12 };
      return {
        main: { background: p.base, pattern, layers: [
          shapeLayer("rounded", { color: p.ink, w: 0.8, h: 0.3 }),
          textLayer(brand, { size: 0.14, color: p.base }),
        ] },
        rest: { background: p.base, pattern, layers: [] },
      };
    },
  },
  {
    code: "luxury",
    name: "فاخر",
    make: (p, brand) => ({
      main: { ...plain(p.base), layers: [
        shapeLayer("frame", { color: p.accent, w: 0.86, h: 0.86 }),
        shapeLayer("sparkle", { color: p.accent, w: 0.14, h: 0.14, y: 0.34 }),
        textLayer(brand, { font: "amiri", size: 0.17, color: p.accent, y: 0.53 }),
      ] },
      rest: plain(p.base),
    }),
  },
  {
    code: "party",
    name: "مرح",
    make: (p, brand) => {
      const pattern: Pattern = { kind: "confetti", color: p.accent, scale: 0.2 };
      return {
        main: { background: p.base, pattern, layers: [
          shapeLayer("circle", { color: p.accent, w: 0.72, h: 0.72 }),
          textLayer(brand, { font: "lalezar", bold: false, size: 0.16, color: p.base }),
        ] },
        rest: { background: p.base, pattern, layers: [] },
      };
    },
  },
  {
    code: "wave",
    name: "موجة",
    make: (p, brand) => ({
      main: { ...plain(p.ink), layers: [
        shapeLayer("wave", { color: p.base, w: 1.6, h: 0.6, y: 0.9 }),
        textLayer(brand, { font: "reem_kufi", size: 0.17, color: p.base, y: 0.36 }),
      ] },
      rest: plain(p.base),
    }),
  },
  {
    code: "zellige",
    name: "زخرفة",
    make: (p, brand) => {
      const pattern: Pattern = { kind: "zellige", color: p.accent, scale: 0.16 };
      return {
        main: { background: p.base, pattern, layers: [
          shapeLayer("diamond", { color: p.base, w: 0.92, h: 0.92 }),
          shapeLayer("diamond", { color: p.accent, w: 0.86, h: 0.86 }),
          shapeLayer("diamond", { color: p.base, w: 0.83, h: 0.83 }),
          textLayer(brand, { font: "aref_ruqaa", size: 0.15, color: p.accent }),
        ] },
        rest: { background: p.base, pattern, layers: [] },
      };
    },
  },
  {
    code: "split",
    name: "نصفين",
    make: (p, brand) => ({
      main: { ...plain(p.base), layers: [
        shapeLayer("rect", { color: p.ink, w: 3, h: 1.6, y: 1 }),
        shapeLayer("circle", { color: p.accent, w: 0.4, h: 0.4, y: 0.5 }),
        textLayer(brand, { font: "changa", size: 0.15, color: p.ink, y: 0.2 }),
      ] },
      rest: plain(p.base),
    }),
  },
  {
    code: "sunset",
    name: "تدرّج",
    make: (p, brand) => {
      const gradient: Gradient = { kind: "linear", angle: 60, stops: [{ at: 0, color: p.base }, { at: 1, color: p.accent }] };
      return {
        main: { ...plain(p.base), gradient, layers: [textLayer(brand, { font: "tajawal", size: 0.2, color: p.ink })] },
        rest: { ...plain(p.base), gradient },
      };
    },
  },
  {
    code: "label",
    name: "ملصق",
    make: (p, brand) => ({
      main: { ...EMPTY_SIDE, layers: [
        shapeLayer("rounded", { color: p.base, w: 0.82, h: 0.62 }),
        textLayer(brand, { font: "el_messiri", size: 0.15, color: p.ink, y: 0.46 }),
        shapeLayer("rect", { color: p.accent, w: 0.4, h: 0.012, y: 0.58 }),
        textLayer("صُنع بعناية", { font: "almarai", bold: false, size: 0.055, color: p.ink, y: 0.65 }),
      ] },
      rest: EMPTY_SIDE,
    }),
  },
  {
    code: "botanical",
    name: "أوراق",
    make: (p, brand) => {
      const pattern: Pattern = { kind: "leaves", color: p.accent, scale: 0.2 };
      return {
        main: { background: p.base, pattern, layers: [
          shapeLayer("circle", { color: p.ink, w: 0.7, h: 0.7 }),
          textLayer(brand, { font: "markazi", size: 0.17, color: p.base }),
        ] },
        rest: { background: p.base, pattern, layers: [] },
      };
    },
  },
  {
    code: "bold",
    name: "عنوان ضخم",
    make: (p, brand) => ({
      main: { ...plain(p.accent), layers: [
        textLayer(brand, { font: "lalezar", bold: false, size: 0.3, color: p.base, y: 0.5, width: 0.95, line_height: 1.05 }),
      ] },
      rest: plain(p.accent),
    }),
  },
];

export function applyTemplate(doc: Doc, template: Template, palette: Palette, brand: string): Doc {
  const { main, rest } = template.make(palette, brand);
  // The two large sides carry the name; the others carry the colour.
  const mains: Side[] = [mainSide(doc.product), "front", "back"];
  return {
    ...doc,
    sides: Object.fromEntries(sidesOf(doc).map((s) => {
      const lowBox = doc.product === "pizza_box" && s !== "top";
      return [s, copyArt(mains.includes(s) && !lowBox ? main : rest)];
    })),
  };
}

export function newDoc(product: Product): Doc {
  const { size: [length_mm, width_mm, height_mm], material } = PRODUCTS[product];
  return { product, size: { length_mm, width_mm, height_mm }, material, sides: {} };
}

/** A saved template on another design: its sides that this product has. */
export function applySaved(doc: Doc, from: Doc): Doc {
  if (doc.product === "custom_dieline") return withSide(doc, "sheet", copyArt(artOf(from, mainSide(from.product))));
  const main = artOf(from, mainSide(from.product));
  return {
    ...doc, material: from.material, coating: from.coating ?? null,
    sides: Object.fromEntries(sidesOf(doc).map((s) => [s, copyArt(from.sides[s] ?? (s === mainSide(doc.product) ? main : { ...EMPTY_SIDE, background: main.background ?? null }))])),
  };
}

/** The sample shown on a product's card, and what a new design starts from. */
export function starter(product: Product, brand: string): Doc {
  const n = Object.keys(PRODUCTS).indexOf(product);
  const template = TEMPLATES[[0, 3, 1, 5, 4, 2, 0][n] ?? 0];
  const palette = PALETTES[[1, 0, 5, 3, 7, 2, 4][n] ?? 0];
  const doc = newDoc(product);
  return template && palette ? applyTemplate(doc, template, palette, brand) : doc;
}

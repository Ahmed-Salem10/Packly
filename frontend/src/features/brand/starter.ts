import { drawLayer, textBox, type Images } from "../designs/draw";
import { loadFonts } from "../designs/fonts";
import type { Doc, Layer, Pattern, Side, SideArt, TextLayer } from "../designs/model";
import { luminance, mainSide, newDoc, pathLayer, shapeLayer, sideSize, sidesOf, textLayer } from "../designs/model";
import type { Art, Face } from "./arts";
import { CLEAR, FIRST, WAYS, artwork } from "./arts";
import type { Brand } from "./draft";
import { iconOf } from "./icons";
import type { PackCode } from "./packs";
import { PACKS, SELLS, sizeOf } from "./packs";
import { drawGround, modelOf } from "./render";
import type { Mood } from "./world";
import { mix, readable } from "./world";

export const NO_IMAGES: Images = new Map();

export const MARKS: [Brand["mark"], string][] = [["word", "اسم بس"], ["icon", "رمز واسم"], ["seal", "ختم"], ["letter", "حرف"], ["tag", "ملصق"]];
const LAYOUTS: Brand["layout"][] = ["classic", "cropped", "label", "tonal"];
export const STEPS: [Brand["step"], string][] = [["idea", "الفكرة"], ["looks", "الشكل"], ["brand", "البراند"], ["share", "النتيجة"]];
/** Round numbers to start a request from; not what any factory accepts. */
export const QUANTITIES = [50, 100, 300, 500, 1000, 3000];

/** Base, ink on it, accent, and the wall behind the packaging. */
type Colors = readonly [base: string, ink: string, accent: string, stage: string, name: string];
interface Style {
  name: string;
  arabic: string[];
  latin: string[];
  patterns: Pattern["kind"][];
  colors: Colors[];
  mood: Mood;
  /** Light letters are gold foil. */
  foil?: boolean;
}
export const STYLES: Record<Brand["style"], Style> = {
  natural: {
    name: "طبيعي", mood: "light", arabic: ["el_messiri", "markazi", "tajawal", "aref_ruqaa"], latin: ["playfair", "montserrat", "caveat", "poppins"], patterns: ["leaves", "lines", "waves", "grid"],
    // The papers `world.ts` knows as raw: kept in step with it by a test.
    colors: [
      ["#bd9c77", "#2c2018", "#f3e8d6", "#dccbb1", "كرافت"],
      ["#ebe2d2", "#54402f", "#b48d67", "#d5c7b1", "شوفان"],
      ["#c5c7b5", "#353d2a", "#f2eddd", "#a9ae92", "مريمية ناشفة"],
      ["#ae806b", "#fbf1e4", "#5d3626", "#dcc0ab", "فخار"],
      ["#7a7b64", "#f6f0df", "#c9b98f", "#c4c2a5", "ورق زيتون"],
      ["#c6bfb2", "#37322c", "#f4efe5", "#ddd7cc", "حجر"],
      ["#d2be9a", "#4a3319", "#f8efdc", "#e6d7b9", "قمح"],
      ["#c8aca0", "#4b2b24", "#f6e9e0", "#e2cdc1", "ورد ناشف"],
      ["#5b493e", "#f0e2cd", "#b08a68", "#c8b299", "بن"],
      ["#a58260", "#fdf7ea", "#3f2c1d", "#d9c4a4", "كرافت وأبيض"],
    ],
  },
  bold: {
    name: "جريء", mood: "light", arabic: ["lalezar", "changa", "reem_kufi", "cairo"], latin: ["bebas", "oswald", "poppins", "montserrat"], patterns: ["stripes", "checks", "chevrons", "dots"],
    colors: [
      ["#d8391c", "#fdeedd", "#2a0f0b", "#d8391c", "طماطم"],
      ["#1a2cc4", "#f5efe4", "#ffb48c", "#1a2cc4", "أزرق كهربا"],
      ["#151515", "#f5f1ea", "#d8391c", "#d8391c", "أسود وأحمر"],
      ["#f7bd2f", "#1f1610", "#d8391c", "#f7bd2f", "أصفر"],
      ["#d31f6b", "#fff0e8", "#3a0a20", "#d31f6b", "فوشيا"],
      ["#b9e02f", "#18230a", "#f7fbe2", "#b9e02f", "لايم"],
      ["#f26a1b", "#1d0f06", "#fff1df", "#f26a1b", "برتقاني"],
      ["#5b2bd6", "#f6f0ff", "#ffd34d", "#5b2bd6", "بنفسجي"],
      ["#0f7a43", "#fbf6e6", "#ffd23f", "#0f7a43", "أخضر ملعب"],
      ["#f6f3ec", "#1535c9", "#ffb48c", "#1535c9", "أبيض وأزرق"],
    ],
  },
  retro: {
    name: "ريترو", mood: "deep", arabic: ["lalezar", "aref_ruqaa", "reem_kufi", "markazi"], latin: ["pacifico", "oswald", "playfair", "bebas"], patterns: ["stripes", "scales", "waves", "stars"],
    colors: [
      ["#641c2b", "#f6e3c5", "#e39a5b", "#e39a5b", "نبيتي وعسلي"],
      ["#f3e9bd", "#6a1740", "#d9a5c7", "#6a1740", "كريمي وتوتي"],
      ["#23523d", "#f5e9cf", "#e8a13c", "#e8a13c", "أخضر ومستردة"],
      ["#cf6230", "#fdf0dc", "#5a2413", "#f2cf9b", "قرميد"],
      ["#1f3557", "#f6e8cc", "#e2823f", "#e2823f", "كحلي وبرتقاني"],
      ["#1f5a5c", "#f7ead0", "#e9a9a0", "#e9a9a0", "بترولي ووردي"],
      ["#dfa02f", "#3b1d12", "#fbeccb", "#8c2f1d", "مستردة"],
      ["#4a2a1a", "#f4e2c4", "#cf9450", "#d9a566", "بني وكراميل"],
      ["#4a4f24", "#f8efd2", "#d98a3d", "#d8c27a", "زيتوني"],
      ["#e5a79c", "#4a1626", "#f8ead6", "#b9503f", "وردي قديم"],
    ],
  },
  cute: {
    name: "كيوت", mood: "light", arabic: ["tajawal", "lalezar", "el_messiri", "changa"], latin: ["pacifico", "poppins", "caveat", "montserrat"], patterns: ["dots", "hearts", "waves", "checks"],
    colors: [
      ["#f0bccb", "#7c1d3f", "#fff3ee", "#e98aa8", "وردي"],
      ["#b5d2e7", "#1f3f6e", "#fdf6ea", "#7fb0d8", "سماوي"],
      ["#c9dcbb", "#2f5238", "#fff6e0", "#93bd86", "فستقي"],
      ["#c9b9ee", "#3f2a7a", "#fff2d8", "#a48be0", "لافندر"],
      ["#fbcdb1", "#7a2f1d", "#fff6ea", "#f39c78", "خوخي"],
      ["#f8e48b", "#5b4308", "#fffaf0", "#f0c93f", "ليموني"],
      ["#bfe8dc", "#17524a", "#fff7ee", "#74c7b2", "مينت"],
      ["#fbe3e6", "#b3203f", "#ffffff", "#e8566f", "فراولة"],
      ["#fbf3e2", "#2b57a5", "#f5b8c6", "#8fb4e6", "كريمي وأزرق"],
      ["#dcb3e0", "#5a1f63", "#fff3e0", "#bf7fc6", "أوركيد"],
    ],
  },
  calm: {
    name: "هادي", mood: "light", arabic: ["el_messiri", "tajawal", "markazi", "almarai"], latin: ["playfair", "montserrat", "poppins", "caveat"], patterns: ["lines", "leaves", "waves", "grid"],
    colors: [
      ["#e9e1d4", "#35322c", "#b7a78f", "#c9b9a2", "رملي"],
      ["#a3b295", "#1f2c1c", "#f1ecdf", "#7f9170", "مريمية"],
      ["#a9694b", "#fdf3e7", "#7a4a33", "#e4c3ad", "طيني"],
      ["#b3c2cb", "#22323b", "#f2efe8", "#8ea3b0", "رمادي أزرق"],
      ["#f4f0e8", "#4a463e", "#c9bda8", "#dad0bf", "كتان"],
      ["#d9b8ab", "#44261f", "#f6ece4", "#c79b8b", "وردي ترابي"],
      ["#9a9e7a", "#23250f", "#f1eddd", "#80845f", "زيتون"],
      ["#d4e0e4", "#28424d", "#f7f3ea", "#a9c1ca", "ضباب"],
      ["#8a6a55", "#fbf3e8", "#d9c3ac", "#b99a80", "موكا"],
      ["#cfc8d8", "#372f45", "#f6f1ec", "#a79cb8", "خزامى"],
    ],
  },
  luxe: {
    name: "فخم", mood: "night", foil: true, arabic: ["aref_ruqaa", "amiri", "markazi", "el_messiri"], latin: ["playfair", "montserrat", "oswald", "poppins"], patterns: ["zellige", "lines", "grid", "herringbone"],
    colors: [
      ["#3a0f1b", "#e8cfa6", "#6a2436", "#3a0f1b", "نبيتي ودهبي"],
      ["#10261e", "#dcc48d", "#244639", "#10261e", "زمردي"],
      ["#131313", "#d9c08a", "#2b2a28", "#1c1b1a", "أسود ودهبي"],
      ["#ebe4d8", "#2a2420", "#b08d57", "#b08d57", "عاجي"],
      ["#101c38", "#dfc690", "#243559", "#101c38", "كحلي ملكي"],
      ["#2a1440", "#e3c995", "#44275f", "#2a1440", "بنفسجي ملكي"],
      ["#0d2f36", "#e0c58c", "#1d4a53", "#0d2f36", "بترولي"],
      ["#2b1912", "#e2c196", "#4a2e22", "#2b1912", "شوكولاتة"],
      ["#f6f2ea", "#7d5b22", "#d8bf8c", "#1c1b1a", "أبيض ودهبي"],
      ["#e6c9c0", "#4a1f28", "#b9826f", "#4a1f28", "روز"],
    ],
  },
};
/** Beside each colour set, in the same order: what a print adds to it. */
const POPS: Record<Brand["style"], (readonly [string, string])[]> = {
  natural: [["#7c5f45", "#85856a"], ["#959881", "#c0a48b"], ["#84886f", "#b0917a"], ["#e0c8b4", "#77503f"], ["#d8cfb4", "#ab8a69"], ["#8d8679", "#a38a73"], ["#a08259", "#85866a"], ["#98705f", "#8f917b"], ["#c0a489", "#8e907a"], ["#e3d4bb", "#6f725a"]],
  bold: [["#ff9f1c", "#ffd9c7"], ["#ff5a36", "#ffd34d"], ["#d8391c", "#f7bd2f"], ["#d8391c", "#fff4d6"], ["#ff9ac1", "#ffd34d"], ["#5b2bd6", "#ffffff"], ["#fff1df", "#ffd34d"], ["#ff6fb5", "#ffd34d"], ["#ffd23f", "#f26a1b"], ["#ff5a36", "#ffd34d"]],
  retro: [["#e39a5b", "#d4574a"], ["#d2574b", "#e2a33c"], ["#e8a13c", "#d96f4a"], ["#5a2413", "#f2c14e"], ["#e2823f", "#8fb3b0"], ["#e9a9a0", "#e2b04a"], ["#b8431f", "#fbeccb"], ["#cf9450", "#b8502f"], ["#d98a3d", "#e9d08a"], ["#b9503f", "#f8ead6"]],
  cute: [["#e8567f", "#ffffff"], ["#f59bb4", "#ffe08a"], ["#f2a0a8", "#ffe39a"], ["#ff9fc0", "#fff2d8"], ["#e8604c", "#ffe08a"], ["#f08a4b", "#ffffff"], ["#ff9e8a", "#ffe08a"], ["#ff8fa6", "#ffd36b"], ["#f08aa5", "#ffd36b"], ["#ff8fb8", "#ffe39a"]],
  calm: [["#a9694b", "#8d9a7c"], ["#f1ecdf", "#c98f6b"], ["#e9c9a8", "#5f3222"], ["#f2efe8", "#c99a7a"], ["#b98a6a", "#97a488"], ["#a35c48", "#f6ece4"], ["#f1eddd", "#c08a5a"], ["#7f9fae", "#d9a88a"], ["#d9c3ac", "#b5653f"], ["#9a86b0", "#d8b0a0"]],
  luxe: [["#b98a4e", "#7a2b40"], ["#a98f52", "#2f5a4b"], ["#a88b4f", "#f1e6c8"], ["#b08d57", "#8a6a3c"], ["#a88f58", "#31487a"], ["#b08f5c", "#5d3b7d"], ["#a98f58", "#2a6470"], ["#b58a5c", "#6a4433"], ["#b8924a", "#d8bf8c"], ["#b9826f", "#f4e3dc"]],
};
const FONT_NAMES: Record<string, string> = {
  lalezar: "لاليزار", changa: "تشانجا", cairo: "كايرو", reem_kufi: "كوفي", aref_ruqaa: "رقعة", markazi: "نسخ", tajawal: "تجوال", el_messiri: "المسيري", almarai: "المراعي", amiri: "أميري",
  bebas: "Bebas", poppins: "Poppins", montserrat: "Montserrat", oswald: "Oswald", pacifico: "Pacifico", playfair: "Playfair", caveat: "Caveat",
};
export const fontName = (code: string) => FONT_NAMES[code] ?? code;

export const nameOf = (brand: Brand) => brand.name.trim() || "براندك";
export const isArabic = (text: string) => /[\u0600-\u06ff]/.test(text);
export const facesOf = (brand: Brand) => STYLES[brand.style][isArabic(nameOf(brand)) ? "arabic" : "latin"];
const at = <T,>(list: readonly T[], i: number): T => list[i % list.length] as T;

type Choice = Pick<Brand, "color" | "font" | "mark" | "layout" | "art" | "twist">;
/** The next art of a direction, and of the four versions of each. */
function artOf(i: number, style: Brand["style"], way: Brand["way"]): Pick<Brand, "art" | "twist"> {
  const list = way === "mix" ? FIRST[style] : WAYS[way][1];
  const lap = Math.floor(i / list.length);
  return { art: at(list, i), twist: (lap + (way === "mix" ? i : 0)) % 4 };
}
/** One of the four looks on show, from the colour picked first; another round brings four other colours. */
export const choiceOf = (i: number, round: number, { style, first, way = "mix" }: Pick<Brand, "style" | "first"> & Partial<Pick<Brand, "way">> = { style: "natural", first: 0 }): Choice => ({
  color: (first + i + round * 4) % STYLES[style].colors.length, font: (i + round * 2) % 4, mark: at(MARKS, i + round * 3)[0], layout: at(LAYOUTS, i + round), ...artOf(i + round * 4, style, way),
});
export const START: Brand = { name: "", sells: "candles", style: "natural", first: 0, round: 0, pick: 0, way: "mix", ...choiceOf(0, 0), pack: "box", set: true, scene: null, quantity: null, ready: null, step: "idea" };
/** A start nobody planned: any other style, in any of its colours. */
export function surprise(brand: Brand, random: () => number = Math.random): Partial<Brand> {
  const pick = <T,>(list: readonly T[]): T => list[Math.floor(random() * list.length)] as T;
  const style = pick((Object.keys(STYLES) as Brand["style"][]).filter((s) => s !== brand.style));
  const first = pick(STYLES[style].colors.map((_, i) => i));
  return { style, first, round: 0, pick: 0, way: "mix", ...choiceOf(0, 0, { style, first }), art: pick(FIRST[style]), twist: pick([0, 1, 2, 3]), font: pick([0, 1, 2, 3]), ready: null };
}

export interface Look {
  name: string;
  caption: string;
  sells: Brand["sells"];
  mark: Brand["mark"];
  layout: Brand["layout"];
  base: string;
  ink: string;
  accent: string;
  /** Two more colours, for prints only. */
  pops: readonly [string, string];
  art: Art;
  twist: number;
  stage: string;
  face: string;
  pattern: Pattern["kind"];
  foil: boolean;
  mood: Mood;
}
export function lookOf(brand: Brand, choice: Choice = brand): Look {
  const style = STYLES[brand.style];
  const [base, ink, accent, stage] = at(style.colors, choice.color);
  const arabic = isArabic(nameOf(brand));
  const sells = SELLS[brand.sells];
  return {
    name: nameOf(brand), caption: arabic ? sells.arabic : sells.latin.toUpperCase(), sells: brand.sells, mark: choice.mark, layout: choice.layout, base, ink, accent, stage, art: choice.art, twist: choice.twist, pops: at(POPS[brand.style], choice.color),
    face: at(facesOf(brand), choice.font), pattern: at(style.patterns, choice.color), mood: style.mood, foil: style.foil === true && luminance(ink) > luminance(base),
  };
}

let pen: CanvasRenderingContext2D | null | undefined;
/** The largest text that fits a width, both as parts of a side's short edge. */
function fitted(text: string, face: string, width: number, most: number, change: Partial<TextLayer>): TextLayer {
  pen ??= document.createElement("canvas").getContext("2d");
  const layer = textLayer(text, { font: face, size: most, bold: true, ...change });
  const { w } = textBox(pen, layer, 1000);
  return { ...layer, size: w > 0 ? Math.min(most, (most * width * 1000) / w) : most };
}
function captioned({ caption }: Look, width: number, most: number, change: Partial<TextLayer>): TextLayer {
  const arabic = isArabic(caption);
  return fitted(caption, arabic ? "tajawal" : "montserrat", width, most, { bold: false, spacing: arabic ? 0 : 0.18, ...change });
}

interface Place { k: number; x?: number; y?: number; tall?: number }
/** Lays parts under each other around `y`; heights are parts of the short edge. */
function stacked(parts: [Layer, number][], gap: number, y: number, tall: number): Layer[] {
  let top = -(parts.reduce((n, [, h]) => n + h, 0) + gap * (parts.length - 1)) / 2;
  return parts.map(([layer, h]) => {
    const placed = { ...layer, y: y + (top + h / 2) / tall };
    top += h + gap;
    return placed;
  });
}
/** The logo in a box of `k` around x, y. `on` is the colour under it. */
export function logoLayers(look: Look, ink: string, on: string, { k, x = 0.5, y = 0.5, tall = 1 }: Place): Layer[] {
  const { name, face, mark } = look;
  const color = ink;
  const word = (width: number, most: number): [Layer, number] => {
    const l = fitted(name, face, width, most, { x, color });
    return [l, l.size * 1.02];
  };
  const caption = (width: number): [Layer, number] => {
    const l = captioned(look, width, k * 0.075, { x, color });
    return [l, l.size * 1.1];
  };
  const icon = (size: number): [Layer, number] => [pathLayer(iconOf(look.sells), { x, color, w: size, h: size }), size];
  const rule: [Layer, number] = [shapeLayer("rect", { x, color, w: k * 0.16, h: k * 0.008 }), k * 0.008];
  switch (mark) {
    case "word":
      return stacked([word(k, k * 0.46), rule, caption(k * 0.62)], k * 0.06, y, tall);
    case "icon":
      return stacked([icon(k * 0.24), word(k * 0.94, k * 0.36), caption(k * 0.6)], k * 0.045, y, tall);
    case "seal":
      return [
        shapeLayer("circle", { x, y, color: on, w: k * 1.02, h: k * 1.02, stroke: { color: ink, width: k * 0.012 } }),
        shapeLayer("circle", { x, y, color: on, w: k * 0.94, h: k * 0.94, stroke: { color: ink, width: k * 0.005 } }),
        ...stacked([icon(k * 0.15), word(k * 0.68, k * 0.3), caption(k * 0.5)], k * 0.035, y, tall),
      ];
    case "letter": {
      const l = fitted(Array.from(name)[0] ?? "", face, k * 0.62, k * 0.6, { x, color });
      return stacked([[l, l.size], rule, word(k * 0.62, k * 0.16), caption(k * 0.5)], k * 0.04, y, tall);
    }
    case "tag": {
      const l = fitted(name, face, k * 0.8, k * 0.32, { x, color: on });
      const h = l.size * 1.35;
      const [label, under] = stacked([[shapeLayer("rect", { x, color, w: k, h }), h], caption(k * 0.62)], k * 0.055, y, tall);
      return label && under ? [label, { ...l, y: label.y }, under] : [];
    }
  }
}

/** Light letters of the luxe style are foil, on the packaging and in a request. */
const foiled = (layers: Layer[], look: Look): Layer[] => (look.foil ? layers.map((l) => (l.type !== "image" && l.color === look.ink ? { ...l, finish: "foil_gold" as const } : l)) : layers);

/** On plastic there is no paper colour: the logo alone, in the brand colour that shows on a drink. */
function inkOnly(look: Look, dark: boolean): Look {
  const base = dark ? "#17181a" : "#ffffff";
  const [a, b] = [look.base, look.ink].sort((x, y) => luminance(x) - luminance(y)) as [string, string];
  return { ...look, layout: "classic", foil: false, base, ink: readable(dark ? b : a, dark ? base : "#e2bf97", 4) };
}

/** The sides around a pack, in the order the art runs over them. */
const ROUND: Side[] = ["front", "right", "back", "left"];
/** The name over and over: rows of it, or its letters as large as they go. */
function lettered(look: Look, face: Face, version: number, glass: boolean): Layer[] {
  const short = Math.min(face.w, face.h);
  const tall = face.h / short;
  const { ink, pops: [pop, pop2], base } = look;
  const tone = glass ? ink : mix(base, ink, 0.3);
  const layers: Layer[] = [];
  if (version === 1) {
    // Two letters, cut by the edges.
    const all = Array.from(look.name).filter((c) => c.trim());
    const one = fitted(all[0] ?? "", look.face, 1.5, 1.7, { color: tone, x: 0.5 - (0.3 * face.view) / face.w, y: 0.2 / tall, rotation: -12 });
    return [one, { ...fitted(all.at(-1) ?? "", look.face, 1.3, 1.5, { color: glass ? ink : pop, x: 0.5 + (0.36 * face.view) / face.w, y: 1 - 0.16 / tall, rotation: 10 }) }];
  }
  const size = (version === 2 ? 0.2 : version === 3 ? 0.12 : 0.16) / (short || 1);
  const sample = fitted(look.name, look.face, 9, size, {});
  const wide = Math.max(size * 1.1, textBox(pen ?? null, sample, 1000).w / 1000) + size * 0.55;
  const lean = version === 2 ? -24 : 0;
  const step = size * (version === 3 ? 1.9 : 1.32);
  const across = Math.min(8, Math.ceil(face.w / short / wide) + 2);
  const rows = Math.min(14, Math.ceil(tall / step) + 2);
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < across; c++) {
      const [x, y] = [(c - (across - 1) / 2 + (r % 2 ? 0.5 : 0)) * wide, (r - (rows - 1) / 2) * step];
      const spot = { x: 0.5 + (x * short) / face.w, y: 0.5 + y / tall };
      if (spot.x < -0.4 || spot.x > 1.4 || spot.y < -0.2 || spot.y > 1.2) continue;
      const color = glass ? ink : [ink, pop, tone, pop2][r % 4] ?? ink;
      layers.push(version === 3 && (r + c) % 2 ? pathLayer(iconOf(look.sells), { ...spot, color, w: size * 1.1, h: size * 1.1 }) : { ...sample, ...spot, id: textLayer("").id, color, rotation: lean });
    }
  return layers;
}
/** The look with its art: around the corners, under the logo, on every side. */
function printed(brand: Look, look: Look, code: PackCode): Doc {
  const pack = PACKS[code];
  const glass = pack.glass === true;
  const [art, twist] = (glass ? CLEAR[look.art] ?? ["toss", 0] : [look.art, look.twist]) as [Exclude<Art, "plain">, number];
  const doc: Doc = { ...newDoc(pack.product), size: sizeOf(pack), structure: pack.structure };
  const { base, ink } = look;
  const [pop, pop2] = brand.pops;
  // Clear plastic is printed in one colour, so the drink stays the picture.
  const tones = glass ? { base, ink, accent: ink, pop: ink, pop2: ink } : { base, ink, accent: look.accent, pop, pop2 };
  const main = mainSide(pack.product);
  const front = sideSize(doc, main);
  const unit = Math.min(front.w, front.h);
  const all = sidesOf(doc);
  const ringed = ROUND.filter((s) => all.includes(s));
  const around = main === "wrap" ? front.w / unit : ringed.length === 4 ? ringed.reduce((n, s) => n + sideSize(doc, s).w, 0) / unit : 0;
  const sides: Record<string, SideArt> = {};
  let x0 = 0;
  for (const side of [...ringed, ...all.filter((s) => !ringed.includes(s))]) {
    const size = sideSize(doc, side);
    const [w, h] = [size.w / unit, size.h / unit];
    const runs = side === "wrap" || (around > 0 && ringed.includes(side));
    const logo = side === main || side === "back" || (side === "top" && Math.min(w, h) > 0.55);
    const face: Face = { x0: runs ? x0 : 0, w, h, around: runs ? around : 0, under: side === "top" || side === "bottom" ? 0 : pack.lid ?? 0, foot: pack.foot ?? 0, view: side === "wrap" ? Math.min(w, pack.slim ? 0.42 : 0.86) : Math.min(w, 1.5), logo: logo && code !== "wrap" };
    if (runs) x0 += w;
    const sheet = { background: base, pattern: null, layers: [] as Layer[] };
    sides[side] = sheet;
    if (side === "bottom") continue;
    const { layers, seat } = artwork(art, twist, face, tones, look.sells);
    if (art === "letters") layers.unshift(...lettered(look, face, twist, glass));
    if (face.logo) {
      const short = Math.min(w, h);
      const tall = h / short;
      const spot = { x: (seat.x - face.x0) / w, y: seat.y / h };
      const k = seat.k / short;
      if (art === "letters" && !glass) {
        const [bw, bh] = [k * 0.92, k * 0.78];
        layers.push(shapeLayer("rect", { ...spot, color: base, w: bw, h: bh, stroke: { color: ink, width: 0.012 } }), ...logoLayers({ ...look, mark: look.mark === "seal" ? "icon" : look.mark }, ink, base, { ...spot, k: k * 0.66, tall }));
      } else if (!(art === "letters" && glass)) layers.push(...logoLayers(side === main ? look : { ...look, mark: "icon" }, seat.ink, seat.on, { ...spot, k: k * (side === main ? 1 : 0.8), tall }));

    }
    // Foil goes on last: only what nothing else covers can be foil.
    const last = layers.findLastIndex((l) => l.type !== "image" && (l.type === "path" && l.stroke ? l.stroke.color : l.color) !== look.ink);
    sheet.layers = [...layers.slice(0, last + 1), ...foiled(layers.slice(last + 1), look)];
  }
  return { ...doc, sides };
}

/** The look on a kind of packaging, as a design Studio opens and changes like any other. */
export function packaging(brand: Look, code: PackCode): Doc {
  const pack = PACKS[code];
  const seen = pack.glass ? inkOnly(brand, pack.dark === true) : brand;
  // Over a drink of any colour, white is what reads.
  const look = pack.slim ? { ...seen, ink: "#ffffff", accent: "#ffffff" } : seen;
  if (look.art !== "plain") return printed(brand, look, code);
  const doc: Doc = { ...newDoc(pack.product), size: sizeOf(pack), structure: pack.structure };
  const { base, ink, accent } = look;
  // A cup shows a quarter of its print at once, and a sheet is folded: both want the logo in the middle.
  const layout = look.layout !== "classic" && (code === "sandwich" || (pack.product === "paper_cup" && look.layout === "label")) ? "tonal" : look.layout;
  const lid = pack.lid ?? 0;
  const main = mainSide(pack.product);
  const tone = mix(base, ink, 0.13);
  const quiet = { ...look, mark: "word" as const };
  const sides: Record<string, SideArt> = {};
  for (const side of sidesOf(doc)) {
    const { w, h } = sideSize(doc, side);
    const short = Math.min(w, h);
    const tall = h / short;
    // Only a quarter of a cup is seen at once.
    const wide = side === "wrap" ? 1 : w / short;
    // Below the lid, so its edge never cuts a word.
    const under = side === "top" || side === "bottom" ? 0 : lid;
    const free = 1 - under - (side === "top" || side === "bottom" ? 0 : pack.foot ?? 0);
    const middle = under + free / 2;
    const art: SideArt = { background: base, pattern: null, layers: [] };
    const pattern = { kind: look.pattern, color: tone, scale: Math.min(1, Math.max(0.05, 15 / short)) };
    if (layout === "tonal" || layout === "label") art.pattern = pattern;
    const layers: Layer[] = [];
    if (code === "wrap") {
      // Printed all over, like a bakery's paper.
      art.pattern = null;
      for (let row = 0; row < 4; row++)
        for (let col = 0; col < 5; col++) {
          const spot = { x: (col + (row % 2 ? 0.75 : 0.25)) / 5, y: (row + 0.5) / 4, rotation: -18 };
          layers.push((row + col) % 2 ? pathLayer(iconOf(look.sells), { ...spot, color: ink, w: 0.1, h: 0.1 }) : fitted(look.name, look.face, 0.24, 0.13, { ...spot, color: ink }));
        }
    } else if (side === main) {
      const room = Math.min(wide, pack.slim ? 0.5 : pack.glass ? 0.86 : 1.35);
      if (layout === "cropped") {
        const up = tall > 1.3;
        const film = pack.product === "pouch";
        const name = fitted(look.name, look.face, up ? tall * (film ? 0.78 : 0.9) : wide * (side === "wrap" ? 0.74 : 0.94), (up ? 0.7 : 0.62) * free, { color: ink, y: film ? 0.56 : middle });
        layers.push(
          up ? { ...name, rotation: -90, x: 0.44 } : { ...name, y: 1 - (name.size * 0.66) / tall },
          ...(up
            ? [{ ...captioned(look, tall * 0.5, 0.06, { color: ink }), rotation: -90, x: 0.86 }]
            : under ? [] : stacked([[pathLayer(iconOf(look.sells), { color: ink, w: 0.12, h: 0.12 }), 0.12], [captioned(look, 0.6, 0.05, { color: ink }), 0.05]], 0.03, 0.17, tall)),
        );
      } else if (layout === "label") {
        // A label hanging from the top edge.
        const height = under ? tall * free * 0.82 : Math.min(tall * 0.66, 0.84);
        const width = Math.min(room * 0.76, 0.92);
        layers.push(shapeLayer("rect", { color: ink, w: width, h: height, y: under ? middle : height / 2 / tall }), ...logoLayers(look, base, ink, { k: Math.min(width * 0.8, height * 0.9), y: under ? middle : (height * 0.53) / tall, tall }));
      } else {
        layers.push(...logoLayers(look, ink, base, { k: layout === "tonal" ? 0.7 * Math.min(room, 1.1) * free : 0.78 * Math.min(room, 1.2) * free, y: middle - 0.01, tall }));
      }
    } else if (side === "back") {
      layers.push(...logoLayers({ ...look, mark: "icon" }, ink, base, { k: 0.5 * free, y: middle, tall }));
    } else if (side !== "bottom") {
      if (layout === "cropped" && (side === "left" || side === "right")) art.background = accent;
      const on = luminance(art.background ?? base) > 0.35 === luminance(ink) > 0.35 ? (luminance(ink) > 0.35 ? mix(base, "#000000", 0.4) : "#ffffff") : ink;
      if (tall > 1.3) layers.push({ ...fitted(look.name, look.face, tall * 0.6, 0.3, { color: on }), rotation: -90 });
      else layers.push(...(short < 60 && side !== "top" ? [fitted(look.name, look.face, Math.min(wide * 0.6, 1.6), 0.5 * free, { color: on, y: middle })] : logoLayers(quiet, on, art.background ?? base, { k: side === "top" ? 0.42 : 0.5 * free, y: middle, tall })));
    }
    art.layers = foiled(layers, look);
    sides[side] = art;
  }
  return { ...doc, sides };
}

/** On white, the darker of the two brand colours stays readable. */
const onWhite = ({ base, ink }: Look) => (luminance(base) < luminance(ink) ? base : ink);

export function drawMark(ctx: CanvasRenderingContext2D, w: number, h: number, look: Look, white = false): void {
  const under = white ? "#ffffff" : look.base;
  ctx.fillStyle = under;
  ctx.fillRect(0, 0, w, h);
  for (const l of logoLayers(look, white ? onWhite(look) : look.ink, under, { k: 0.78, tall: h / Math.min(w, h) })) drawLayer(ctx, l, w, h, NO_IMAGES);
}

export const png = (canvas: HTMLCanvasElement, name: string) =>
  new Promise<File>((resolve, reject) => {
    canvas.toBlob((b) => { if (b) resolve(new File([b], name, { type: "image/png" })); else reject(new Error("canvas export failed")); }, "image/png");
  });
export function sheet(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("no canvas");
  return [canvas, ctx];
}

/** The logo alone on a transparent ground, for the brand kit. */
export async function logoFile(look: Look): Promise<File> {
  const layers = logoLayers(look, onWhite(look), "#ffffff", { k: 0.9 });
  await loadFonts([{ ...newDoc("product_box"), sides: { front: { background: null, pattern: null, layers } } }]);
  const [canvas, ctx] = sheet(1200, 1200);
  for (const l of layers) drawLayer(ctx, l, 1200, 1200, NO_IMAGES);
  return png(canvas, "brand-logo.png");
}

/** The packaging standing in its light. */
export function drawPack(ctx: CanvasRenderingContext2D, w: number, h: number, look: Look, code: PackCode): void {
  drawGround(ctx, w, h, look.stage);
  const model = modelOf(packaging(look, code), code, 700);
  // As sharp as the canvas, whatever its scale.
  const k = ctx.getTransform().a;
  ctx.save();
  ctx.scale(1 / k, 1 / k);
  model.draw(ctx, w * k, h * k, ...PACKS[code].angle);
  ctx.restore();
  model.dispose();
}

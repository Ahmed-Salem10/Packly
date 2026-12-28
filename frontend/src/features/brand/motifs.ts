import type { Brand } from "./draft";
import { iconOf } from "./icons";

/** Small drawings in a 100 by 100 box, one colour each: what a print is scattered with. */
const n = (v: number, fine = 1e4) => String(Math.round(v * fine) / fine);
const K = 0.5523;
/** A circle; `-1` runs the other way round, which cuts a hole. */
export function ring(x: number, y: number, r: number, way = 1, ry = r): string {
  const k = K * r * way;
  const h = r * way;
  return `M${n(x - h)} ${n(y)}C${n(x - h)} ${n(y - K * ry)} ${n(x - k)} ${n(y - ry)} ${n(x)} ${n(y - ry)}C${n(x + k)} ${n(y - ry)} ${n(x + h)} ${n(y - K * ry)} ${n(x + h)} ${n(y)}C${n(x + h)} ${n(y + K * ry)} ${n(x + k)} ${n(y + ry)} ${n(x)} ${n(y + ry)}C${n(x - k)} ${n(y + ry)} ${n(x - h)} ${n(y + K * ry)} ${n(x - h)} ${n(y)}Z`;
}
export const poly = (points: readonly (readonly [number, number])[]) => `M${points.map(([x, y]) => `${n(x)} ${n(y)}`).join("L")}Z`;
/** The same outline moved through `to`. All its commands are absolute, so its numbers are pairs. */
export function moved(d: string, to: (x: number, y: number) => [number, number], fine = 1e4): string {
  let x: number | null = null;
  let out = "";
  for (const [token] of d.matchAll(/[MLCQZ]|-?(?:\d+\.?\d*|\.\d+)/g)) {
    if (/[A-Z]/.test(token)) out += token;
    else if (x === null) x = Number(token);
    else {
      const [a, b] = to(x, Number(token));
      out += `${/[MLCQ]$/.test(out) ? "" : " "}${n(a, fine)} ${n(b, fine)}`;
      x = null;
    }
  }
  return out;
}
export const turned = (d: string, degrees: number, scale = 1, dx = 0, dy = 0) => {
  const [c, s] = [Math.cos((degrees * Math.PI) / 180) * scale, Math.sin((degrees * Math.PI) / 180) * scale];
  return moved(d, (x, y) => [50 + (x - 50) * c - (y - 50) * s + dx, 50 + (x - 50) * s + (y - 50) * c + dy]);
};
const around = (d: string, count: number, from = 0) => Array.from({ length: count }, (_, i) => turned(d, from + (i * 360) / count)).join("");

const LEAF = "M50 100Q4 58 50 0Q96 58 50 100Z";
const PETAL = "M50 50C24 34 30 2 50 2C70 2 76 34 50 50Z";
const wedge = (i: number) => {
  const p = (a: number, r: number): [number, number] => [50 + Math.cos(a) * r, 50 + Math.sin(a) * r];
  const [a, b] = [(i * Math.PI) / 4 + 0.1, ((i + 1) * Math.PI) / 4 - 0.1];
  return poly([p((a + b) / 2, 7), p(a, 34), p((a + b) / 2, 38), p(b, 34)]);
};
/** Leaves in pairs up a stem. */
function sprig(pairs: number, fat = 0.3): string {
  let d = poly([[48.8, 100], [49.4, 14], [50.6, 14], [51.2, 100]]) + turned(LEAF, 0, fat, 0, -34);
  for (let i = 0; i < pairs; i++) {
    const y = 40 - (i * 62) / pairs;
    for (const side of [-1, 1]) d += turned(LEAF, side * 52, fat, side * fat * 40, y - fat * 31);
  }
  return d;
}
export const M = {
  leaf: LEAF,
  sprig: sprig(4),
  branch: sprig(6, 0.22),
  fern: sprig(8, 0.17),
  daisy: around(PETAL, 8),
  petals: around(PETAL, 5),
  tulip: "M50 60C22 60 18 30 22 8L38 24L50 4L62 24L78 8C82 30 78 60 50 60Z" + poly([[48.6, 60], [51.4, 60], [51.4, 100], [48.6, 100]]) + turned(LEAF, -38, 0.36, -13, 26) + turned(LEAF, 38, 0.36, 13, 26),
  sparkle: "M50 0Q54 46 100 50Q54 54 50 100Q46 54 0 50Q46 46 50 0Z",
  star: poly(Array.from({ length: 10 }, (_, i) => { const [a, r] = [(i * Math.PI) / 5 - Math.PI / 2, i % 2 ? 21 : 50]; return [50 + Math.cos(a) * r, 52 + Math.sin(a) * r] as const; })),
  moon: "M62 4C20 4 4 40 12 66C22 96 62 104 88 78C56 84 34 52 62 4Z",
  heart: "M50 94C10 62 0 42 6 24C14 4 40 4 50 26C60 4 86 4 94 24C100 42 90 62 50 94Z",
  drop: "M50 2C70 36 88 52 88 70C88 88 70 98 50 98C30 98 12 88 12 70C12 52 30 36 50 2Z",
  bean: "M46 4C10 10 8 90 44 96C30 66 62 40 46 4ZM56 4C92 12 92 88 54 96C46 66 76 40 56 4Z",
  citrus: ring(50, 50, 49) + ring(50, 50, 42, -1) + Array.from({ length: 8 }, (_, i) => wedge(i)).join(""),
  olive: ring(50, 56, 32, 1, 40) + ring(50, 42, 9, -1) + turned(LEAF, 60, 0.4, 22, -40),
  cookie: ring(50, 50, 48) + ring(34, 34, 8, -1) + ring(64, 30, 6, -1) + ring(70, 60, 9, -1) + ring(40, 68, 7, -1) + ring(50, 48, 4, -1),
  cherry: ring(26, 74, 22) + ring(72, 78, 20) + "M26 54C30 30 44 14 66 6L68 10C50 20 38 34 31 54ZM70 60C70 40 68 24 63 9L67 7C74 24 76 40 75 60Z" + turned(LEAF, 70, 0.34, 34, -34),
  wheat: sprig(5, 0.2) + turned(LEAF, 0, 0.2, 0, -44),
  bow: "M46 46C30 18 6 16 4 28C2 42 4 58 6 68C14 76 34 66 46 54ZM54 46C70 18 94 16 96 28C98 42 96 58 94 68C86 76 66 66 54 54ZM44 56L26 96L38 92L50 62L62 92L74 96L56 56Z" + ring(50, 50, 8),
  candy: ring(50, 50, 24) + "M30 42L4 28L10 50L4 72L30 58ZM70 42L96 28L90 50L96 72L70 58Z",
  bolt: poly([[60, 0], [16, 56], [46, 56], [36, 100], [84, 40], [54, 40]]),
  bone: ring(18, 38, 14) + ring(18, 62, 14) + ring(82, 38, 14) + ring(82, 62, 14) + poly([[18, 40], [82, 40], [82, 60], [18, 60]]),
  chili: "M70 18C92 40 74 92 10 96C44 78 42 40 52 22C56 14 64 12 70 18ZM60 14C60 6 66 2 74 2L76 8C70 8 68 10 68 16Z",
  dot: ring(50, 50, 40),
  hoop: ring(50, 50, 46) + ring(50, 50, 30, -1),
  /** A Ramadan lantern, hung by its ring. */
  lantern: ring(50, 7, 6) + ring(50, 7, 3.4, -1) + "M50 12C62 14 70 22 72 32L28 32C30 22 38 14 50 12Z" + poly([[24, 34], [76, 34], [76, 39], [24, 39]]) + poly([[30, 41], [45, 41], [43, 78], [36, 78]]) + poly([[47, 41], [53, 41], [53, 78], [47, 78]]) + poly([[55, 41], [70, 41], [64, 78], [57, 78]]) + poly([[32, 80], [68, 80], [72, 88], [28, 88]]) + poly([[38, 90], [62, 90], [58, 98], [42, 98]]),
  pine: [0, 1, 2, 3, 4].map((i) => poly([[50, 2 + i * 17], [50 + 13 + i * 7.5, 21 + i * 17], [50, 15 + i * 17], [50 - 13 - i * 7.5, 21 + i * 17]])).join("") + poly([[48, 84], [52, 84], [52, 100], [48, 100]]),
  tri: poly([[50, 8], [96, 90], [4, 90]]),
  plus: poly([[38, 4], [62, 4], [62, 38], [96, 38], [96, 62], [62, 62], [62, 96], [38, 96], [38, 62], [4, 62], [4, 38], [38, 38]]),
  half: "M4 50C4 24 24 4 50 4C76 4 96 24 96 50Z",
  squiggle: "M2 58C12 24 26 24 34 46C42 68 48 68 56 46C66 20 84 20 98 52L90 58C80 36 72 36 64 54C54 80 38 80 28 56C22 42 18 46 12 64Z",
  lotus: "M50 96C36 74 36 34 50 4C64 34 64 74 50 96ZM44 96C20 84 14 52 24 24C36 44 38 72 44 96ZM56 96C80 84 86 52 76 24C64 44 62 72 56 96ZM38 96C14 94 0 74 2 50C20 58 32 76 38 96ZM62 96C86 94 100 74 98 50C80 58 68 76 62 96Z",
  /** Two squares turned on each other: the heart of a khayameya. */
  eight: poly(Array.from({ length: 16 }, (_, i) => { const [a, r] = [(i * Math.PI) / 8, i % 2 ? 38.3 : 50]; return [50 + Math.cos(a) * r, 50 + Math.sin(a) * r] as const; })),
} as const;
export type Motif = keyof typeof M;

const WITH: Record<Brand["sells"], [Motif, Motif, Motif]> = {
  sandwiches: ["leaf", "olive", "wheat"], burger: ["star", "leaf", "olive"], pizza: ["olive", "leaf", "chili"], bakery: ["wheat", "heart", "cookie"], cakes: ["cherry", "heart", "star"], sweets: ["candy", "heart", "cookie"],
  coffee: ["bean", "sprig", "sparkle"], juice: ["citrus", "leaf", "drop"], restaurant: ["chili", "leaf", "olive"], snacks: ["star", "drop", "leaf"], dairy: ["drop", "daisy", "heart"], cleaning: ["drop", "sparkle", "leaf"], pharmacy: ["plus", "leaf", "drop"], optics: ["hoop", "sparkle", "dot"], produce: ["leaf", "citrus", "cherry"], spices: ["chili", "sprig", "star"], tea: ["sprig", "leaf", "daisy"],
  care: ["drop", "sprig", "sparkle"], perfume: ["daisy", "sparkle", "drop"], makeup: ["heart", "sparkle", "petals"], soap: ["drop", "daisy", "leaf"], clothes: ["star", "sparkle", "heart"], shoes: ["bolt", "star", "hoop"], bags: ["bow", "sparkle", "heart"], jewelry: ["sparkle", "moon", "star"],
  candles: ["moon", "sprig", "sparkle"], gifts: ["bow", "star", "heart"], flowers: ["tulip", "petals", "leaf"], home: ["sprig", "half", "moon"], kids: ["star", "moon", "heart"], pets: ["bone", "heart", "star"], books: ["star", "sprig", "moon"], tech: ["bolt", "plus", "hoop"], store: ["star", "heart", "bolt"],
};
/** What the trade is known by first, then what goes with it. */
export const motifsOf = (sells: Brand["sells"]): string[] => [iconOf(sells), ...WITH[sells].map((m) => M[m])];

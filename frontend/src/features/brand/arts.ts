import type { Layer } from "../designs/model";
import { pathLayer } from "../designs/model";
import type { Brand } from "./draft";
import { iconOf } from "./icons";
import { TURN, scatter } from "./kit";
import { M, motifsOf, moved, poly, ring } from "./motifs";
import { mix } from "./world";

/**
 * Printed art: what covers a pack besides the logo. Everything is measured in
 * the short edge of the pack's main side, and runs on around its corners, so a
 * wave that leaves the front goes on along the side.
 */
export type Art = Brand["art"];
type Point = readonly [number, number];
export interface Face {
  /** How far around the pack this side starts. */
  x0: number;
  w: number;
  h: number;
  /** All the way round; 0 where the art does not meet itself. */
  around: number;
  /** The part under a lid. */
  under: number;
  /** The part at the foot the logo stays clear of. */
  foot: number;
  /** The width seen at once. */
  view: number;
  /** Whether the logo goes here. */
  logo: boolean;
}
export interface Tones { base: string; ink: string; accent: string; pop: string; pop2: string }
/** Where the logo goes, and what is under it there. */
export interface Seat { x: number; y: number; k: number; ink: string; on: string }
type Plate = "none" | "oval" | "circle" | "box" | "arch" | "badge" | "band";

class Painter {
  private fills = new Map<string, { z: number; color: string; line: number; d: string[] }>();
  constructor(readonly face: Face, readonly t: Tones, readonly sells: Brand["sells"], private seat: Seat & { w: number; h: number }) {}
  /** The box the outlines are measured in: all of the side, or as much as one layer may span. */
  private get box(): [number, number] {
    const { w, h } = this.face;
    const most = Math.min(w, h) * 6;
    return [Math.min(w, most), Math.min(h, most)];
  }
  private at = (x: number, y: number): [number, number] => [50 + ((x - this.face.x0 - this.face.w / 2) / this.box[0]) * 100, 50 + ((y - this.face.h / 2) / this.box[1]) * 100];
  /** An outline in the pack's own measure. `line`: drawn, not filled. */
  add(color: string, d: string, z = 0, line = 0): void {
    if (!d) return;
    const key = `${z}${color}${line}`;
    const bucket = this.fills.get(key) ?? { z, color, line, d: [] };
    bucket.d.push(moved(d, this.at, 100));
    this.fills.set(key, bucket);
  }
  /** One small drawing, `s` across. Skipped where it cannot be seen. */
  put(color: string, d: string, x: number, y: number, s: number, turn = 0, z = 0): void {
    const { x0, w, h, around } = this.face;
    const [c, n] = [(Math.cos(turn) * s) / 100, (Math.sin(turn) * s) / 100];
    for (const by of around ? [-around, 0, around] : [0]) {
      const px = x + by;
      if (px + s < x0 || px - s > x0 + w || y + s < 0 || y - s > h) continue;
      this.add(color, moved(d, (a, b) => [px + (a - 50) * c - (b - 50) * n, y + (a - 50) * n + (b - 50) * c]), z);
    }
  }
  /** Whether something this big would touch the logo. */
  near(x: number, y: number, r: number): boolean {
    if (!this.face.logo) return false;
    const { around } = this.face;
    const s = this.seat;
    return (around ? [-around, 0, around] : [0]).some((by) => ((x + by - s.x) / (s.w / 2 + r)) ** 2 + ((y - s.y) / (s.h / 2 + r)) ** 2 < 1);
  }
  layers(): Layer[] {
    const { w, h } = this.face;
    const short = Math.min(w, h);
    const [bw, bh] = this.box;
    const out: Layer[] = [];
    for (const { color, line, d } of [...this.fills.values()].sort((a, b) => a.z - b.z || Number(a.color === this.t.ink) - Number(b.color === this.t.ink))) {
      // One layer holds so much of an outline.
      let text = "";
      const flush = () => {
        if (text) out.push(pathLayer(text, { color: line ? null : color, w: bw / short, h: bh / short, ...(line ? { stroke: { color, width: Math.min(0.3, line / short) } } : {}) }));
        text = "";
      };
      for (const part of d) {
        if (text.length + part.length > 55_000) flush();
        text += part;
      }
      flush();
    }
    return out;
  }
}

const f3 = (v: number) => String(Math.round(v * 1e4) / 1e4);
const box = (x: number, y: number, w: number, h: number) => poly([[x, y], [x + w, y], [x + w, y + h], [x, y + h]]);
/** A smooth closed line through the points. */
function smooth(p: Point[]): string {
  const at = (i: number) => p[(i + p.length) % p.length] ?? [0, 0];
  let d = `M${at(0).map(f3).join(" ")}`;
  p.forEach((_, i) => {
    const [a, b, c, e] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    d += `C${[b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6, c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6, c[0], c[1]].map(f3).join(" ")}`;
  });
  return `${d}Z`;
}
const blob = (x: number, y: number, r: number, next: () => number, wild = 0.35, count = 9) =>
  smooth(Array.from({ length: count }, (_, i) => { const a = (i / count) * TURN; const s = r * (1 - wild / 2 + next() * wild); return [x + Math.cos(a) * s, y + Math.sin(a) * s]; }));
/** Between two heights that change along the pack. */
function flow({ x0, w }: Face, top: (x: number) => number, low: (x: number) => number): string {
  const count = Math.ceil(w / 0.045) + 2;
  const xs = Array.from({ length: count + 1 }, (_, i) => x0 - 0.03 + (i / count) * (w + 0.06));
  return poly([...xs.map((x): Point => [x, top(x)]), ...xs.reverse().map((x): Point => [x, low(x)])]);
}
/** On from the start of an arc to its end, as curves. */
function arc(x: number, y: number, r: number, a: number, b: number): string {
  const count = Math.max(1, Math.ceil(Math.abs(b - a) / (Math.PI / 2) - 1e-6));
  const step = (b - a) / count;
  const k = (4 / 3) * Math.tan(step / 4) * r;
  let d = "";
  for (let i = 0; i < count; i++) {
    const [p, q] = [a + i * step, a + (i + 1) * step];
    d += `C${[x + Math.cos(p) * r - Math.sin(p) * k, y + Math.sin(p) * r + Math.cos(p) * k, x + Math.cos(q) * r + Math.sin(q) * k, y + Math.sin(q) * r - Math.cos(q) * k, x + Math.cos(q) * r, y + Math.sin(q) * r].map(f3).join(" ")}`;
  }
  return d;
}
const on = (x: number, y: number, r: number, a: number) => `${f3(x + Math.cos(a) * r)} ${f3(y + Math.sin(a) * r)}`;
const sector = (x: number, y: number, r0: number, r1: number, a: number, b: number) =>
  `M${on(x, y, r1, a)}${arc(x, y, r1, a, b)}L${on(x, y, r0, b)}${r0 > 0 ? arc(x, y, r0, b, a) : ""}Z`;
const arch = (x: number, y: number, w: number, h: number) => {
  const [r, top] = [w / 2, y - h + w / 2];
  return `M${f3(x - r)} ${f3(y)}L${f3(x - r)} ${f3(top)}${arc(x, top, r, Math.PI, TURN)}L${f3(x + r)} ${f3(y)}Z`;
};
/** A wave length that closes on itself around the pack. */
const wave = ({ around }: Face, length: number) => (around ? around / Math.max(1, Math.round(around / length)) : length);
const steps = ({ around }: Face, size: number) => (around ? around / Math.max(2, 2 * Math.round(around / size / 2)) : size);

/** Places spread evenly but not in rows, the same on every side of a pack. */
function spread({ x0, w, h, around }: Face, gap: number, seed: number): { x: number; y: number; i: number; r: () => number }[] {
  const next = scatter(seed);
  const [from, wide] = around ? [0, around] : [x0 - gap, w + 2 * gap];
  const size = around ? wide / Math.max(1, Math.round(wide / gap)) : gap;
  const spots = [];
  let i = 0;
  for (let row = -1; row * gap * 0.87 < h + gap; row++)
    for (let col = 0; col < Math.round(wide / size); col++)
      spots.push({ x: from + (col + 0.5 + (row % 2 ? 0.5 : 0) + (next() - 0.5) * 0.34) * size, y: (row + 0.5 + (next() - 0.5) * 0.34) * gap * 0.87, i: i++, r: next });
  return spots;
}

/** A line that does not close, through the points. */
function curve(p: Point[]): string {
  const at = (i: number) => p[Math.min(p.length - 1, Math.max(0, i))] ?? [0, 0];
  let d = `M${at(0).map(f3).join(" ")}`;
  for (let i = 0; i < p.length - 1; i++) {
    const [a, b, c, e] = [at(i - 1), at(i), at(i + 1), at(i + 2)];
    d += `C${[b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6, c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6, c[0], c[1]].map(f3).join(" ")}`;
  }
  return d;
}
/** Draws something `r` wide at every place it is seen from this side. */
function seen({ x0, w, around }: Face, x: number, r: number, draw: (x: number) => void): void {
  for (const by of around ? [-around, 0, around] : [0]) if (x + by + r > x0 && x + by - r < x0 + w) draw(x + by);
}
/** A leaf from its stem to its tip. */
const blade = (x: number, y: number, long: number, turn: number, fat: number): string => {
  const [c, s] = [Math.cos(turn), Math.sin(turn)];
  const to = (a: number, b: number) => `${f3(x + a * c - b * s)} ${f3(y + a * s + b * c)}`;
  return `M${to(0, 0)}Q${to(long * 0.42, fat)} ${to(long, 0)}Q${to(long * 0.42, -fat)} ${to(0, 0)}Z`;
};
/** A palm's branch: a bending rib, and a long thin blade every little way on both of its sides. */
function frond(x: number, y: number, long: number, turn: number, bend: number, count = 15, fat = 1): string {
  let [a, b, d] = [x, y, ""];
  for (let i = 0; i < count; i++) {
    const k = i / count;
    const on = turn + bend * k;
    const size = long * 0.5 * Math.sin(Math.PI * (0.14 + 0.8 * k)) ** 0.8;
    for (const s of [1, -1]) d += blade(a, b, size, on + s * (1.05 - 0.62 * k), long * 0.032 * fat);
    a += (Math.cos(on) * long) / count;
    b += (Math.sin(on) * long) / count;
  }
  return d + blade(x, y, Math.hypot(a - x, b - y), Math.atan2(b - y, a - x), long * 0.012 + Math.abs(bend) * long * 0.015) + blade(a, b, long * 0.16, turn + bend, long * 0.02);
}
/** Hills and valleys that bend into each other and meet themselves behind the pack. */
function hills(f: Face, seed: number, tight = 1): (x: number, y: number) => number {
  const next = scatter(seed);
  const L = f.around || f.w * 1.2;
  const waves = Array.from({ length: 7 }, (_, i) => {
    const size = tight * (1.1 + i * 0.75);
    return { n: Math.max(1, Math.round((L * size * (0.35 + next() * 0.5)) / 1.9)) * (next() > 0.3 ? 1 : -1), m: size * (1.6 + next() * 1.8), by: next() * TURN, k: 1 / (1 + i * 0.55) };
  });
  const a = (x: number) => (x / L) * TURN;
  return (x, y) => {
    // What bends the lines makes them run like ink in water.
    const bend = 0.9 * Math.sin(a(x) * (waves[0]?.n ?? 1) + y * 2.3) + 0.5 * Math.cos(y * 4.1 - a(x) * (waves[1]?.n ?? 1));
    return waves.reduce((sum, { n, m, by, k }) => sum + k * Math.sin(a(x) * n + y * m + by + bend * 1.3), 0) / 2.4;
  };
}
/** The outlines of where a field is higher than `level`, as smooth closed lines. */
function outlines({ x0, w, h }: Face, field: (x: number, y: number) => number, level: number): string {
  const size = Math.max(0.05, Math.sqrt(w * h) / 26);
  const [cols, rows] = [Math.ceil(w / size) + 4, Math.ceil(h / size) + 4];
  const at = (i: number, j: number): Point => [x0 + (i - 2) * size, (j - 2) * size];
  const grid = Array.from({ length: (cols + 1) * (rows + 1) }, (_, n) => {
    const [i, j] = [n % (cols + 1), Math.floor(n / (cols + 1))];
    // Low all round the outside, so that every line closes.
    return i === 0 || j === 0 || i === cols || j === rows ? -1 : field(...at(i, j)) - level;
  });
  const value = (i: number, j: number) => grid[j * (cols + 1) + i] ?? -1;
  const ends = new Map<string, { to: string; p: Point }>();
  /** Where the line crosses between two corners. */
  const cross = (i: number, j: number, k: number, l: number): { id: string; p: Point } => {
    const [a, b] = [value(i, j), value(k, l)];
    const t = Math.min(0.98, Math.max(0.02, a / (a - b)));
    const [p, q] = [at(i, j), at(k, l)];
    return { id: [i + k, j + l].join(), p: [p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t] };
  };
  for (let j = 0; j < rows; j++) for (let i = 0; i < cols; i++) {
    const corners = [[i, j], [i + 1, j], [i + 1, j + 1], [i, j + 1]] as const;
    const cuts = corners.flatMap(([a, b], n) => {
      const [c, d] = corners[(n + 1) % 4] ?? [a, b];
      const [from, to] = [value(a, b) > 0, value(c, d) > 0];
      return from === to ? [] : [{ ...cross(a, b, c, d), leaves: from }];
    });
    // The higher ground is always on the same hand.
    const [first] = cuts;
    const turned = first && !first.leaves ? [...cuts.slice(1), first] : cuts;
    for (let n = 0; n + 1 < turned.length; n += 2) { const [a, b] = [turned[n], turned[n + 1]]; if (a && b) ends.set(a.id, { to: b.id, p: a.p }); }
  }
  let d = "";
  for (let start = ends.keys().next(); !start.done; start = ends.keys().next()) {
    const points: Point[] = [];
    for (let id = start.value, on = ends.get(id); on; on = ends.get(id)) {
      points.push(on.p);
      ends.delete(id);
      id = on.to;
    }
    if (points.length > 5) d += smooth(points.filter((_, n) => n % 2 === 0));
  }
  return d;
}

/** What each kind draws; `v` is one of its four versions. */
interface Plan {
  /** The logo's part of the height, and what is put under it. */
  seat: (v: number) => { from?: number; to?: number; plate: Plate; dark?: boolean; part?: number };
  paint: (p: Painter, f: Face, t: Tones, v: number) => void;
}
const open = { plate: "none" } as const;
/** Smaller, so that more of the art is seen around it. */
const small = { plate: "none", part: 0.62 } as const;
const upper = { from: 0.09, to: 0.6, plate: "none" } as const;
const pick = <T,>(list: readonly T[], i: number): T => list[((i % list.length) + list.length) % list.length] as T;

const PLANS: Record<Exclude<Art, "plain">, Plan> = {
  waves: {
    seat: (v) => (v === 3 ? { plate: "oval" } : v === 2 ? { from: 0.46, to: 0.88, plate: "none" } : { from: 0.07, to: v === 1 ? 0.48 : 0.56, plate: "none" }),
    paint: (p, f, t, v) => {
      const L = wave(f, v === 3 ? 2.6 : 1.9);
      const s = (x: number, by = 0, a = 1) => Math.sin((x / L) * TURN + by) * 0.13 * a + Math.sin((x / L) * TURN * 2 + by * 1.7) * 0.03 * a;
      const { h } = f;
      if (v === 0) {
        p.add(t.ink, flow(f, (x) => h * 0.66 + s(x), (x) => h * 0.76 + s(x, 0.25, 1.1)));
        p.add(t.pop, flow(f, (x) => h * 0.8 + s(x, 0.35), (x) => h * 0.86 + s(x, 0.5)));
        p.add(t.ink, flow(f, (x) => h * 0.91 + s(x, 0.65), () => h + 0.1));
      } else if (v === 1) {
        p.put(t.pop2, M.dot, f.x0 + f.w / 2 + f.view * 0.27, h * 0.66, 0.42);
        [t.accent, t.pop, mix(t.ink, t.pop, 0.35), t.ink].forEach((c, i) => { p.add(c, flow(f, (x) => h * (0.7 + i * 0.075) + s(x, i * 1.3, 0.8), () => h + 0.1), i + 1); });
      } else if (v === 2) {
        [t.pop, t.ink, t.pop2, t.accent].forEach((c, i) => { p.add(c, flow(f, (x) => h * 0.28 - i * h * 0.085 - 0.02 + s(x, i * 0.4, 1.2), (x) => h * 0.28 - (i + 1) * h * 0.085 - 0.02 + s(x, (i + 1) * 0.4, 1.2))); });
        p.add(t.ink, flow(f, (x) => h * 0.93 + s(x, 2, 0.5), () => h + 0.1));
      } else
        for (let y = -0.3, i = 0; y < h + 0.3; y += 0.13, i++) p.add(pick([t.ink, t.base, t.pop, t.base, t.accent, t.pop2], i), flow(f, (x) => y + s(x, 0, 2), (x) => y + 0.131 + s(x, 0, 2)));
    },
  },
  shapes: {
    seat: (v) => (v === 0 ? upper : v === 2 ? small : { plate: v === 1 ? "box" : "circle" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      if (v === 0) {
        // A quiet composition standing on the lower edge.
        const s = Math.min(f.view, w);
        const left = mid - s / 2;
        p.add(t.pop, sector(left, h, 0, s * 0.46, -Math.PI / 2, 0));
        p.add(t.ink, box(left + s * 0.52, h - s * 0.42, s * 0.05, s * 0.42));
        p.put(t.ink, M.dot, left + s * 0.2, h - s * 0.6, s * 0.2);
        p.add(t.pop2, poly([[left + s * 0.62, h], [left + s * 0.82, h - s * 0.34], [left + s * 1.02, h]]));
        p.add(t.accent, sector(left + s * 0.82, h - s * 0.36, 0, s * 0.18, Math.PI, TURN));
        if (w > s * 1.4) for (const by of [-1, 1]) {
          p.add(t.ink, sector(mid + by * s * 0.98, h, s * 0.18, s * 0.34, Math.PI, TURN));
          p.put(t.pop, M.dot, mid + by * s * 0.98, h - s * 0.62, s * 0.24);
        }
      } else if (v === 1) {
        const c = steps(f, 0.36);
        const off = f.around ? 0 : x0;
        for (let i = Math.floor((x0 - off) / c); off + i * c < x0 + w; i++)
          for (let j = 0; j * c < h; j++) {
            const [x, y, k] = [off + i * c, j * c, (((i * 7 + j * 5) % 11) + 11) % 11];
            const [a, b] = [pick([t.base, t.accent, t.ink, t.pop2], k + j), pick([t.pop, t.base, t.pop, t.ink], k + i + j)];
            p.add(a, box(x, y, c * 1.004, c * 1.004));
            const on = a === b ? t.pop : b;
            if (k % 4 === 0) p.add(on, sector(x, y, 0, c, 0, Math.PI / 2), 1);
            else if (k % 4 === 1) p.add(on, sector(x + c, y + c, 0, c, Math.PI, Math.PI * 1.5), 1);
            else if (k % 4 === 2) p.put(on, M.dot, x + c / 2, y + c / 2, c * 0.86, 0, 1);
            else p.add(on, poly([[x, y + c], [x + c, y + c], [x + c, y]]), 1);
          }
      } else if (v === 2)
        for (const { x, y, i, r } of spread(f, 0.33, 71)) {
          const s = 0.13 + r() * 0.08;
          const turn = r() * TURN;
          if (!p.near(x, y, s * 0.6)) p.put(pick([t.ink, t.pop, t.accent, t.pop2], i), pick([M.half, M.squiggle, M.dot, M.tri, M.plus, M.hoop], i * 5 + 2), x, y, s, turn);
        }
      else {
        const R = Math.hypot(f.view, h);
        [t.pop, t.base, t.ink, t.base, t.pop2, t.base, t.accent].forEach((c, i) => { const r = R * (0.72 - i * 0.075); if (r > 0) p.add(c, ring(mid, (f.under + 1) * h / 2, r), i); });
      }
    },
  },
  leaves: {
    seat: (v) => (v === 2 ? { plate: "box" } : v === 0 ? { plate: "none", part: 0.8 } : v === 3 ? { plate: "none", part: 0.7 } : small),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      if (v === 0) {
        const mid = x0 + w / 2;
        const s = Math.min(0.9, Math.max(0.42, h * 0.52));
        const half = Math.min(w / 2, f.view * 0.56);
        for (const [a, b, turn, k, c] of [[-1, 1, 0.5, 1, t.ink], [1, 1, -0.55, 0.95, t.ink], [1, 0, Math.PI + 0.5, 0.9, t.ink], [-1, 0, Math.PI - 0.6, 0.7, t.pop], [-0.45, 1, 0.12, 0.5, t.pop], [0.5, 1, -0.1, 0.42, t.pop]] as const)
          p.put(c, k > 0.6 ? M.sprig : M.branch, mid + a * half * 0.96, b ? h - s * k * 0.3 : s * k * 0.2, s * k, turn);
        for (let x = mid + half * 1.75; f.around && x < x0 + w * 0.98; x += 0.5) { p.put(t.ink, M.sprig, x, h - s * 0.42, s * 0.9, 0.15); p.put(t.ink, M.sprig, 2 * mid - x, h - s * 0.42, s * 0.9, -0.15); }
      } else if (v === 1)
        for (const { x, y, i, r } of spread(f, 0.36, 23)) {
          const s = 0.2 + r() * 0.12;
          const turn = r() * TURN;
          if (!p.near(x, y, s * 0.42)) p.put(pick([t.ink, t.pop, t.ink, t.accent], i), pick([M.sprig, M.leaf, M.branch, M.fern], i), x, y, i % 4 === 1 ? s * 0.6 : s, turn);
        }
      else if (v === 2)
        for (const { x, y, i, r } of spread(f, 0.34, 5)) {
          const s = 0.52 + r() * 0.2;
          const turn = r() * TURN;
          p.put(pick([t.ink, t.pop, t.accent, mix(t.base, t.ink, 0.35), t.pop2], i), i % 3 ? M.leaf : M.fern, x, y, s, turn, i % 5);
        }
      else {
        // A wreath around the name.
        const [cx, cy] = [x0 + w / 2, ((f.under + 1) * h) / 2];
        const R = Math.min(f.view, h * (1 - f.under)) * 0.43;
        const count = 18;
        if (f.logo) for (let i = 0; i < count; i++) {
          const a = (i / count) * TURN - Math.PI / 2;
          for (const side of [-1, 1]) p.put(i % 3 === 1 ? t.pop : t.ink, M.leaf, cx + Math.cos(a) * R * (1 + side * 0.09), cy + Math.sin(a) * R * (1 + side * 0.09), R * 0.27, a + Math.PI + side * -0.5);
          if (i % 3 === 0) p.put(t.pop2, M.dot, cx + Math.cos(a + 0.17) * R * 1.13, cy + Math.sin(a + 0.17) * R * 1.13, R * 0.12);
        }
        for (const { x, y, i, r } of spread(f, 0.3, 9)) {
          const turn = r() * TURN;
          if (!f.logo || ((x - cx) ** 2 + (y - cy) ** 2) ** 0.5 > R * 1.36) p.put(i % 3 ? mix(t.base, t.ink, 0.3) : t.pop, M.leaf, x, y, 0.1, turn);
        }
      }
    },
  },
  flowers: {
    seat: (v) => (v === 0 ? { from: 0.07, to: 0.46, plate: "none" } : v === 3 ? { plate: "badge" } : small),
    paint: (p, f, t, v) => {
      const { h } = f;
      const bloom = (x: number, y: number, s: number, i: number, turn: number, z = 2) => {
        const c = pick([t.pop, t.ink, t.pop2, t.accent], i);
        p.put(c, i % 2 ? M.daisy : M.petals, x, y, s, turn, z);
        p.put(c === t.pop2 ? t.ink : t.pop2, M.dot, x, y, s * 0.3, 0, z + 1);
      };
      if (v === 0) {
        const c = f.around ? steps(f, 0.24) : 0.24;
        const next = scatter(37);
        const from = f.around ? 0 : f.x0 - c;
        for (let i = 0; i < Math.ceil((f.around || f.w + 2 * c) / c); i++) {
          const [x, tall, s] = [from + (i + 0.5) * c, h * (0.18 + next() * 0.24), 0.2 + next() * 0.12];
          const by = [0, ...(f.around ? [-f.around, f.around] : [])].find((b) => x + b > f.x0 - 0.3 && x + b < f.x0 + f.w + 0.3);
          if (by === undefined) continue;
          p.add(t.ink, box(x + by - 0.007, h - tall, 0.014, tall));
          p.put(t.ink, M.leaf, x + 0.055, h - tall * 0.4, 0.15, 0.9);
          p.put(t.ink, M.leaf, x - 0.055, h - tall * 0.22, 0.15, -0.9);
          bloom(x, h - tall, s, i, next() * 2);
        }
      } else if (v === 3) {
        const c = steps(f, 0.3);
        for (const { x, y, i } of spread(f, c, 3)) { bloom(x, y, 0.3, i, 0.3 * i); }
      } else
        for (const { x, y, i, r } of spread(f, v === 1 ? 0.33 : 0.19, 61 + v)) {
          const s = v === 1 ? 0.21 + r() * 0.14 : 0.075 + r() * 0.04;
          const turn = r() * TURN;
          if (p.near(x, y, s * 0.55)) continue;
          if (i % 3 === 2) p.put(t.ink, M.sprig, x, y, s * 0.9, turn, 1);
          else bloom(x, y, s, i, turn);
        }
    },
  },
  scene: {
    seat: (v) => ({ from: 0.07, to: v === 3 ? 0.5 : 0.47, plate: "none" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      const L = wave(f, 2.2);
      const hill = (at: number, a: number, by: number) => (x: number) => h * at + Math.sin((x / L) * TURN + by) * a + Math.sin((x / L) * TURN * 2 + by * 2) * a * 0.35;
      p.put(t.pop2, M.dot, mid + f.view * (v === 1 ? 0 : 0.24), h * 0.66, 0.4);
      if (v === 0) {
        [mix(t.base, t.ink, 0.3), t.accent, t.pop, t.ink].forEach((c, i) => { p.add(c, flow(f, hill(0.68 + i * 0.085, 0.09, i * 2.1), () => h + 0.1), i + 1); });
      } else if (v === 1) {
        // The sun going down behind the sea.
        p.add(t.base, box(x0 - 0.1, h * 0.7, w + 0.2, h), 1);
        for (let i = 0; i < 6; i++) p.add(pick([t.ink, t.pop], i), flow(f, hill(0.71 + i * 0.052, 0.022, i * 1.9), hill(0.735 + i * 0.056, 0.022, i * 1.9)), 2);
      } else if (v === 2) {
        const c = f.around ? steps(f, 0.62) : 0.62;
        const from = f.around ? 0 : x0 - c;
        for (let i = 0; i < Math.ceil((f.around || w + 2 * c) / c); i++)
          for (const by of f.around ? [-f.around, 0, f.around] : [0]) {
            const x = from + (i + 0.5) * c + by;
            const tall = h * pick([0.3, 0.2, 0.26], i);
            if (x + c < x0 || x - c > x0 + w) continue;
            p.add(pick([t.pop, t.accent], i), poly([[x - c * 0.75, h], [x, h - tall], [x + c * 0.75, h]]), 1 + (i % 2));
            p.add(t.ink, poly([[x, h - tall], [x + c * 0.75, h], [x + c * 0.14, h]]), 1 + (i % 2));
          }
      } else {
        p.add(t.pop, flow(f, hill(0.84, 0.05, 1), () => h + 0.1), 1);
        p.add(t.ink, flow(f, hill(0.93, 0.03, 3), () => h + 0.1), 3);
        const c = f.around ? steps(f, 0.42) : 0.42;
        const from = f.around ? 0 : x0 - c;
        for (let i = 0; i < Math.ceil((f.around || w + 2 * c) / c); i++) p.put(pick([t.ink, t.accent], i), pick([M.fern, M.branch], i), from + (i + 0.5) * c, h * pick([0.78, 0.82, 0.75], i), h * 0.26 * pick([1, 0.8, 1.1], i), pick([0.06, -0.08], i), 2);
      }
    },
  },
  sun: {
    seat: (v) => (v === 0 ? { to: 0.58, plate: "none" } : { plate: v === 1 ? "circle" : v === 2 ? "none" : "oval", part: v === 2 ? 0.75 : 1 }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      const cy = ((f.under + 1) * h) / 2;
      if (v === 0) {
        const r = Math.min(f.view * 0.5, h * 0.42);
        const n = 11;
        for (const at of w > f.view * 1.6 ? [mid - f.view * 1.12, mid, mid + f.view * 1.12] : [mid]) {
          for (let i = 0; i < n; i++) { const a = Math.PI + ((i + 0.5) / n) * Math.PI; p.add(i % 2 ? t.pop : t.ink, sector(at, h, r * 0.44, r, a - 0.105, a + 0.105)); }
          p.add(t.pop2, sector(at, h, 0, r * 0.36, Math.PI, TURN));
        }
      } else if (v === 2) {
        // Rising from two corners.
        const r = Math.min(f.view, h) * 0.36;
        for (const [sx, sy, a] of [[x0 + w / 2 - Math.min(w, f.view * 1.1) / 2, h, -Math.PI / 2], [x0 + w / 2 + Math.min(w, f.view * 1.1) / 2, 0, Math.PI / 2]] as const) {
          for (let i = 0; i < 6; i++) p.add(i % 2 ? t.pop : t.ink, sector(sx, sy, r * 0.5, r * (i % 2 ? 0.86 : 1.04), a + ((i + 0.18) * Math.PI) / 12, a + ((i + 0.82) * Math.PI) / 12));
          p.add(t.pop2, sector(sx, sy, 0, r * 0.4, a, a + Math.PI / 2));
        }
      } else {
        const n = 16;
        const R = Math.hypot(w, h) * 1.1;
        for (let i = 0; i < n; i++) p.add(pick(v === 1 ? [t.ink, t.base] : [t.pop, t.base, t.ink, t.base], i), sector(mid, v === 1 ? cy : h, 0, R, (i / n) * TURN, ((i + 1) / n) * TURN));
      }
    },
  },
  arches: {
    seat: (v) => (v === 1 ? { plate: "circle" } : v === 2 ? { from: 0.3, plate: "none" } : { to: 0.56, plate: "none" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      const rainbow = (x: number, y: number, r: number, z = 0) => { [t.ink, t.base, t.pop, t.base, t.accent, t.base, t.pop2].forEach((c, i) => { p.add(c, sector(x, y, 0, r * (1 - i * 0.135), Math.PI, TURN), z + i); }); };
      if (v === 0) {
        const r = Math.min(f.view * 0.46, h * 0.4);
        for (const at of w > f.view * 1.6 ? [mid - r * 2.2, mid, mid + r * 2.2] : [mid]) rainbow(at, h, r);
      } else if (v === 1) {
        const c = steps(f, 0.4);
        const from = f.around ? 0 : x0;
        for (let j = 0; j * c * 0.5 < h + c; j++)
          for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) rainbow(from + (i + (j % 2 ? 0.5 : 0)) * c, (j + 1) * c * 0.5, c * 0.5, j * 8);
      } else if (v === 2) {
        const s = Math.min(w, f.view) * 0.94;
        const tall = h * (1 - f.under) * 0.95;
        for (const [i, c] of [t.ink, t.base, t.pop, t.base].entries()) p.add(c, arch(mid, h + 0.01, s * (1 - i * 0.05), tall * (1 - i * 0.022)), i);
        for (let x = mid + s * 0.75; f.around && x < x0 + w; x += 0.34) { p.add(t.ink, arch(x, h, 0.26, h * 0.6)); p.add(t.ink, arch(2 * mid - x, h, 0.26, h * 0.6)); }
      } else {
        const c = steps(f, 0.36);
        const from = f.around ? 0 : x0;
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++) {
          const at = from + (i + 0.5) * c;
          const tall = h * pick([0.36, 0.24, 0.3, 0.2], i);
          p.add(pick([t.ink, t.pop, t.accent, t.pop2], i), arch(at, h, c * 0.94, Math.max(tall, c * 0.5)));
          p.add(t.base, arch(at, h, c * 0.5, Math.max(tall * 0.7, c * 0.26)), 1);
        }
      }
    },
  },
  blocks: {
    seat: (v) => (v === 3 ? { from: 0.36, plate: "none" } : v === 2 ? { from: 0.16, to: 0.7, plate: "none", part: 0.75 } : { plate: "box" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      if (v === 0) {
        // Steps of colour.
        const c = steps(f, 0.27);
        const from = f.around ? 0 : x0;
        const colors = [t.pop2, t.accent, t.pop, t.ink, t.base, mix(t.base, t.pop, 0.5)];
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++)
          for (let j = 0; j * c < h; j++) p.add(pick(colors, Math.floor((i + j) / 2) + Math.floor((i - j + 40) / 3)), box(from + i * c, j * c, c * 1.005, c * 1.005));
      } else if (v === 1) {
        const c = f.around ? steps(f, 0.62) : 0.62;
        const from = f.around ? 0 : x0;
        const g = 0.022;
        p.add(t.ink, box(x0 - 0.1, -0.1, w + 0.2, h + 0.2));
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++)
          for (let j = 0; j * 0.46 < h; j++) {
            const cut = pick([0.34, 0.66, 0.5], i + j * 2);
            p.add(pick([t.base, t.pop, t.base, t.pop2], i * 2 + j * 3), box(from + i * c + g, j * 0.46 + g, c * cut - g, 0.46 - g), 1);
            p.add(pick([t.accent, t.base, t.pop2, t.base, t.pop], i + j * 2), box(from + (i + cut) * c + g, j * 0.46 + g, c * (1 - cut) - g, 0.46 - g), 1);
          }
      } else if (v === 2) {
        // One large shape that goes around the corner.
        p.add(t.pop, ring(mid + f.view * 0.62, h * 0.94, Math.min(f.view, h) * 0.56));
        p.add(t.ink, ring(mid - f.view * 0.6, h * 0.02, Math.min(f.view, h) * 0.34));
        p.add(t.pop2, box(x0 - 0.1, h * 0.95, w + 0.2, h));
      } else {
        p.add(t.pop, box(x0 - 0.1, 0, w + 0.2, h * 0.13));
        p.add(t.ink, box(x0 - 0.1, h * 0.13, w + 0.2, h * 0.09));
        p.add(t.pop2, box(x0 - 0.1, h * 0.22, w + 0.2, h * 0.06));
        p.add(t.accent, box(x0 - 0.1, h * 0.9, w + 0.2, h * 0.2));
      }
    },
  },
  stars: {
    seat: (v) => (v === 3 ? { plate: "circle" } : small),
    paint: (p, f, t, v) => {
      if (v === 3) {
        const c = steps(f, 0.36);
        for (const { x, y, i } of spread(f, c, 8)) p.put(pick([t.ink, t.pop, t.pop2], i), M.star, x, y, 0.3, (i % 5) * 0.5);
        return;
      }
      const gap = v === 1 ? 0.42 : 0.24;
      const spots = spread(f, gap, 90 + v);
      for (const { x, y, i, r } of spots) {
        const s = v === 1 ? 0.26 + r() * 0.14 : 0.06 + r() * 0.1;
        const turn = r();
        if (p.near(x, y, s * 0.55)) continue;
        if (v === 0) p.put(i % 7 === 3 ? t.pop : t.ink, i % 7 === 3 ? M.moon : i % 3 ? M.sparkle : M.dot, x, y, i % 7 === 3 ? 0.15 : i % 3 ? s : s * 0.2, i % 7 === 3 ? -0.3 : 0);
        else if (v === 1) p.put(pick([t.ink, t.pop, t.pop2], i), M.sparkle, x, y, s);
        else p.put(pick([t.ink, t.pop, t.ink, t.pop2], i), pick([M.star, M.moon, M.star, M.dot], i), x, y, i % 4 === 3 ? 0.04 : s, turn);
      }
    },
  },
  liquid: {
    seat: (v) => (v === 2 ? { plate: "badge" } : small),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      if (v === 0) {
        const next = scatter(13);
        const s = Math.min(f.view, h);
        for (const [a, b, r, c, z] of [[-0.52, 0.02, 0.4, t.pop, 0], [0.56, 0.98, 0.46, t.ink, 0], [-0.5, 1, 0.3, t.pop2, 0], [0.55, 0.1, 0.24, t.accent, 0], [-0.44, 0.04, 0.2, t.ink, 1], [0.52, 1, 0.24, t.pop, 1]] as const) p.add(c, blob(mid + a * f.view, b * h, r * s, next), z);
      } else if (v === 1 || v === 3)
        for (const { x, y, i, r } of spread(f, v === 1 ? 0.17 : 0.4, 19 + v)) {
          const s = v === 1 ? 0.03 + r() * 0.05 : 0.1 + r() * 0.1;
          const seed = scatter(1 + i * 97);
          if (p.near(x, y, s)) continue;
          for (const by of f.around ? [-f.around, 0, f.around] : [0])
            if (x + by + s * 1.4 > x0 && x + by - s * 1.4 < x0 + w) p.add(pick(v === 1 ? [t.ink, t.pop, t.accent, t.pop2] : [t.ink, t.ink, t.pop], i), v === 1 ? poly(Array.from({ length: 5 }, (_, n): Point => { const a = (n / 5) * TURN; const q = s * (0.6 + seed() * 0.6); return [x + by + Math.cos(a) * q, y + Math.sin(a) * q]; })) : blob(x + by, y, s, seed, 0.75, 8));
        }
      else {
        // Marble: bands bent twice.
        const L = wave(f, 1.7);
        const bend = (x: number, y: number) => Math.sin((x / L) * TURN + y * 3) * 0.12 + Math.sin((x / L) * TURN * 2 - y * 5) * 0.06 + Math.sin((x / L) * TURN * 3 + y * 2) * 0.03;
        for (let y = -0.3, i = 0; y < h + 0.3; y += 0.1, i++) p.add(pick([t.base, t.pop, t.ink, t.base, t.pop2, t.accent, t.pop], i), flow(f, (x) => y + bend(x, y), (x) => y + 0.101 + bend(x, y + 0.1)));
      }
    },
  },
  toss: {
    seat: (v) => (v === 2 ? { plate: "badge" } : v === 1 ? { from: 0.07, to: 0.52, plate: "none" } : small),
    paint: (p, f, t, v) => {
      const drawn = motifsOf(p.sells);
      const colors = [t.ink, t.pop, t.pop2, t.accent];
      if (v === 1) {
        // A few, cut by the edges.
        const { x0, w, h } = f;
        const s = Math.min(f.view, h) * 0.5;
        const mid = x0 + w / 2;
        for (const [a, b, k, turn, i] of [[-0.36, 0.86, 1, -0.3, 0], [0.2, 0.94, 0.72, 0.35, 1], [0.5, 0.7, 0.62, -0.2, 2], [-0.02, 0.7, 0.34, 0.5, 3], [1.1, 0.84, 1, 0.3, 0], [-1.1, 0.8, 0.9, 0.2, 1]] as const)
          if (Math.abs(a) < 0.6 || w > f.view * 1.6) p.put(pick(colors, i), pick(drawn, i), mid + a * f.view, b * h, s * k, turn);
        return;
      }
      const gap = [0.32, 0, 0.25, 0.2][v] ?? 0.3;
      for (const { x, y, i, r } of spread(f, gap, 7 + v)) {
        const s = gap * (v === 3 ? 0.5 : 0.62) * (0.85 + r() * 0.35);
        const turn = v === 3 ? 0 : (r() - 0.5) * 1.5;
        if (v === 2 || !p.near(x, y, s * 0.55)) p.put(v === 3 ? pick([t.ink, t.pop], i) : pick(colors, i), pick(drawn, v === 3 ? i % 2 : i * 3 + (i >> 2)), x, y, s, turn);
      }
    },
  },
  checks: {
    seat: (v) => ({ plate: v === 1 ? "circle" : v === 3 ? "oval" : "box" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const c = steps(f, [0.25, 0.34, 0.16, 0.3][v] ?? 0.25);
      const from = f.around ? 0 : x0;
      const drawn = motifsOf(p.sells);
      if (v === 2) {
        // Gingham: threads that cross are darker.
        const [one, two] = [mix(t.base, t.ink, 0.45), t.ink];
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++) if (i % 2) p.add(one, box(from + i * c, 0, c, h));
        for (let j = 0; j * c < h; j++) if (j % 2) {
          p.add(one, box(x0, j * c, w, c));
          for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++) if (i % 2) p.add(two, box(from + i * c, j * c, c, c), 1);
        }
        return;
      }
      for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++)
        for (let j = -1; j * c < h + c; j++) {
          const [x, y] = [from + i * c, j * c];
          if (v === 3) {
            // Harlequin.
            if ((i + j) % 2 === 0) p.add(pick([t.ink, t.pop, t.ink, t.pop2], j), poly([[x + c, y], [x + 2 * c, y + c], [x + c, y + 2 * c], [x, y + c]]));
          } else if ((i + j) % 2) p.add(v === 1 && j % 2 ? t.pop : t.ink, box(x, y, c * 1.003, c * 1.003));
          else if (v === 1) p.put(pick([t.ink, t.pop], i), pick(drawn, Math.abs(i + 3 * j)), x + c / 2, y + c / 2, c * 0.62, 0, 1);
        }
    },
  },
  stripes: {
    seat: (v) => (v === 1 ? { from: 0.34, plate: "none" } : v === 3 ? { plate: "band" } : { plate: v === 0 ? "box" : "oval" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const from = f.around ? 0 : x0;
      if (v === 0) {
        const c = steps(f, 0.24);
        for (let i = Math.floor((x0 - from) / c) - Math.ceil(h / c) - 1; from + i * c < x0 + w; i++) if (i % 2) p.add(pick([t.ink, t.pop], (i - 1) / 2), poly([[from + i * c, h], [from + (i + 1) * c, h], [from + (i + 1) * c + h, 0], [from + i * c + h, 0]]));
      } else if (v === 1) {
        // A shop's awning.
        const c = steps(f, 0.2);
        const tall = h * 0.24;
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++) {
          const color = i % 2 ? t.ink : t.pop;
          p.add(color, box(from + i * c, 0, c * 1.003, tall));
          p.add(color, sector(from + (i + 0.5) * c, tall - 0.002, 0, c / 2, 0, Math.PI));
        }
        p.add(t.ink, box(x0 - 0.1, h * 0.94, w + 0.2, h * 0.03));
      } else if (v === 2) {
        const c = steps(f, 0.13);
        for (let i = Math.floor((x0 - from) / c); from + i * c < x0 + w; i++) if (i % 2) p.add(t.ink, box(from + i * c, 0, c, h));
      } else {
        let y = 0;
        for (let i = 0; y < h; i++) {
          const tall = pick([0.13, 0.04, 0.2, 0.06, 0.09], i);
          p.add(pick([t.ink, t.base, t.pop, t.base, t.pop2, t.accent, t.base], i), box(x0 - 0.1, y, w + 0.2, tall));
          y += tall;
        }
      }
    },
  },
  dots: {
    seat: (v) => (v === 0 ? { to: 0.56, plate: "none" } : v === 1 ? { plate: "circle" } : small),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const from = f.around ? 0 : x0;
      if (v === 0) {
        // Dots that melt away upwards.
        const c = steps(f, 0.085);
        for (let j = 0; j * c * 0.87 < h * 0.56; j++) for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
          const r = c * 0.58 * (1 - (j * c * 0.87) / (h * 0.56)) ** 0.8;
          if (r > 0.006) p.add(j % 5 === 2 ? t.pop : t.ink, ring(from + (i + (j % 2) / 2) * c, h - j * c * 0.87, r));
        }
      } else if (v === 1) {
        const c = steps(f, 0.3);
        for (let j = 0; j * c * 0.87 < h + c; j++) for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) p.add(pick([t.ink, t.pop, t.ink, t.pop2], i + 2 * j), ring(from + (i + (j % 2) / 2) * c, j * c * 0.87, c * 0.33));
      } else
        for (const { x, y, i, r } of spread(f, v === 2 ? 0.3 : 0.12, 41)) {
          const s = v === 2 ? 0.14 + r() * 0.12 : 0.03 + r() * 0.03;
          const turn = r() * TURN;
          if (!p.near(x, y, s * 0.6)) p.put(pick([t.ink, t.pop, t.pop2, t.accent], i), v === 2 ? pick([M.hoop, M.dot], i) : poly([[8, 32], [92, 32], [92, 68], [8, 68]]), x, y, v === 2 ? s : s * 1.7, turn);
        }
    },
  },
  ribbon: {
    seat: (v) => (v === 0 ? { plate: "band", dark: true } : open),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      const [top, tall] = [f.under * h, (1 - f.under) * h];
      const frame = (gap: number, thick: number, color: string) => {
        const s = Math.min(w, f.view * 1.05);
        const [a, b, c, d] = [mid - s / 2 + gap, top + gap, mid + s / 2 - gap, h - gap];
        p.add(color, `${poly([[a, b], [c, b], [c, d], [a, d]])}${poly([[a + thick, b + thick], [a + thick, d - thick], [c - thick, d - thick], [c - thick, b + thick]])}`);
      };
      if (v === 0) {
        const s = Math.min(0.46, tall * 0.46);
        const y = top + tall / 2;
        for (const [k, c] of [[1.32, t.pop], [1.18, t.base], [1, t.ink]] as const) p.add(c, box(x0 - 0.1, y - (s * k) / 2, w + 0.2, s * k), k < 1.1 ? 2 : k < 1.2 ? 1 : 0);
        for (const { x, y: at, i } of spread(f, 0.2, 77)) if (Math.abs(at - y) > s * 0.72) p.put(i % 2 ? t.pop : mix(t.base, t.ink, 0.35), M.sparkle, x, at, 0.075);
      } else if (v === 1) {
        // An old label's frame, with an ornament in each corner.
        frame(0.06, 0.022, t.ink);
        frame(0.1, 0.008, t.ink);
        const s = Math.min(w, f.view * 1.05);
        for (const [a, b, turn] of [[-1, 0, 0], [1, 0, 1], [1, 1, 2], [-1, 1, 3]] as const) p.put(t.pop, M.lotus, mid + a * (s / 2 - 0.17), b ? h - 0.17 : top + 0.17, 0.15, (turn - 0.5) * (Math.PI / 2));
        if (w > f.view * 1.6) for (const { x, y, i } of spread(f, 0.22, 4)) if (Math.abs(x - mid) > s / 2 + 0.08) p.put(i % 2 ? t.pop : t.ink, M.sparkle, x, y, 0.09);
      } else if (v === 2) {
        const s = Math.min(w, f.view);
        for (const [k, c] of [[0.52, t.pop], [0.38, t.ink], [0.24, t.pop2], [0.13, t.base]] as const) {
          p.add(c, poly([[mid - s / 2 - 0.1, top], [mid - s / 2 + s * k, top], [mid - s / 2 - 0.1, top + s * k + 0.1]]), 1 - k);
          p.add(c, poly([[mid + s / 2 + 0.1, h], [mid + s / 2 - s * k, h], [mid + s / 2 + 0.1, h - s * k - 0.1]]), 1 - k);
        }
      } else {
        // A scalloped edge above and below, like lace.
        const c = steps(f, 0.15);
        const from = f.around ? 0 : x0;
        for (const [y, way] of [[top, 1], [h, -1]] as const) {
          p.add(t.ink, box(x0 - 0.1, way > 0 ? y : y - 0.07, w + 0.2, 0.07));
          for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
            p.add(t.ink, ring(from + (i + 0.5) * c, y + way * 0.07, c / 2));
            p.add(t.pop2, ring(from + (i + 0.5) * c, y + way * 0.075, c * 0.2), 1);
            p.add(t.pop, ring(from + i * c, y + way * 0.18, c * 0.13), 1);
          }
        }
      }
    },
  },
  khayameya: {
    seat: (v) => (v === 1 ? { from: 0.2, to: 0.8, plate: "none" } : v === 2 ? { plate: "none", part: 0.62 } : { plate: "circle" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const from = f.around ? 0 : x0;
      const flower = (x: number, y: number, s: number, i: number, z = 0) => {
        p.put(pick([t.ink, t.pop], i), M.eight, x, y, s, 0, z);
        p.put(t.base, M.daisy, x, y, s * 0.7, Math.PI / 8, z + 1);
        p.put(pick([t.pop, t.ink], i), M.eight, x, y, s * 0.3, 0, z + 2);
        p.put(t.pop2, M.dot, x, y, s * 0.14, 0, z + 3);
      };
      const tiled = (c: number, y0: number, rows: number) => {
        for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) for (let j = 0; j < rows; j++) {
          const [x, y] = [from + (i + 0.5) * c, y0 + (j + 0.5) * c];
          flower(x, y, c * 0.98, i + j);
          p.put(t.pop2, poly([[50, 12], [88, 50], [50, 88], [12, 50]]), x + c / 2, y + c / 2, c * 0.42);
        }
      };
      if (v === 0) tiled(steps(f, 0.42), -0.1, Math.ceil(h / 0.38) + 1);
      else if (v === 1) {
        const c = steps(f, Math.min(0.26, h * 0.2));
        const top = f.under * h;
        tiled(c, top, 1);
        tiled(c, h - c, 1);
        for (const y of [top + c, h - c - 0.025]) p.add(t.ink, box(x0 - 0.1, y, w + 0.2, 0.025), 4);
      } else if (v === 2) {
        // The medallion of a tent's roof.
        const [mid, cy] = [x0 + w / 2, ((f.under + 1) * h) / 2];
        const R = Math.min(f.view, h * (1 - f.under)) * 0.49;
        if (f.logo) {
          for (let i = 0; i < 16; i++) { const a = (i / 16) * TURN; p.put(i % 2 ? t.pop : t.ink, M.leaf, mid + Math.cos(a) * R * 0.86, cy + Math.sin(a) * R * 0.86, R * 0.32, a + Math.PI / 2); }
          for (let i = 0; i < 16; i++) { const a = ((i + 0.5) / 16) * TURN; p.put(t.pop2, M.dot, mid + Math.cos(a) * R * 0.97, cy + Math.sin(a) * R * 0.97, R * 0.07); }
          p.add(t.ink, ring(mid, cy, R * 0.72) + ring(mid, cy, R * 0.69, -1), 1);
        }
        for (const { x, y, i } of spread(f, 0.27, 2)) if (!f.logo || Math.hypot(x - mid, y - cy) > R * 1.14) p.put(pick([t.ink, t.pop], i), M.eight, x, y, 0.11);
      } else {
        // Lines that cross and weave.
        const c = steps(f, 0.36);
        for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) for (let j = 0; j * c < h + c; j++) {
          const [x, y] = [from + i * c, j * c];
          p.add(t.ink, moved(M.eight, (a, b) => [x + ((a - 50) / 100) * c * 1.18, y + ((b - 50) / 100) * c * 1.18]), 1, 0.017);
          p.put(pick([t.pop, t.pop2], i + j), M.sparkle, x + c / 2, y + c / 2, c * 0.42);
          p.put(t.pop, M.eight, x, y, c * 0.3);
        }
      }
    },
  },
  egypt: {
    seat: (v) => (v === 1 ? { plate: "box" } : v === 3 ? { from: 0.24, to: 0.76, plate: "none" } : { from: 0.07, to: v === 2 ? 0.47 : 0.56, plate: "none" }),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const mid = x0 + w / 2;
      const from = f.around ? 0 : x0;
      if (v === 0) {
        // Lotus and buds along the Nile.
        const c = steps(f, 0.34);
        const s = Math.min(0.34, h * 0.34);
        for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
          const x = from + (i + 0.5) * c;
          p.add(t.ink, box(x - 0.008, h - 0.14 - s * 0.35, 0.016, s * 0.4));
          for (const by of [0]) p.add(i % 2 ? t.pop : t.ink, moved(i % 2 ? M.leaf : M.lotus, (a, b) => [x + by + ((a - 50) / 100) * s * (i % 2 ? 0.42 : 0.9), h - 0.14 - s * 0.62 + ((b - 50) / 100) * s * 0.75]), 1);
        }
        [t.ink, t.pop, t.pop2].forEach((color, i) => { p.add(color, box(x0 - 0.1, h - 0.14 + i * 0.05, w + 0.2, 0.036), 2); });
      } else if (v === 1) {
        // Fans, as on an old cinema.
        const c = steps(f, 0.4);
        for (let j = 0; j * c * 0.5 < h + c; j++) for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
          const [x, y] = [from + (i + (j % 2 ? 0.5 : 0)) * c, (j + 1) * c * 0.5];
          p.add(t.base, ring(x, y, c * 0.5), j * 4);
          for (let n = 0; n < 7; n++) p.add(n % 2 ? t.pop : t.ink, sector(x, y, c * 0.14, c * 0.46, Math.PI + (n / 7) * Math.PI + 0.05, Math.PI + ((n + 1) / 7) * Math.PI - 0.05), j * 4 + 1);
          p.add(t.pop2, sector(x, y, 0, c * 0.1, Math.PI, TURN), j * 4 + 2);
        }
      } else if (v === 2) {
        // Cairo at dusk: domes, minarets and roofs.
        const c = f.around ? steps(f, 0.23) : 0.23;
        p.put(t.pop2, M.dot, mid + f.view * 0.2, h * 0.66, 0.36);
        for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
          const x = from + i * c;
          const k = ((i % 5) + 5) % 5;
          const color = k % 2 ? t.pop : t.ink;
          const top = h * (k === 1 ? 0.72 : k === 3 ? 0.8 : 0.84);
          if (k === 0 || k === 3) {
            p.add(color, box(x, top, c * 1.003, h), 1);
            p.add(color, `${sector(x + c / 2, top + 0.002, 0, c * 0.44, Math.PI, TURN)}${poly([[x + c / 2 - 0.006, top - c * 0.62], [x + c / 2 + 0.006, top - c * 0.62], [x + c / 2 + 0.006, top], [x + c / 2 - 0.006, top]])}`, 1);
          } else if (k === 1) {
            p.add(color, `${box(x + c * 0.36, top, c * 0.28, h)}${box(x + c * 0.26, top + h * 0.06, c * 0.48, 0.02)}${poly([[x + c * 0.36, top], [x + c / 2, top - 0.12], [x + c * 0.64, top]])}`, 1);
            p.add(t.ink, box(x, h * 0.92, c * 1.003, h), 1);
          } else p.add(color, box(x, top + (k === 2 ? 0.03 : 0), c * 1.003, h), 1);
          for (let n = 0; n < 2; n++) p.add(t.base, arch(x + c * (0.3 + n * 0.4), h * 0.965, c * 0.15, 0.06), 2);
        }
      } else {
        // Lines of a temple's column, above and below.
        const c = steps(f, 0.11);
        for (const [y, tall] of [[f.under * h, 0.17], [h - 0.17, 0.17]] as const) {
          for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) p.add(pick([t.ink, t.pop, t.ink, t.pop2], i), y > h / 2 ? arch(from + (i + 0.5) * c, y + tall, c * 0.86, tall * 0.94) : moved(arch(0, 0, c * 0.86, tall * 0.94), (a, b) => [from + (i + 0.5) * c + a, y - b]));
          p.add(t.ink, box(x0 - 0.1, y > h / 2 ? y - 0.035 : y + tall + 0.012, w + 0.2, 0.022));
        }
      }
    },
  },
  season: {
    seat: (v) => (v === 0 ? { from: 0.4, to: 0.96, plate: "none" } : v === 1 ? { from: 0.07, to: 0.48, plate: "none" } : v === 3 ? { from: 0.36, to: 0.94, plate: "none" } : small),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const from = f.around ? 0 : x0;
      const top = f.under * h;
      const each = (c: number, draw: (x: number, i: number) => void) => { for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) draw(from + (i + 0.5) * c, i); };
      if (v === 0) {
        // Lanterns and crescents hung over a Ramadan street.
        const free = h - top;
        each(steps(f, 0.27), (x, i) => {
          const k = ((i % 4) + 4) % 4;
          const drop = top + free * pick([0.13, 0.25, 0.09, 0.2], k);
          p.add(t.ink, box(x - 0.004, top - 0.05, 0.008, drop - top + 0.05));
          if (k % 2 === 0) p.put(k ? t.pop : t.ink, M.lantern, x, drop + 0.12, 0.25, 0, 1);
          else p.put(k === 1 ? t.pop : t.pop2, k === 1 ? M.moon : M.star, x, drop + 0.06, 0.13, 0, 1);
        });
      } else if (v === 1) {
        // Pines in the snow, for the end of the year.
        each(steps(f, 0.25), (x, i) => {
          const k = ((i % 3) + 3) % 3;
          const s = Math.min(0.62, h * 0.44) * pick([1, 0.72, 0.86], k);
          p.add(pick([t.ink, t.pop, t.accent], k), moved(M.pine, (a, b) => [x + ((a - 50) / 100) * s * 0.62, h - 0.05 - s + (b / 100) * s]), 3 - k);
        });
        p.add(t.pop2, flow(f, (x) => h - 0.075 + 0.02 * Math.sin((x / wave(f, 0.9)) * TURN), () => h + 0.1), 6);
        for (const { x, y, i } of spread(f, 0.24, 13)) if (y < h * 0.5 && !p.near(x, y, 0.04)) p.put(pick([t.pop, t.pop2], i), i % 3 ? M.dot : M.sparkle, x, y, i % 3 ? 0.028 : 0.07);
      } else if (v === 2)
        // Hearts and bows, for whoever is loved.
        for (const { x, y, i, r } of spread(f, 0.27, 37)) {
          const s = 0.1 + r() * 0.07;
          if (!p.near(x, y, s * 0.5)) p.put(pick([t.ink, t.pop, t.pop2], i), i % 4 === 3 ? M.bow : M.heart, x, y, s, (r() - 0.5) * 0.8);
        }
      else {
        // Bunting and confetti: a birthday, a feast, an opening.
        const c = steps(f, 0.2);
        for (const row of [0, 1]) each(c, (x, i) => {
          const L = c * 5;
          const sag = (a: number) => top + 0.05 + row * 0.17 + 0.05 * Math.abs(Math.sin(((a + (row * L) / 2) / L) * Math.PI));
          p.add(pick([t.ink, t.pop, t.pop2, t.accent], i + row * 2), poly([[x - c * 0.42, sag(x - c * 0.42)], [x + c * 0.42, sag(x + c * 0.42)], [x, sag(x) + 0.15]]), row + 1);
        });
        for (const { x, y, i, r } of spread(f, 0.2, 43)) if (y > top + 0.46 && !p.near(x, y, 0.05)) p.put(pick([t.pop, t.ink, t.pop2], i), pick([M.dot, M.squiggle, M.star], i), x, y, 0.045 + r() * 0.035, r() * TURN);
      }
    },
  },
  lines: {
    seat: (v) => (v === 0 ? { plate: "box" } : v === 1 ? { plate: "oval" } : v === 2 ? { plate: "none", part: 0.7 } : small),
    paint: (p, f, t, v) => {
      const { x0, w, h } = f;
      const from = f.around ? 0 : x0;
      if (v === 0) {
        // A window's panes, as on a tailor's cloth.
        const c = steps(f, 0.3);
        for (let i = Math.floor((x0 - from) / c) - 1; from + i * c < x0 + w + c; i++) {
          p.add(t.ink, box(from + i * c - 0.005, -0.1, 0.01, h + 0.2), 1);
          p.add(t.pop, box(from + i * c + c * 0.14, -0.1, 0.006, h + 0.2));
        }
        for (let y = c / 2; y < h + c; y += c) {
          p.add(t.ink, box(x0 - 0.1, y - 0.005, w + 0.2, 0.01), 1);
          p.add(t.pop, box(x0 - 0.1, y + c * 0.14, w + 0.2, 0.006));
        }
      } else if (v === 1) {
        // Heights on a map.
        const next = scatter(59);
        const L = f.around || w;
        const n = Math.max(2, Math.round(L / 1.1));
        for (let i = 0; i < n; i++) {
          const [cx, cy] = [from + ((i + 0.5) / n) * L, h * (i % 2 ? 0.76 : 0.2)];
          const bend = Array.from({ length: 9 }, () => 0.8 + next() * 0.45);
          for (let k = 1; k < 8; k++) for (const by of f.around ? [-L, 0, L] : [0])
            p.add(k % 3 ? t.ink : t.pop, smooth(bend.map((b, j): Point => { const a = (j / bend.length) * TURN; return [cx + by + Math.cos(a) * b * k * 0.086, cy + Math.sin(a) * b * k * 0.071]; })), k % 3 ? 0 : 1, 0.009);
        }
      } else if (v === 2)
        // Sprays of leaves drawn with one pen.
        for (const { x, y, i, r } of spread(f, 0.42, 67)) {
          const turn = r() * TURN;
          if (p.near(x, y, 0.13)) continue;
          const at = (d: string, s: number) => moved(d, (a, b) => { const [m, n] = [((a - 50) / 100) * s, ((b - 50) / 100) * s]; return [x + m * Math.cos(turn) - n * Math.sin(turn), y + m * Math.sin(turn) + n * Math.cos(turn)]; });
          p.add(i % 3 === 2 ? t.pop : t.ink, at(i % 3 === 2 ? M.petals : M.sprig, i % 3 === 2 ? 0.2 : 0.36), 0, 0.008);
        }
      else
        // Short strokes, as rain on a window.
        for (const { x, y, i, r } of spread(f, 0.15, 83)) {
          const long = 0.05 + r() * 0.07;
          if (!p.near(x, y, 0.05)) p.add(pick([t.ink, t.pop, t.ink, t.pop2], i), poly([[x - 0.006, y - long / 2], [x + 0.006, y - long / 2], [x + 0.006, y + long / 2], [x - 0.006, y + long / 2]]));
        }
    },
  },
  marble: {
    seat: (v) => (v === 0 ? { from: 0.05, to: 0.56, plate: "none" } : v === 3 ? { plate: "box" } : small),
    paint: (p, f, t, v) => {
      const { h } = f;
      const [ink, vein] = [hills(f, v === 2 ? 23 : 17, 0.8), hills(f, 41 + v, 1.15)];
      const low = (x: number, y: number) => ink(x, y) * 0.62 + (y / h - 0.5) * 2.5;
      const edge = (x: number, y: number) => ink(x, y) * 0.6 + Math.abs(y / h - 0.5) * 3.4 - 1;
      const pour = (field: (x: number, y: number) => number, from: number, step: number, colors: string[], z = 0) => { colors.forEach((c, i) => { p.add(c, outlines(f, field, from + i * step), z + i); }); };
      const steps = (a: string, b: string, count: number) => Array.from({ length: count }, (_, i) => mix(a, b, (i + 1) / count));
      // Ink let into water: thin steps from one colour to the next.
      if (v === 0) pour(low, -0.12, 0.2, [...steps(t.base, t.pop, 3), ...steps(t.pop, t.ink, 4)]);
      else if (v === 1) pour(ink, 0.25, 0.3, steps(t.base, mix(t.base, t.ink, 0.2), 3));
      else if (v === 2) pour(edge, 0.1, 0.24, steps(t.base, t.pop, 5));
      else pour(ink, -0.35, 0.22, [...steps(t.base, t.accent, 2), ...steps(t.accent, t.pop, 2), ...steps(t.pop, t.ink, 2)]);
      const line = v === 1 ? mix(t.base, t.ink, 0.6) : t.pop2;
      p.add(line, outlines(f, vein, v === 1 ? -0.1 : 0.32), 20, 0.013);
      p.add(line, outlines(f, (x, y) => vein(x, y) + ink(x, y) * 0.22, v === 1 ? 0.05 : 0.42), 20, 0.006);
      p.add(v === 1 ? t.pop : line, outlines(f, (x, y) => vein(x + 0.1, y) - ink(x, y) * 0.3, 0.85), 21, 0.008);
    },
  },
  palm: {
    seat: (v) => (v === 0 ? { plate: "box" } : v === 2 ? { from: 0.46, to: 0.95, plate: "none" } : v === 3 ? { plate: "none", part: 0.74 } : { plate: "circle" }),
    paint: (p, f, t, v) => {
      const { h, x0, w } = f;
      const L = f.around || w;
      const from = f.around ? 0 : x0;
      const put = (color: string, x: number, y: number, long: number, turn: number, bend: number, z = 0) => { seen(f, x, long * 1.1, (at) => {
        // Each lies on the one before it, with a little of the paper between.
        if (v < 2) p.add(t.base, frond(at, y, long * 1.03, turn, bend, 9, 5), z);
        p.add(color, frond(at, y, long, turn, bend, v === 1 ? 13 : 15), z + 1);
      }); };
      if (v === 2) {
        // Hanging from the mouth.
        const n = Math.max(3, Math.round(L / 0.42));
        for (let i = 0; i < n; i++) put(pick([t.ink, t.pop, t.ink, t.accent], i), from + ((i + 0.5) / n) * L, -0.12, h * (i % 2 ? 0.5 : 0.38), Math.PI / 2 + (i % 2 ? 0.2 : -0.25), i % 2 ? 0.5 : -0.5, i % 2);
      } else if (v === 3) {
        // The same paper's shade, as if a palm stood by the window.
        for (const { x, y, i, r } of spread(f, 0.85, 19)) put(mix(t.base, t.ink, i % 2 ? 0.1 : 0.16), x - 0.3, y + 0.3, 1 + r() * 0.3, -0.9 + r() * 0.7, 0.5 - r(), i % 2);
      } else {
        const n = Math.max(2, Math.round(L / (v ? 0.5 : 0.62)));
        for (let i = 0; i < n; i++) {
          const x = from + ((i + 0.5) / n) * L;
          const side = i % 2 ? 1 : -1;
          put(v ? pick([t.ink, t.pop, t.accent], i) : t.ink, x, h + 0.12, Math.min(1.15, h * 0.85), -Math.PI / 2 + side * 0.42, side * 0.75, i * 6);
          put(v ? pick([t.pop2, t.ink, t.pop], i) : t.ink, x + L / n / 2, -0.12, Math.min(1, h * 0.72), Math.PI / 2 - side * 0.5, -side * 0.7, i * 6 + 2);
          if (v) put(pick([t.accent, t.pop2, t.ink], i), x + 0.2, h * 0.55, 0.62, -0.4 * side, side * 0.5, i * 6 + 4);
        }
      }
    },
  },
  // What the shop sells, drawn so big that the edges cut it.
  giant: {
    seat: (v) => (v === 1 ? { plate: "none", part: 0.7 } : { from: 0.07, to: 0.44, plate: "none" }),
    paint: (p, f, t, v) => {
      const { h, x0, w } = f;
      const mid = x0 + w / 2;
      const icon = iconOf(p.sells);
      const [size, side] = [Math.min(f.view * 1.12, h * 0.86), v === 3 ? -1 : 1];
      const quiet = mix(t.base, t.ink, 0.16);
      if (v === 1) p.put(quiet, icon, mid, h * (0.5 + f.under / 2), size * 1.12, -0.16);
      else if (v === 2) {
        p.add(t.pop, flow(f, () => h * 0.62, () => h + 0.1));
        p.put(t.ink, icon, mid, h * 0.76, size * 0.72, 0, 2);
      } else p.put(v ? t.pop : t.ink, icon, mid + side * f.view * 0.16, h * 0.8, size, side * -0.14);
      // The sides carry it on, smaller.
      if (f.around && w > f.view * 1.6) for (const s of [-1, 1]) p.put(quiet, icon, mid + s * f.view * 1.02, h * 0.62, size * 0.5, s * 0.2);
    },
  },
  // Bands along the foot, as on a tailor's bag.
  hem: {
    seat: (v) => ({ from: 0.07, to: v === 2 ? 0.6 : 0.66, plate: "none" }),
    paint: (p, f, t, v) => {
      const { h } = f;
      const band = (from: number, to: number, color: string, z = 0) => { p.add(color, flow(f, () => h * from, () => (to >= 1 ? h + 0.1 : h * to)), z); };
      if (v === 0) {
        band(0.74, 0.755, t.pop);
        band(0.785, 0.85, t.ink);
        band(0.88, 0.895, t.pop);
        band(0.925, 1, t.ink);
      } else if (v === 1) {
        band(0.76, 1, t.ink);
        band(0.735, 0.745, t.pop);
        band(0.8, 0.808, t.pop, 1);
        band(0.94, 0.948, t.pop, 1);
      } else if (v === 2) {
        const c = steps(f, 0.16);
        band(0.7, 0.712, t.ink);
        for (let i = -1; i * c < (f.around || f.w) + c; i++) p.put(i % 2 ? t.pop : t.ink, M.eight, f.x0 * (f.around ? 0 : 1) + (i + 0.5) * c, h * 0.8, c * 0.78);
        band(0.888, 0.9, t.ink);
        band(0.94, 1, t.ink);
      } else {
        band(0.72, 0.79, t.pop2);
        band(0.79, 0.86, t.accent);
        band(0.86, 0.93, t.pop);
        band(0.93, 1, t.ink);
      }
    },
  },
  // Flowers that grow in from the corners and leave the middle to the name.
  garden: {
    seat: (v) => (v === 3 ? { from: 0.07, to: 0.56, plate: "none" } : { plate: "none", part: 0.68 }),
    paint: (p, f, t, v) => {
      const { h, x0, w } = f;
      const next = scatter(53 + v);
      const flower = (x: number, y: number, s: number, i: number) => {
        const turn = next() * TURN;
        const c = pick([t.pop, t.pop2, t.accent, t.pop], i);
        p.put(c, v === 2 ? M.daisy : M.petals, x, y, s, turn, 2);
        p.put(mix(c, t.ink, 0.25), M.petals, x, y, s * 0.56, turn + 0.6, 3);
        p.put(t.base, M.dot, x, y, s * 0.17, 0, 4);
      };
      const bunch = (x: number, y: number, size: number, out: number) => {
        for (let i = 0; i < 7; i++) {
          const a = out - 1.25 + i * 0.42;
          const long = size * (0.5 + next() * 0.32);
          p.add(i % 2 ? t.ink : mix(t.ink, t.pop, 0.5), blade(x, y, long, a, long * 0.2), 1);
        }
        [[0, 0, 0.5], [0.34, -0.72, 0.36], [0.34, 0.72, 0.32], [0.55, 0.1, 0.24], [0.68, -0.45, 0.13], [0.7, 0.6, 0.12]].forEach(([d = 0, a = 0, s = 0], i) => { flower(x + Math.cos(out + a) * d * size, y + Math.sin(out + a) * d * size, s * size, i); });
      };
      const half = Math.min(w / 2, f.view * 0.52);
      const mid = x0 + w / 2;
      const [top, size] = [h * f.under + 0.05, Math.min(0.62, h * 0.4)];
      if (v === 3) {
        const c = steps(f, 0.42);
        for (let i = -1; i * c < (f.around || w) + c; i++) { const at = (f.around ? 0 : x0) + (i + 0.5) * c; seen(f, at, size, (x) => { bunch(x, h + 0.02, size * 0.8, -Math.PI / 2 + (i % 2 ? 0.25 : -0.25)); }); }
        return;
      }
      bunch(mid + half - 0.03, h - 0.04, size, -2.35);
      bunch(mid - half + 0.03, top, size * (v ? 0.95 : 0.8), 0.78);
      if (v === 1) { bunch(mid - half + 0.03, h - 0.04, size * 0.7, -0.78); bunch(mid + half - 0.03, top, size * 0.7, 2.35); }
    },
  },
  sprig: {
    seat: (v) => (v === 0 ? { from: 0.41, to: 0.98, plate: "none", part: 0.86 } : v === 1 ? { plate: "none", part: 0.76 } : v === 2 ? small : { from: 0.06, to: 0.58, plate: "none" }),
    paint: (p, f, t, v) => {
      const { h, x0, w } = f;
      /** A thin twig: leaves on one side, berries on the other. */
      const twig = (x: number, y: number, long: number, turn: number, bend: number, seed: number) => {
        const next = scatter(seed);
        const points: Point[] = [];
        let [a, b] = [x, y];
        const count = 9;
        for (let i = 0; i <= count; i++) {
          points.push([a, b]);
          const on = turn + bend * (i / count);
          const side = i % 2 ? 1 : -1;
          if (i > 1) {
            const out = on + side * (0.7 + next() * 0.35);
            const stem = long * (0.1 + next() * 0.06);
            const [ex, ey] = [a + Math.cos(out) * stem, b + Math.sin(out) * stem];
            p.add(t.ink, curve([[a, b], [a + Math.cos(on + side * 0.35) * stem * 0.5, b + Math.sin(on + side * 0.35) * stem * 0.5], [ex, ey]]), 1, 0.006);
            if (i % 3 === 2) p.add(t.accent, ring(ex, ey, long * 0.022), 3);
            else {
              const size = long * (0.17 + next() * 0.08);
              p.add(i % 3 ? t.pop : t.pop2, blade(ex, ey, size, out, size * 0.44), 2);
              p.add(t.ink, curve([[ex, ey], [ex + Math.cos(out) * size * 0.4, ey + Math.sin(out) * size * 0.4 + 0.002], [ex + Math.cos(out) * size * 0.82, ey + Math.sin(out) * size * 0.82]]), 3, 0.004);
            }
          }
          a += (Math.cos(on) * long) / count;
          b += (Math.sin(on) * long) / count;
        }
        p.add(t.ink, curve(points), 1, 0.009);
      };
      const mid = x0 + w / 2;
      const put = (x: number, y: number, long: number, turn: number, bend: number, seed: number) => { seen(f, x, long * 1.2, (at) => { twig(at, y, long, turn, bend, seed); }); };
      if (v === 0) {
        const tall = Math.min(0.62, h * (1 - f.under - f.foot) * 0.33);
        twig(mid - tall * 0.42, h * f.under + 0.02, tall * 1.15, 0.75, 0.9, 13);
        if (f.around && w > f.view * 1.6) for (const s of [-1, 1]) twig(mid + s * f.view * 0.95, h * 0.3, h * 0.5, 1.3 * s + (s < 0 ? Math.PI : 0), 0.6, 21);
      } else if (v === 1) {
        const half = Math.min(w / 2, f.view * 0.54);
        twig(mid - half, h * 0.98, Math.min(0.8, h * 0.48), -1.45, 0.45, 13);
        twig(mid + half, h * (f.under + 0.02), Math.min(0.72, h * 0.4), 1.7, 0.45, 31);
      } else if (v === 2) {
        for (const { x, y, i, r } of spread(f, 0.6, 37)) if (!p.near(x, y, 0.2)) { const turn = r() * TURN; put(x - Math.cos(turn) * 0.2, y - Math.sin(turn) * 0.2, 0.44, turn, 0.6 - r(), 11 + i); }
      } else {
        const L = f.around || w;
        const n = Math.max(3, Math.round(L / 0.3));
        for (let i = 0; i < n; i++) put((f.around ? 0 : x0) + ((i + 0.5) / n) * L, h + 0.03, h * (0.26 + 0.1 * ((i * 7) % 3)), -Math.PI / 2 + (i % 2 ? 0.16 : -0.18), i % 2 ? 0.4 : -0.4, 11 + i);
      }
    },
  },
  etching: {
    seat: (v) => ({ plate: v === 0 ? "oval" : v === 1 ? "badge" : v === 2 ? "box" : "circle" }),
    paint: (p, f, t, v) => {
      // Fine lines of one colour near the paper's own, as in old engraved papers.
      const line = v === 3 ? t.pop : mix(t.base, t.ink, v === 1 ? 0.62 : 0.4);
      const [thin, bold] = [0.0055, 0.01];
      const scroll = (x: number, y: number, r: number, turn: number, s: number) => {
        const points = Array.from({ length: 11 }, (_, i): Point => { const a = turn + s * (i / 10) * TURN * 1.45; const k = r * (1 - i / 11); return [x + Math.cos(a) * k, y + Math.sin(a) * k]; });
        p.add(line, curve(points), 0, bold);
        for (let i = 0.5; i < 6; i++) { const a = turn + s * (i / 10) * TURN * 1.45; const k = r * (1 - i / 11); p.add(line, blade(x + Math.cos(a) * k, y + Math.sin(a) * k, r * 0.36, a + s * 0.75, r * 0.09), 0, thin); }
      };
      const rosette = (x: number, y: number, r: number) => {
        for (const k of [1, 0.3]) p.add(line, ring(x, y, r * k), 0, thin);
        for (let i = 0; i < 9; i++) p.add(line, blade(x + Math.cos((i / 9) * TURN) * r * 0.32, y + Math.sin((i / 9) * TURN) * r * 0.32, r * 0.6, (i / 9) * TURN, r * 0.2), 0, thin);
        p.add(line, poly(Array.from({ length: 36 }, (_, i): Point => { const a = (i / 36) * TURN; const k = r * (i % 2 ? 1.08 : 1.2); return [x + Math.cos(a) * k, y + Math.sin(a) * k]; })), 0, thin);
      };
      /** A small arcade, shaded with strokes. */
      const arcade = (x: number, y: number, s: number) => {
        p.add(line, box(x - s, y + s * 0.62, 2 * s, s * 0.1) + box(x - s, y - s * 0.62, 2 * s, s * 0.1) + poly([[x - s, y - s * 0.62], [x, y - s * 1.1], [x + s, y - s * 0.62]]), 0, thin);
        for (const k of [-0.66, 0, 0.66]) {
          p.add(line, arch(x + k * s, y + s * 0.62, s * 0.46, s * 0.98), 0, thin);
          for (let i = 1; i < 5; i++) p.add(line, `M${f3(x + k * s - s * 0.2)} ${f3(y + s * (0.62 - i * 0.14))}L${f3(x + k * s + s * 0.2)} ${f3(y + s * (0.62 - i * 0.14))}`, 0, thin);
        }
      };
      // A tall box has far more of it than a bag: the same drawings, larger.
      const gap = Math.max(v === 2 ? 0.34 : 0.37, Math.sqrt((f.around || f.w) * f.h) * 0.13);
      for (const { x, y, i, r } of spread(f, gap, 47 + v)) {
        const k = gap * (0.4 + r() * 0.06);
        const turn = r() * TURN;
        const kind = v === 2 ? (i % 2 ? 0 : 2) : i % 4;
        seen({ ...f, around: 0 }, x, k * 1.5, (at) => {
          if (kind === 0) rosette(at, y, k * 0.72);
          else if (kind === 1) { scroll(at - k * 0.4, y, k * 0.55, turn, 1); scroll(at + k * 0.5, y + k * 0.25, k * 0.45, turn + 2, -1); }
          else if (kind === 2) arcade(at, y, k * 0.72);
          else p.add(line, moved(M.sprig, (a, b) => { const [m, n] = [((a - 50) / 100) * k * 2, ((b - 50) / 100) * k * 2]; return [at + m * Math.cos(turn) - n * Math.sin(turn), y + m * Math.sin(turn) + n * Math.cos(turn)]; }), 0, thin);
        });
      }
      for (const { x, y } of spread(f, gap * 0.55, 91)) p.add(line, poly([[x - 0.009, y], [x, y - 0.009], [x + 0.009, y], [x, y + 0.009]]), 0);
    },
  },
  letters: { seat: () => open, paint: () => undefined },
};
export const ARTS = Object.keys(PLANS) as Exclude<Art, "plain">[];

/** The art of one side and the place it leaves for the logo. */
export function artwork(art: Exclude<Art, "plain">, asked: number, face: Face, tones: Tones, sells: Brand["sells"]): { layers: Layer[]; seat: Seat } {
  const plan = PLANS[art];
  const { x0, w, h, under, foot, view } = face;
  const free = 1 - under - foot;
  // On something low the big drawing stands quietly behind the name.
  const version = art === "giant" && h * free < 0.92 ? 1 : asked;
  const chosen = plan.seat(version);
  const dark = chosen.dark === true;
  let { from = 0.04, to = 0.96, plate, part = 1 } = chosen;
  // Too little room beside the drawing: over it, on a label of its own.
  if ((to - from) * h * free < 0.34 && plate === "none" && (from > 0.04 || to < 0.96)) [from, to, plate, part] = [0.04, 0.96, "box", 1];
  const room = h * free * (to - from);
  const most = plate === "none" ? 0.82 : plate === "band" ? 0.62 : 0.6;
  const k = Math.min(Math.min(w, view) * most, (room * (plate === "none" ? 0.86 : plate === "band" ? 0.5 : 0.74)) / 0.86) * part;
  const x = x0 + w / 2;
  const y = h * (under + free * ((from + to) / 2));
  const seat = { x, y, k, w: k * 1.22, h: k * 0.96, ink: dark ? tones.base : tones.ink, on: dark ? tones.ink : tones.base };
  const p = new Painter(face, tones, sells, seat);
  plan.paint(p, face, tones, version);
  if (face.logo && plate !== "none" && !(plate === "band" && dark)) {
    const z = 1000;
    const edge = (d: (by: number) => string) => { p.add(tones.base, d(0.05), z); p.add(tones.ink, d(0.022), z + 1); p.add(tones.base, d(0.008), z + 2); };
    const r = k * 0.64;
    if (plate === "circle") edge((by) => ring(x, y, r + by));
    else if (plate === "oval") edge((by) => ring(x, y, k * 0.7 + by, 1, k * 0.56 + by));
    else if (plate === "badge") edge((by) => smooth(Array.from({ length: 32 }, (_, i): Point => { const a = (i / 32) * TURN; const s = (r + by) * (i % 2 ? 1 : 1.09); return [x + Math.cos(a) * s, y + Math.sin(a) * s]; })));
    else if (plate === "band") edge((by) => box(x0 - 0.2, y - k * 0.5 - by, w + 0.4, k + 2 * by));
    else edge((by) => box(x - k * 0.62 - by, y - k * 0.52 - by, k * 1.24 + 2 * by, k * 1.04 + 2 * by));
  }
  return { layers: p.layers(), seat };
}

/** Which version still leaves the drink to be seen through clear plastic. */
export const CLEAR: Partial<Record<Art, [Art, number]>> = { leaves: ["leaves", 1], flowers: ["flowers", 2], stars: ["stars", 0], liquid: ["liquid", 1], dots: ["dots", 3], shapes: ["shapes", 2], ribbon: ["ribbon", 3], khayameya: ["khayameya", 1], egypt: ["egypt", 3], waves: ["waves", 0], letters: ["letters", 0], season: ["season", 2], lines: ["lines", 3], scene: ["waves", 0], sun: ["stars", 1], marble: ["waves", 0], palm: ["leaves", 1], sprig: ["sprig", 2], etching: ["lines", 3], giant: ["giant", 0], hem: ["hem", 0], garden: ["garden", 0] };

/** The ways a brand's print can go, as the customer picks them. */
export const WAYS: Record<Brand["way"], [name: string, arts: Art[]]> = {
  mix: ["كله", []],
  shapes: ["أشكال فنية", ["shapes", "waves", "blocks", "arches", "liquid"]],
  nature: ["طبيعة", ["palm", "sprig", "leaves", "flowers", "garden", "marble", "scene", "sun", "stars"]],
  prints: ["نقشات", ["toss", "checks", "stripes", "dots", "ribbon", "lines", "hem", "giant", "etching"]],
  egypt: ["روح مصرية", ["khayameya", "egypt"]],
  season: ["مناسبات", ["season"]],
  letters: ["اسمك نقشة", ["letters"]],
  plain: ["سادة", ["plain"]],
};
/** What suits each style first, when nothing was asked for. */
export const FIRST: Record<Brand["style"], Art[]> = {
  natural: ["sprig", "palm", "etching", "giant", "garden", "hem", "leaves", "marble", "lines", "scene", "flowers", "sun", "arches", "egypt", "toss", "ribbon", "shapes", "stripes", "khayameya", "waves"],
  bold: ["giant", "waves", "shapes", "checks", "letters", "toss", "blocks", "stripes", "liquid", "sun", "dots", "egypt", "arches"],
  retro: ["sun", "waves", "toss", "arches", "checks", "egypt", "flowers", "stripes", "khayameya", "letters", "shapes", "scene"],
  cute: ["toss", "garden", "flowers", "liquid", "checks", "stars", "arches", "waves", "dots", "ribbon", "blocks", "letters", "scene"],
  calm: ["sprig", "garden", "marble", "leaves", "palm", "etching", "scene", "arches", "waves", "flowers", "shapes", "ribbon", "liquid", "egypt", "sun", "lines", "toss", "blocks"],
  luxe: ["hem", "marble", "khayameya", "etching", "palm", "stars", "leaves", "egypt", "lines", "ribbon", "arches", "flowers", "sun", "toss", "liquid", "dots", "letters"],
};
export const ART_NAMES: Record<Art, string> = {
  plain: "سادة", waves: "موج", shapes: "أشكال", leaves: "فروع", flowers: "ورد", scene: "منظر", sun: "شمس", arches: "أقواس", blocks: "بلوكات", stars: "نجوم", liquid: "سايل", toss: "رموز مجالك",
  checks: "مربعات", stripes: "خطوط", dots: "نقط", ribbon: "شريط وإطار", khayameya: "خيامية", egypt: "روح مصرية", season: "مناسبات", lines: "خطوط رفيعة", marble: "رخام", palm: "نخل", sprig: "غصن", etching: "نقش قديم", giant: "رسمة كبيرة", hem: "شرايط تحت", garden: "إطار ورد", letters: "اسمك",
};

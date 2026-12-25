/** Outlines as plain numbers: read any SVG path, move it, measure it, write it. */
export type Seg = ["M" | "L", number, number] | ["Q", number, number, number, number] | ["C", number, number, number, number, number, number] | ["Z"];
/** `[a b c d e f]` as in SVG: x' = ax + cy + e, y' = bx + dy + f. */
export type Matrix = readonly [number, number, number, number, number, number];
export interface Bounds { l: number; t: number; r: number; b: number }

export const IDENTITY: Matrix = [1, 0, 0, 1, 0, 0];
export const times = (m: Matrix, n: Matrix): Matrix => [
  m[0] * n[0] + m[2] * n[1], m[1] * n[0] + m[3] * n[1],
  m[0] * n[2] + m[2] * n[3], m[1] * n[2] + m[3] * n[3],
  m[0] * n[4] + m[2] * n[5] + m[4], m[1] * n[4] + m[3] * n[5] + m[5],
];
export const at = (m: Matrix, x: number, y: number): [number, number] => [m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]];

const COUNT: Record<string, number> = { M: 2, L: 2, H: 1, V: 1, C: 6, S: 4, Q: 4, T: 2, A: 7, Z: 0 };

/** Every SVG path command, as absolute moves, lines and curves. Stops at the first mistake, as browsers do. */
export function parsePath(d: string): Seg[] {
  const segs: Seg[] = [];
  let [x, y, sx, sy, qx, qy] = [0, 0, 0, 0, 0, 0];
  let last = "";
  for (const [, letter = "", args = ""] of d.matchAll(/([a-zA-Z])([^a-zA-Z]*(?:[eE][-+]?\d+[^a-zA-Z]*)*)/g)) {
    const kind = letter.toUpperCase();
    const count = COUNT[kind];
    if (count === undefined) return segs;
    const n = kind === "A" ? arcNumbers(args) : (args.match(/[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?/g) ?? []).map(Number);
    if (n.some((v) => !Number.isFinite(v))) return segs;
    if (count === 0) {
      segs.push(["Z"]);
      [x, y, last] = [sx, sy, "Z"];
      continue;
    }
    if (segs.length === 0 && kind !== "M") return segs;
    for (let i = 0; i + count <= n.length; i += count) {
      const rel = letter !== kind;
      const [ox, oy] = rel ? [x, y] : [0, 0];
      const v = (j: number) => n[i + j] ?? 0;
      const [px, py] = [x, y];
      if (kind === "M" && i === 0) {
        [x, y] = [v(0) + ox, v(1) + oy];
        [sx, sy] = [x, y];
        segs.push(["M", x, y]);
      } else if (kind === "M" || kind === "L") {
        [x, y] = [v(0) + ox, v(1) + oy];
        segs.push(["L", x, y]);
      } else if (kind === "H") {
        x = v(0) + ox;
        segs.push(["L", x, y]);
      } else if (kind === "V") {
        y = v(0) + oy;
        segs.push(["L", x, y]);
      } else if (kind === "C" || kind === "S") {
        const s = kind === "S" ? 0 : 2;
        const smooth = last === "C" || last === "S";
        const [x1, y1] = s ? [v(0) + ox, v(1) + oy] : smooth ? [2 * x - qx, 2 * y - qy] : [x, y];
        [qx, qy] = [v(s) + ox, v(s + 1) + oy];
        [x, y] = [v(s + 2) + ox, v(s + 3) + oy];
        segs.push(["C", x1, y1, qx, qy, x, y]);
      } else if (kind === "Q" || kind === "T") {
        const smooth = last === "Q" || last === "T";
        [qx, qy] = kind === "Q" ? [v(0) + ox, v(1) + oy] : smooth ? [2 * x - qx, 2 * y - qy] : [x, y];
        const s = kind === "Q" ? 2 : 0;
        [x, y] = [v(s) + ox, v(s + 1) + oy];
        segs.push(["Q", qx, qy, x, y]);
      } else {
        [x, y] = [v(5) + ox, v(6) + oy];
        segs.push(...arc(px, py, v(0), v(1), v(2), v(3) !== 0, v(4) !== 0, x, y));
      }
      last = kind;
    }
  }
  return segs;
}

/** Arc flags may be written without spaces: `a8 8 0 0116 0`. */
function arcNumbers(args: string): number[] {
  const out: number[] = [];
  const number = /[\s,]*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)/y;
  const flag = /[\s,]*([01])/y;
  let from = 0;
  for (;;) {
    const read = out.length % 7 === 3 || out.length % 7 === 4 ? flag : number;
    read.lastIndex = from;
    const found = read.exec(args);
    if (!found) return out;
    out.push(Number(found[1]));
    from = read.lastIndex;
  }
}

/** An elliptic arc as cubic curves (SVG 1.1, appendix F.6). */
function arc(x1: number, y1: number, rx: number, ry: number, turn: number, large: boolean, sweep: boolean, x2: number, y2: number): Seg[] {
  if (rx === 0 || ry === 0) return [["L", x2, y2]];
  if (x1 === x2 && y1 === y2) return [];
  const phi = (turn * Math.PI) / 180;
  const [cos, sin] = [Math.cos(phi), Math.sin(phi)];
  const [dx, dy] = [(x1 - x2) / 2, (y1 - y2) / 2];
  const [px, py] = [cos * dx + sin * dy, -sin * dx + cos * dy];
  let [a, b] = [Math.abs(rx), Math.abs(ry)];
  const over = (px / a) ** 2 + (py / b) ** 2;
  if (over > 1) [a, b] = [a * Math.sqrt(over), b * Math.sqrt(over)];
  const below = (a * py) ** 2 + (b * px) ** 2;
  const k = (large === sweep ? -1 : 1) * Math.sqrt(Math.max(0, (a * b) ** 2 / below - 1));
  const [cx, cy] = [(k * a * py) / b, (-k * b * px) / a];
  const [mx, my] = [cos * cx - sin * cy + (x1 + x2) / 2, sin * cx + cos * cy + (y1 + y2) / 2];
  const start = Math.atan2((py - cy) / b, (px - cx) / a);
  let span = Math.atan2((-py - cy) / b, (-px - cx) / a) - start;
  if (sweep && span < 0) span += 2 * Math.PI;
  if (!sweep && span > 0) span -= 2 * Math.PI;
  const steps = Math.max(1, Math.ceil(Math.abs(span) / (Math.PI / 2) - 1e-6));
  const step = span / steps;
  const h = (4 / 3) * Math.tan(step / 4);
  const m: Matrix = [cos * a, sin * a, -sin * b, cos * b, mx, my];
  return Array.from({ length: steps }, (_, i): Seg => {
    const [s, e] = [start + i * step, start + (i + 1) * step];
    const c1 = at(m, Math.cos(s) - h * Math.sin(s), Math.sin(s) + h * Math.cos(s));
    const c2 = at(m, Math.cos(e) + h * Math.sin(e), Math.sin(e) - h * Math.cos(e));
    const end: [number, number] = i === steps - 1 ? [x2, y2] : at(m, Math.cos(e), Math.sin(e));
    return ["C", ...c1, ...c2, ...end];
  });
}

export function transformed(segs: Seg[], m: Matrix): Seg[] {
  return segs.map((s) => {
    if (s[0] === "Z") return s;
    const n = s.slice(1) as number[];
    const out: number[] = [];
    for (let i = 0; i < n.length; i += 2) out.push(...at(m, n[i] ?? 0, n[i + 1] ?? 0));
    return [s[0], ...out] as Seg;
  });
}

/** The exact box of the drawn line, not of the curves' control points. */
export function boundsOf(segs: Seg[]): Bounds {
  const box: Bounds = { l: Infinity, t: Infinity, r: -Infinity, b: -Infinity };
  let from: [number, number] = [0, 0];
  let start: [number, number] = [0, 0];
  const add = (x: number, y: number) => {
    box.l = Math.min(box.l, x);
    box.r = Math.max(box.r, x);
    box.t = Math.min(box.t, y);
    box.b = Math.max(box.b, y);
  };
  for (const s of segs) {
    if (s[0] === "Z") {
      from = start;
      continue;
    }
    const n = s.slice(1) as number[];
    const end: [number, number] = [n.at(-2) ?? 0, n.at(-1) ?? 0];
    if (s[0] === "M") start = end;
    else {
      add(...from);
      // A quadratic curve is the cubic with its control point shared out.
      const c = s[0] === "Q" ? [from[0] + (2 / 3) * (s[1] - from[0]), from[1] + (2 / 3) * (s[2] - from[1]), end[0] + (2 / 3) * (s[1] - end[0]), end[1] + (2 / 3) * (s[2] - end[1])] : s[0] === "C" ? n : null;
      if (c) {
        for (const axis of [0, 1] as const) {
          const [p0, p1, p2, p3] = [from[axis], c[axis] ?? 0, c[axis + 2] ?? 0, end[axis]];
          for (const t of turningPoints(p0, p1, p2, p3)) {
            const v = (1 - t) ** 3 * p0 + 3 * (1 - t) ** 2 * t * p1 + 3 * (1 - t) * t * t * p2 + t ** 3 * p3;
            if (axis === 0) add(v, from[1]);
            else add(from[0], v);
          }
        }
      }
    }
    if (s[0] !== "M") add(...end);
    from = end;
  }
  return box;
}

function turningPoints(p0: number, p1: number, p2: number, p3: number): number[] {
  const [a, b, c] = [-p0 + 3 * p1 - 3 * p2 + p3, 2 * (p0 - 2 * p1 + p2), p1 - p0];
  const roots = Math.abs(a) < 1e-9 ? (Math.abs(b) < 1e-9 ? [] : [-c / b]) : b * b - 4 * a * c < 0 ? [] : [1, -1].map((s) => (-b + s * Math.sqrt(b * b - 4 * a * c)) / (2 * a));
  return roots.filter((t) => t > 0 && t < 1);
}

/** Absolute commands without exponents: the only spelling the server accepts. */
export function pathText(segs: Seg[], digits = 2): string {
  const n = (v: number) => String(Number(v.toFixed(digits)) || 0).replace(/^(-?)0\./, "$1.");
  return segs.map(([c, ...v]) => c + v.map((x, i) => (i > 0 ? " " : "") + n(x)).join("")).join("");
}

/** The outline in a 100 by 100 box, with where that box was. */
export function boxed(segs: Seg[]): { d: string; box: Bounds; w: number; h: number } | null {
  const box = boundsOf(segs);
  if (!Number.isFinite(box.l)) return null;
  // A straight line has no height; give it room so it can be drawn and picked.
  const thin = Math.max(box.r - box.l, box.b - box.t) * 0.005 || 0.01;
  const w = Math.max(box.r - box.l, thin);
  const h = Math.max(box.b - box.t, thin);
  return { d: pathText(transformed(segs, [100 / w, 0, 0, 100 / h, (-box.l * 100) / w, (-box.t * 100) / h])), box, w, h };
}

import { BackSide, CanvasTexture, CatmullRomCurve3, CircleGeometry, CylinderGeometry, DoubleSide, ExtrudeGeometry, Path, RepeatWrapping, Shape as Outline, ShapeGeometry, SphereGeometry, TorusGeometry, TubeGeometry, Vector2, Vector3 } from "three";
import type { BufferGeometry, Material, Texture } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { canvasOf } from "../designs/draw";
import { luminance } from "../designs/model";
import { cords, sackSide } from "./goods";
import type { Kit, P3, Shape } from "./kit";
import { PAPER, TURN, ease, lathe, over, plastic, plate, scatter, sheetOf, sides } from "./kit";
import type { PackCode } from "./packs";
import { mix } from "./world";

/** Bags of film, cloth and net, what goes by post, and what carries bottles. */
export const own = (kit: Kit, roughness = 0.85, more = {}) => kit.plain(({ base }) => base, roughness, { side: DoubleSide, ...more });
const inked = (kit: Kit, roughness = 0.8) => kit.plain(({ ink }) => ink, roughness, { side: DoubleSide });
/** The brand's colour, a little deeper: a flap or a lid beside the print. */
export const deeper = (kit: Kit, roughness = 0.8) => kit.plain(({ base }) => mix(base, luminance(base) > 0.35 ? "#000000" : "#ffffff", 0.09), roughness, { side: DoubleSide });
const lining = (kit: Kit) => kit.plain(({ base }) => (luminance(base) > 0.35 ? "#d9d2c6" : base), 0.95, { side: BackSide });
export const steel = (kit: Kit) => kit.plain("#c9cccf", 0.28, { metalness: 1, envMapIntensity: 1.3 });
const both = (kit: Kit, shape: BufferGeometry, material: Material) => { for (const turn of [0, Math.PI]) kit.add(shape, material).rotation.y = turn; };

/** A flat band along a line, its face to the front. */
export function band(points: P3[], width: number): BufferGeometry {
  const line = new CatmullRomCurve3(points.map((p) => new Vector3(...p)), false, "centripetal");
  return sheetOf(2, 56, (u, v) => {
    const [p, t] = [line.getPoint(v), line.getTangent(v)];
    const long = Math.hypot(t.x, t.y) || 1;
    return [p.x + ((u - 0.5) * width * t.y) / long, p.y - ((u - 0.5) * width * t.x) / long, p.z];
  });
}
type Front = (x: number, y: number) => number;
/** Two loops standing over an open bag. `low`: how far down its sides they are sewn. */
function loops(kit: Kit, front: Front, h: number, half: number, up: number, low: number, width: number, material: Material): void {
  for (const s of [1, -1]) {
    const z = (y: number) => s * (front(half, Math.min(y, h)) + 0.014) * (y > h ? 1 - (0.45 * (y - h)) / up : 1);
    const down = low > 0.5 ? [h - low * 0.66, h - low * 0.33] : [];
    const rise: [number, number][] = [[half, h - low], ...down.map((y): [number, number] => [half, y]), [half, h], [half * 0.97, h + up * 0.45], [half * 0.68, h + up * 0.88]];
    kit.add(band([...rise.map(([x, y]): P3 => [-x, y, z(y)]), [0, h + up, z(h + up)], ...rise.reverse().map(([x, y]): P3 => [x, y, z(y)])], width), material);
  }
}
/** Cloth or board with four printed sides, standing open. */
function carry(kit: Kit, l: number, w: number, h: number, bulge = 0.06, narrow = 1): Front {
  const deep = (v: number) => (w / 2) * (narrow + (1 - narrow) * ease(0, 0.85, v));
  const swell = (v: number) => 0.3 + 0.7 * Math.sin(Math.PI * v);
  const front: Front = (x, y) => deep(1 - y / h) + bulge * Math.cos((x / l) * Math.PI) * swell(1 - y / h);
  const wide = sheetOf(20, 24, (u, v) => { const [x, y] = [(u - 0.5) * l, h * (1 - v)]; return [x, y, front(x, y)]; });
  const end = sheetOf(10, 24, (u, v) => [l / 2 + bulge * 0.5 * Math.sin(Math.PI * u) * (swell(v) - 0.6), h * (1 - v), (0.5 - u) * 2 * deep(v)]);
  const back = lining(kit);
  for (const [side, shape, turn] of [["front", wide, 0], ["back", wide, Math.PI], ["right", end, 0], ["left", end, Math.PI]] as const) {
    kit.add(shape, kit.printed(side)).rotation.y = turn;
    kit.add(shape, back).rotation.y = turn;
  }
  kit.footprint(false);
  return front;
}
/** Cord sewn along the edges of the front and the back. */
function piping(kit: Kit, front: Front, l: number, h: number, material: Material): void {
  const [x, y] = [l / 2, h - 0.01];
  const points: P3[] = [[-x, y, 0], [-x, h / 2, 0], [-x, 0.03, 0], [0, 0.03, 0], [x, 0.03, 0], [x, h / 2, 0], [x, y, 0], [0, y, 0]];
  const line = new CatmullRomCurve3(points.map(([a, b]) => new Vector3(a, b, front(a, b))), true, "catmullrom", 0.02);
  both(kit, new TubeGeometry(line, 160, 0.026, 8, true), material);
}

/** A flat piece cut to an outline, with the print where it belongs on a side `l` by `h`. */
export function cut(outline: Outline, l: number, h: number, z: number): BufferGeometry {
  const made = new ShapeGeometry(outline, 20);
  const [place, uv] = [made.getAttribute("position"), made.getAttribute("uv")];
  for (let i = 0; i < place.count; i++) uv.setXY(i, place.getX(i) / l + 0.5, place.getY(i) / h);
  return made.translate(0, 0, z);
}
const slot = (y: number, half: number, r: number) => {
  const hole = new Path();
  hole.moveTo(-half, y - r);
  hole.absarc(half, y, r, -Math.PI / 2, Math.PI / 2, false);
  hole.absarc(-half, y, r, Math.PI / 2, Math.PI * 1.5, false);
  return hole;
};
export const panel = (l: number, y0: number, h: number, ...holes: Path[]) => {
  const made = new Outline([new Vector2(-l / 2, y0), new Vector2(l / 2, y0), new Vector2(l / 2, h), new Vector2(-l / 2, h)]);
  made.holes.push(...holes);
  return made;
};
/** The two handles of a carryout bag, cut from the bag itself. */
function vest(l: number, y0: number, h: number, strap: number): Outline {
  const [x, dip] = [l / 2, y0 + 0.06];
  const made = new Outline();
  made.moveTo(-x, y0);
  made.lineTo(x, y0);
  made.lineTo(x * 0.97, h);
  made.lineTo(x * 0.97 - strap, h);
  made.bezierCurveTo(x - strap * 1.1, dip + (h - dip) * 0.3, x - strap * 1.5, dip, x * 0.3, dip);
  made.lineTo(-x * 0.3, dip);
  made.bezierCurveTo(-x + strap * 1.5, dip, -x + strap * 1.1, dip + (h - dip) * 0.3, -x * 0.97 + strap, h);
  made.lineTo(-x * 0.97, h);
  made.closePath();
  return made;
}
/** A soft bag, sealed flat at the top, whose upper part is cut to an outline. */
export function soft(kit: Kit, l: number, w: number, h: number, top: Outline, y0: number, film?: Material): void {
  const v0 = 1 - y0 / h;
  const body = sheetOf(40, 40, (u, k) => {
    const v = v0 + k * (1 - v0);
    const across = Math.max(0, Math.sin(Math.PI * u)) ** 0.5;
    const crease = 0.018 * across * Math.min(1, k * 4) * (Math.sin(u * 23 + v * 9) + Math.sin(u * 11 - v * 17));
    return [(u - 0.5) * l * (1 - 0.04 * Math.sin(k * Math.PI)), h * (1 - v), 0.012 + (w / 2) * ease(0, film ? 0.4 : 0.75, k) * across + crease];
  }, (u, k) => [u, v0 + k * (1 - v0)]);
  const head = cut(top, l, h, 0.012);
  for (const [side, turn] of [["front", 0], ["back", Math.PI]] as const) {
    const skin = kit.printed(side);
    for (const shape of [body, head]) {
      if (film) {
        over(kit.add(shape, film), 2).rotation.y = turn;
        over(kit.add(shape, skin), 3).rotation.y = turn;
      } else {
        kit.add(shape, skin).rotation.y = turn;
        kit.add(shape, own(kit, 0.45, { side: BackSide })).rotation.y = turn;
      }
    }
  }
  kit.footprint(false, l * 0.95, w);
}

/** Filled and sealed all round. */
export function pillow(kit: Kit, l: number, w: number, h: number, seam: number, shut: number, quilted = 0): void {
  const side = sheetOf(48, 48, (u, v) => {
    const inward = (k: number) => Math.min(1, Math.max(0, (k - seam) / (1 - 2 * seam)));
    const full = (Math.max(0, Math.sin(Math.PI * inward(u))) * Math.max(0, Math.sin(Math.PI * Math.max(0, (inward(v) - shut) / (1 - shut))))) ** 0.36;
    const lines = 0.012 * full * (Math.sin(u * 15 + v * 9) + Math.sin(u * 6 - v * 19)) + quilted * full * Math.abs(Math.sin(u * 34) * Math.sin(v * 44));
    return [(u - 0.5) * l * (1 - 0.02 * full), h * (1 - v), 0.008 + (w / 2) * full + lines];
  });
  kit.add(side, kit.printed("front"));
  kit.add(side, kit.printed("back")).rotation.y = Math.PI;
  kit.footprint(false, l * 0.95, Math.max(w, 0.3));
}
/** The flap folded over the front, `inset` narrower at its edge. */
function flap(kit: Kit, l: number, h: number, tall: number, inset: number, z: number): void {
  const shape = sheetOf(24, 10, (u, v) => [(u - 0.5) * (l + 0.01 - inset * 2 * v * v), h + 0.012 - tall * v, 0.03 + z * v * v * Math.max(0, Math.sin(Math.PI * u)) ** 0.4]);
  kit.add(shape, deeper(kit));
  kit.add(new RoundedBoxGeometry(l + 0.01, 0.03, 0.05, 2, 0.012), deeper(kit)).position.y = h;
}

// ───────────── what is inside ─────────────

/** Fruit heaped in a bag: rows that settle between each other. */
export function fruit(kit: Kit, l: number, w: number, h: number, r: number, colors: string[], round = false): void {
  const next = scatter(17);
  const skins = colors.map((c) => kit.plain(c, 0.58, { bumpMap: kit.grain, bumpScale: 2 }));
  const one = colors === APPLES ? lathe([[0.001, r * 0.72], [r * 0.2, r * 0.84], [r * 0.5, r * 0.92], [r * 0.86, r * 0.62], [r, r * 0.12], [r * 0.9, -r * 0.45], [r * 0.6, -r * 0.88], [r * 0.25, -r * 0.93], [0.001, -r * 0.84]], 28) : new SphereGeometry(r, 26, 18);
  const [stalk, wood] = [new CylinderGeometry(0.014, 0.018, r * 0.45, 8), kit.plain("#5b3f26", 0.9)];
  const [cols, deep] = [Math.max(1, Math.floor(l / (r * 2))), Math.max(1, Math.floor(w / (r * 1.8)))];
  for (let j = 0, y = r; y + r * 0.6 < h; j++, y += r * 1.62)
    for (let k = 0; k < deep; k++)
      for (let i = 0; i < cols - (j % 2); i++) {
        const x = (i + (j % 2 ? 1 : 0.5) - cols / 2) * r * 2;
        const z = (k + 0.5 - deep / 2) * r * 1.8;
        if (round && (x / (l / 2)) ** 2 + ((y - h / 2) / (h / 2)) ** 2 > 1.05) continue;
        const mesh = kit.add(one, skins[Math.floor(next() * skins.length)] as Material);
        mesh.position.set(x + (next() - 0.5) * r * 0.25, y + (next() - 0.5) * r * 0.2, z);
        mesh.scale.setScalar(0.93 + next() * 0.09);
        if (colors === APPLES) {
          const stem = kit.add(stalk, wood);
          stem.position.copy(mesh.position).y += r * 0.98;
          stem.rotation.z = (next() - 0.5) * 0.9;
        }
      }
}
export const ORANGES = ["#f28a1c", "#f59b2e", "#ea7d14"];
const APPLES = ["#c62f2a", "#d8473a", "#8fb23c"];
/** Leaves of salad, filling a bag. */
function greens(kit: Kit, l: number, w: number, h: number): void {
  const next = scatter(29);
  const colors = ["#4f8f2e", "#74ad3f", "#356e25", "#8dbf52"].map((c) => kit.plain(c, 0.55, { side: DoubleSide }));
  const leaves = [0, 1, 2].map((n) => sheetOf(48, 8, (u, v) => {
    const [a, k] = [u * TURN, 1 - v];
    const frill = 1 + 0.13 * Math.sin(a * 7 + n);
    return [0.33 * k * frill * Math.cos(a), 0.22 * k * frill * Math.sin(a), 0.07 * k * k + 0.03 * k * Math.sin(a * 5 + n * 2)];
  }));
  for (let i = 0; i < 150; i++) {
    const [u, v] = [next() * 2 - 1, next()];
    const mesh = kit.add(leaves[i % 3] as BufferGeometry, colors[i % 4] as Material);
    mesh.position.set(u * (l / 2 - 0.4), 0.25 + v * (h - 0.35), (next() - 0.6) * w * 0.6 * (1 - u * u * 0.7));
    mesh.rotation.set((next() - 0.5) * 0.7, (next() - 0.5) * 0.7, next() * 6);
  }
}
const DRINKS = ["#d9691f", "#8c2738", "#d8a326", "#5f8a35", "#b8452c", "#e0952d"];
/** A glass bottle of juice, standing on the ground. */
function drink(kit: Kit, x: number, z: number, r: number, h: number, color: string): void {
  const glass = kit.plain(color, 0.12, { clearcoat: 1, clearcoatRoughness: 0.05 });
  kit.add(lathe([[0.001, 0.02], [r, 0.02], [r, h * 0.56], [r * 0.93, h * 0.63], [r * 0.45, h * 0.77], [r * 0.38, h * 0.82], [r * 0.38, h * 0.93]], 36), glass).position.set(x, 0, z);
  const cap = kit.add(new CylinderGeometry(r * 0.46, r * 0.46, h * 0.07, 28), kit.plain("#e9e4da", 0.35, { metalness: 0.4 }));
  cap.position.set(x, h * 0.955, z);
}

// ───────────── carriers, nets and what hangs ─────────────

/** A board box for bottles, with a handle cut in its middle wall. */
const bottles = (cols: number, rows: number): Shape => (kit, l, w, h) => {
  sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h }, 0, 1, undefined, true);
  const r = Math.min(l / cols, w / rows) * 0.43;
  const tall = h + r * 2.1;
  for (let i = 0; i < cols; i++) for (let j = 0; j < rows; j++) drink(kit, ((i + 0.5) / cols - 0.5) * l, ((j + 0.5) / rows - 0.5) * w, r, tall, DRINKS[(i * 2 + j) % DRINKS.length] ?? "#d9691f");
  const board = own(kit);
  const [rise, top] = [h + r * 1.1, tall + 0.62];
  const x = l / 2;
  const shape = new Outline();
  shape.moveTo(-x, 0.02);
  shape.lineTo(x, 0.02);
  shape.lineTo(x, rise);
  shape.bezierCurveTo(x, rise + (top - rise) * 0.45, x * 0.84, top - 0.16, x * 0.72, top - 0.06);
  shape.quadraticCurveTo(x * 0.66, top, x * 0.56, top);
  shape.lineTo(-x * 0.56, top);
  shape.quadraticCurveTo(-x * 0.66, top, -x * 0.72, top - 0.06);
  shape.bezierCurveTo(-x * 0.84, top - 0.16, -x, rise + (top - rise) * 0.45, -x, rise);
  shape.closePath();
  shape.holes.push(slot(top - 0.27, Math.min(x * 0.36, 0.42), 0.12));
  const z = rows > 1 ? 0 : -w / 2 + 0.02;
  kit.add(new ExtrudeGeometry(shape, { depth: 0.03, bevelEnabled: false, curveSegments: 20 }), board).position.z = z - 0.015;
  // The ends climb to the handle.
  for (const s of [1, -1]) {
    const wing = sheetOf(1, 1, (u, v) => [s * x, h + (rise - h) * (1 - v), z + (u - 0.5) * 2 * (w / 2) * (v ? 1 : 0.06) - (v ? z : 0)]);
    kit.add(wing, board);
  }
  for (let i = 1; i < cols; i++) kit.add(new RoundedBoxGeometry(0.03, h * 0.9, w * 0.96, 1, 0.005), board).position.set((i / cols - 0.5) * l, h * 0.52, 0);
  kit.footprint(false);
};

let net: Texture | undefined;
function netting(): Texture {
  if (net) return net;
  const [canvas, ctx] = canvasOf(128, 128);
  if (ctx) {
    ctx.fillStyle = "#000";
    ctx.fillRect(0, 0, 128, 128);
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = 17;
    for (const [a, b] of [[0, 128], [128, 0]] as const) for (const by of [-128, 0, 128]) {
      ctx.beginPath();
      ctx.moveTo(a + by, 0);
      ctx.lineTo(b + by, 128);
      ctx.stroke();
    }
  }
  net = new CanvasTexture(canvas);
  net.wrapS = net.wrapT = RepeatWrapping;
  net.repeat.set(15, 18);
  net.anisotropy = 4;
  return net;
}
/** A net with a cord, and the printed card sewn on it: the pack's size is the card's. */
const mesh = (color: string | null, fruits: string[]): Shape => (kit, l, _w, h) => {
  const [L, W, H] = [2.5, 1.7, 3.1];
  const thread = kit.plain(color === null ? ({ ink, base }) => (luminance(ink) > 0.8 ? base : ink) : color, 0.6, { alphaMap: netting(), alphaTest: 0.42, side: DoubleSide });
  both(kit, sackSide(L, W, H), thread);
  fruit(kit, L * 0.94, W * 0.82, H * 0.78, 0.36, fruits, true);
  cords(kit, L, H);
  const card = sheetOf(12, 4, (u, v) => [(u - 0.5) * l, H * 0.4 + (0.5 - v) * h, W / 2 + 0.045 - 0.16 * (2 * u - 1) ** 2]);
  kit.add(card, kit.printed("front"));
  kit.add(card, kit.plain(PAPER, 0.9, { side: BackSide }));
  kit.footprint(false, L * 0.9, W * 0.9);
};

/** The outline of a cover for clothes: shoulders under a hanger. */
function shoulders(l: number, h: number): Outline {
  const x = l / 2;
  const made = new Outline();
  made.moveTo(-x * 0.96, 0);
  made.lineTo(x * 0.96, 0);
  made.lineTo(x, h * 0.78);
  made.bezierCurveTo(x, h * 0.9, x * 0.72, h * 0.93, x * 0.16, h);
  made.lineTo(-x * 0.16, h);
  made.bezierCurveTo(-x * 0.72, h * 0.93, -x, h * 0.9, -x, h * 0.78);
  made.closePath();
  return made;
}
function hook(kit: Kit, h: number): void {
  const line = new CatmullRomCurve3([[0, -0.1], [0, 0.18], [0.02, 0.3], [0.2, 0.42], [0.24, 0.62], [0.06, 0.76], [-0.13, 0.66], [-0.17, 0.54]].map(([x = 0, y = 0]) => new Vector3(x, h + y, 0)));
  kit.add(new TubeGeometry(line, 60, 0.028, 10), steel(kit));
}
function zip(kit: Kit, from: P3, to: P3): void {
  const line = kit.add(new TubeGeometry(new CatmullRomCurve3([new Vector3(...from), new Vector3(...to)]), 2, 0.034, 8), kit.plain("#3a3634", 0.6));
  line.castShadow = false;
  const pull = kit.add(new RoundedBoxGeometry(0.06, 0.2, 0.03, 2, 0.01), steel(kit));
  pull.position.set(from[0], from[1] - 0.1, from[2] + 0.03);
}
/** A quilted lid closed by a zip. */
function lidded(kit: Kit, l: number, w: number, h: number): void {
  const top = kit.add(new RoundedBoxGeometry(l * 1.02, 0.2, w * 1.03, 5, 0.09), deeper(kit, 0.9));
  top.position.y = h + 0.04;
  kit.add(new RoundedBoxGeometry(l * 1.028, 0.045, w * 1.045, 3, 0.02), kit.plain("#34302e", 0.6)).position.y = h - 0.035;
  kit.add(new RoundedBoxGeometry(0.06, 0.22, 0.03, 2, 0.01), steel(kit)).position.set(l * 0.12, h - 0.14, w * 0.53);
}
const tissue = (kit: Kit, l: number, w: number, y: number, up = 0.05) =>
  kit.add(sheetOf(34, 26, (u, v) => [(u - 0.5) * l, y + up * (Math.sin(u * 9 + v * 5) * Math.sin(v * 11 + u * 3) + 0.6 * Math.sin(u * 21 - v * 6)), (v - 0.5) * w]), kit.plain("#fbf6ee", 0.92, { side: DoubleSide }));

export const BAGS: Partial<Record<PackCode, Shape>> = {
  // Film.
  diecut_bag: (kit, l, w, h) => { soft(kit, l, w, h, panel(l, h * 0.76, h, slot(h * 0.89, l * 0.13, 0.13)), h * 0.76); },
  wave_bag: (kit, l, w, h) => {
    const [y0, x] = [h * 0.74, l / 2];
    const top = new Outline();
    top.moveTo(-x, y0);
    top.lineTo(x, y0);
    top.lineTo(x, h * 0.9);
    top.bezierCurveTo(x * 0.72, h * 0.88, x * 0.62, h, 0, h);
    top.bezierCurveTo(-x * 0.62, h, -x * 0.72, h * 0.88, -x, h * 0.9);
    top.closePath();
    const hole = new Path();
    hole.moveTo(-l * 0.17, h * 0.88);
    hole.bezierCurveTo(-l * 0.1, h * 0.945, l * 0.1, h * 0.945, l * 0.17, h * 0.88);
    hole.bezierCurveTo(l * 0.18, h * 0.845, l * 0.12, h * 0.845, l * 0.07, h * 0.865);
    hole.bezierCurveTo(l * 0.03, h * 0.878, -l * 0.03, h * 0.878, -l * 0.07, h * 0.865);
    hole.bezierCurveTo(-l * 0.12, h * 0.845, -l * 0.18, h * 0.845, -l * 0.17, h * 0.88);
    top.holes.push(hole);
    soft(kit, l, w, h, top, y0);
  },
  tshirt_bag: (kit, l, w, h) => { soft(kit, l, w, h, vest(l, h * 0.66, h, l * 0.21), h * 0.66); },
  frost_bag: (kit, l, w, h) => {
    for (const [i, color] of ["#e8ded0", "#c9b8a4", "#efe9df"].entries()) kit.add(new RoundedBoxGeometry(l * 0.78, 0.34, w * 0.62, 4, 0.12), kit.plain(color, 0.95)).position.y = 0.24 + i * 0.35;
    soft(kit, l, w, h, panel(l, h * 0.78, h), h * 0.78, plastic(kit, 0.42, 0.5));
    loops(kit, () => 0.02, h, l * 0.17, 0.6, 0.26, 0.13, inked(kit, 0.45));
  },
  // Cloth.
  tote: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.1, 0.55);
    loops(kit, front, h, l * 0.2, 1.25, 0.32, 0.14, own(kit, 0.95));
  },
  market_tote: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.05);
    loops(kit, front, h, l * 0.24, 0.85, 0.3, 0.17, inked(kit, 0.9));
    piping(kit, front, l, h, inked(kit, 0.9));
  },
  jute_bag: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.04);
    const trim = kit.plain("#efe5d2", 0.95, { side: DoubleSide });
    piping(kit, front, l, h, trim);
    loops(kit, front, h, l * 0.17, 0.62, 0.24, 0.1, trim);
  },
  felt_bag: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.03, 0.85);
    loops(kit, front, h, l * 0.15, 0.7, 0.3, 0.2, deeper(kit, 1));
  },
  rope_tote: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.07, 0.75);
    const [rope, eye] = [kit.plain("#f1e8d8", 0.95), steel(kit)];
    for (const s of [1, -1]) {
      const [half, y] = [l * 0.19, h - 0.28];
      const z = s * (front(half, y) + 0.03);
      const points = [[-half, y - 0.1, z], [-half, y, z], [-half, h + 0.3, z], [-half * 0.7, h + 0.85, z * 0.8], [0, h + 1.02, z * 0.7], [half * 0.7, h + 0.85, z * 0.8], [half, h + 0.3, z], [half, y, z], [half, y - 0.1, z]];
      kit.add(new TubeGeometry(new CatmullRomCurve3(points.map(([a = 0, b = 0, c = 0]) => new Vector3(a, b, c))), 80, 0.045, 10), rope);
      for (const x of [-half, half]) {
        kit.add(new TorusGeometry(0.085, 0.022, 10, 28), eye).position.set(x, y, z - s * 0.01);
        kit.add(new SphereGeometry(0.075, 14, 10), rope).position.set(x, y - 0.13, z);
      }
    }
  },
  zip_tote: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.06, 0.8);
    kit.add(plate(l / 2, (w / 2) * 0.82, h - 0.03), deeper(kit, 0.95));
    kit.add(new RoundedBoxGeometry(l * 0.98, 0.03, 0.05, 2, 0.01), kit.plain("#34302e", 0.6)).position.y = h - 0.02;
    kit.add(new RoundedBoxGeometry(0.24, 0.03, 0.07, 2, 0.01), steel(kit)).position.set(l * 0.47, h, 0);
    loops(kit, front, h, l * 0.2, 0.9, 0.26, 0.15, inked(kit, 0.9));
  },
  fold_tote: (kit, l, w, h) => {
    soft(kit, l, w, h, vest(l, h * 0.68, h, l * 0.19), h * 0.68);
    // Its own little pocket, folded away in it.
    const pocket = kit.add(new RoundedBoxGeometry(0.62, 0.78, 0.2, 5, 0.09), deeper(kit, 0.8));
    pocket.position.set(l * 0.62, 0.39, w * 0.2);
    pocket.rotation.y = -0.4;
    kit.add(new TorusGeometry(0.1, 0.018, 8, 24), inked(kit)).position.set(l * 0.62, 0.86, w * 0.2);
  },
  boutique: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.01, 0.94);
    loops(kit, front, h, l * 0.15, 0.78, 0.2, 0.17, kit.plain(({ ink }) => ink, 0.42, { side: DoubleSide, sheen: 0.6 }));
    for (const s of [1, -1]) kit.add(sheetOf(30, 8, (u, v) => [(u - 0.5) * l * 0.9, h - 0.2 + (0.2 + 0.13 * Math.abs(Math.sin(u * 9 + s))) * (1 - v), s * w * 0.14 + 0.05 * Math.sin(u * 19 + s)]), kit.plain("#fdf8f1", 0.95, { side: DoubleSide }));
  },
  // Kept cold.
  cooler_bag: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.05);
    lidded(kit, l, w, h);
    const strap = inked(kit, 0.9);
    loops(kit, (x, y) => front(x, y) + 0.02, h, l * 0.34, 0.95, h * 0.94, 0.2, strap);
    const grip = kit.add(new CylinderGeometry(0.1, 0.1, 0.6, 20), strap);
    grip.rotation.z = Math.PI / 2;
    grip.position.y = h + 0.94;
  },
  lunch_bag: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.07);
    lidded(kit, l, w, h);
    loops(kit, (x, y) => front(x, y) + 0.02, h, l * 0.2, 0.6, 0.22, 0.13, inked(kit, 0.9));
  },
  // By post.
  paper_mailer: (kit, l, w, h) => { pillow(kit, l, w, h, 0.01, 0.14); flap(kit, l, h, h * 0.15, 0, 0.05); },
  padded_mailer: (kit, l, w, h) => { pillow(kit, l, w, h, 0.045, 0.1, 0.022); flap(kit, l, h, h * 0.13, 0, 0.07); },
  envelope: (kit, l, w, h) => {
    pillow(kit, l, w, h, 0.005, 0.26);
    flap(kit, l, h, h * 0.27, l * 0.05, 0.05);
  },
  handle_mailer: (kit, l, w, h) => {
    soft(kit, l, w, h, panel(l, h * 0.8, h, slot(h * 0.92, l * 0.14, 0.1)), h * 0.8);
    const lip = kit.add(new RoundedBoxGeometry(l * 1.004, 0.035, 0.03, 2, 0.01), deeper(kit, 0.5));
    lip.position.set(0, h * 0.845, 0.02);
  },
  // Bottles.
  carrier_two: bottles(2, 1),
  carrier_four: bottles(2, 2),
  carrier_six: bottles(3, 2),
  bottle_tote: (kit, l, w, h) => {
    for (const s of [1, -1]) drink(kit, s * l * 0.24, 0, l * 0.19, h * 1.14, DRINKS[s > 0 ? 0 : 1] ?? "#d9691f");
    const front = carry(kit, l, w, h, 0.05, 0.95);
    loops(kit, front, h, l * 0.2, 0.85, 0.24, 0.13, inked(kit, 0.9));
  },
  // For the market.
  produce_bag: (kit, l, w, h) => {
    fruit(kit, l * 0.84, w * 0.6, h * 0.42, 0.36, APPLES);
    soft(kit, l, w, h, panel(l, h * 0.78, h, slot(h * 0.91, l * 0.14, 0.12)), h * 0.78, plastic(kit, 0.2, 0.08));
  },
  produce_roll: (kit, l, w, h) => {
    const [r, long] = [0.62, l * 1.1];
    const tint = ({ ink }: { ink: string }) => mix("#ffffff", ink, 0.22);
    const roll = kit.add(new CylinderGeometry(r, r, long, 56), kit.plain(tint, 0.35, { clearcoat: 0.5, bumpMap: kit.grain, bumpScale: 3 }));
    roll.rotation.z = Math.PI / 2;
    roll.position.set(-l * 0.95, r, 0.1);
    roll.rotation.y = 0.5;
    for (const s of [1, -1]) {
      const end = roll.position.x + (s * long) / 2;
      const core = kit.add(new CircleGeometry(0.2, 32), kit.plain("#b78f62", 0.9));
      core.position.set(end + s * 0.004, r, -0.75);
      core.rotation.y = (s * Math.PI) / 2;
      const hole = kit.add(new CircleGeometry(0.15, 32), kit.plain("#2b211b", 0.95));
      hole.position.set(end + s * 0.007, r, -0.75);
      hole.rotation.y = (s * Math.PI) / 2;
    }
    soft(kit, l, w, h, panel(l, h * 0.9, h), h * 0.9, kit.plain(tint, 0.3, { transparent: true, opacity: 0.66, depthWrite: false, side: DoubleSide }));
  },
  greens_bag: (kit, l, w, h) => {
    greens(kit, l * 0.94, w, h * 0.7);
    const side = sheetOf(44, 44, (u, v) => {
      const full = (Math.max(0, Math.sin(Math.PI * u)) * Math.max(0, Math.sin(Math.PI * Math.min(1, v * 1.08 - 0.06)))) ** 0.45;
      return [(u - 0.5) * l * (1 - 0.04 * full), h * (1 - v), 0.006 + (w / 2 + 0.06) * full + 0.016 * full * (Math.sin(u * 19 + v * 7) + Math.sin(u * 8 - v * 21))];
    });
    const film = plastic(kit, 0.17, 0.06);
    for (const [name, turn] of [["front", 0], ["back", Math.PI]] as const) {
      over(kit.add(side, film), 2).rotation.y = turn;
      over(kit.add(side, kit.printed(name)), 3).rotation.y = turn;
    }
    kit.footprint(false, l * 0.95, w);
  },
  net_sack: mesh(null, ORANGES),
  net_bag: mesh("#f3ead9", APPLES),
  window_bag: (kit, l, w, h) => {
    const front = carry(kit, l, w, h, 0.02, 0.9);
    const [half, low, high] = [l * 0.34, h * 0.07, h * 0.36];
    const z = front(0, h * 0.2) + 0.006;
    const at = (shape: BufferGeometry, material: Material, y: number, by: number) => { const m = kit.add(shape, material); m.position.set(0, y, z + by); m.castShadow = false; return m; };
    at(new RoundedBoxGeometry(half * 2 + 0.05, high - low + 0.05, 0.012, 2, 0.005), deeper(kit), (low + high) / 2, 0);
    at(new RoundedBoxGeometry(half * 2, high - low, 0.012, 2, 0.005), kit.plain("#3c2d20", 0.95), (low + high) / 2, 0.004);
    // What shows behind the window, pressed against it.
    const [skins, r] = [ORANGES.map((c) => kit.plain(c, 0.45, { bumpMap: kit.grain, bumpScale: 1.4 })), (high - low) / 4.1];
    const n = Math.floor((half * 2) / (r * 2));
    for (let j = 0; j < 2; j++) for (let i = 0; i < n; i++) {
      const orange = at(new SphereGeometry(r, 24, 16), skins[(i + j * 2) % 3] as Material, low + r * (1.05 + j * 1.95), 0.012);
      orange.position.x = (i + 0.5 - n / 2) * ((half * 2) / n);
      orange.scale.z = 0.16;
    }
    over(at(new RoundedBoxGeometry(half * 2, high - low, 0.01, 2, 0.004), plastic(kit, 0.16, 0.05), (low + high) / 2, r * 0.16 + 0.03), 4);
    const hole = kit.plain("#3a2b20", 0.95);
    for (const s of [1, -1]) for (let i = 0; i < 4; i++) at(new CircleGeometry(0.035, 18), hole, h * (0.46 + i * 0.1), 0.004).position.x = s * l * 0.45;
  },
  wicket_bags: (kit, l, w, h) => {
    const wire = steel(kit);
    kit.add(new RoundedBoxGeometry(l * 1.02, h * 0.99, 0.05, 2, 0.02), kit.plain(PAPER, 0.8)).position.set(0, h * 0.5, -w * 0.5);
    const film = plastic(kit, 0.2, 0.08);
    for (let i = 0; i < 6; i++) over(kit.add(sheetOf(16, 16, (u, v) => [(u - 0.5) * l, h * (1 - v), (i / 6 - 0.5) * w + 0.05 * (1 + i * 0.2) * v * v + 0.012 * Math.sin(u * 9 + v * 8 + i)]), film), 2);
    const face = sheetOf(20, 20, (u, v) => [(u - 0.5) * l, h * (1 - v), w * 0.5 + 0.12 * v * v + 0.016 * Math.sin(u * 9 + v * 8)]);
    over(kit.add(face, film), 3);
    over(kit.add(face, kit.printed("front")), 4);
    over(kit.add(sheetOf(1, 1, (u, v) => [(0.5 - u) * l, h * (1 - v), -w * 0.5 - 0.03]), kit.printed("back")), 3);
    for (const x of [-l * 0.27, l * 0.27]) {
      const line = new CatmullRomCurve3([[x, h * 0.93, -w * 0.62], [x, h * 0.93, w * 0.56], [x, h * 0.97, w * 0.66], [x, h * 1.08, w * 0.66]].map(([a = 0, b = 0, c = 0]) => new Vector3(a, b, c)));
      kit.add(new TubeGeometry(line, 30, 0.028, 10), wire);
      kit.add(new TorusGeometry(0.055, 0.012, 8, 24), wire).position.set(x, h * 0.93, w * 0.5 + 0.01);
    }
    kit.footprint(false, l, w * 1.4);
  },
  zip_clear: (kit, l, w, h) => {
    for (const [i, color] of ["#e6b8a8", "#a9bfa0", "#e9d3a1"].entries()) {
      const [x, r, tall] = [(i - 1) * l * 0.27, l * 0.1, h * (0.36 + (i % 2) * 0.1)];
      kit.add(new CylinderGeometry(r, r, tall, 32), kit.plain(color, 0.4, { clearcoat: 0.4 })).position.set(x, tall / 2 + 0.03, 0);
      kit.add(new CylinderGeometry(r * 0.7, r * 0.7, 0.18, 28), kit.plain("#f6f1e8", 0.4)).position.set(x, tall + 0.11, 0);
    }
    soft(kit, l, w, h, panel(l, h * 0.88, h), h * 0.88, plastic(kit, 0.2, 0.08));
    const trim = inked(kit, 0.6);
    kit.add(new RoundedBoxGeometry(l * 1.02, 0.16, 0.09, 3, 0.03), trim).position.y = h;
    kit.add(new RoundedBoxGeometry(0.09, 0.24, 0.05, 2, 0.015), steel(kit)).position.set(l * 0.38, h - 0.13, 0.07);
    const ring = kit.add(new TorusGeometry(0.2, 0.035, 10, 36), trim);
    ring.position.set(-l * 0.5 - 0.12, h - 0.12, 0);
  },
  // Boxes and covers for clothes.
  open_box: (kit, l, w, h) => {
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h }, 0, 1, undefined, true);
    kit.add(new RoundedBoxGeometry(l * 0.88, 0.2, w * 0.86, 4, 0.08), kit.plain("#e8dccb", 0.95)).position.y = h * 0.62;
    tissue(kit, l * 0.97, w * 0.95, h * 0.84);
    const lean = 0.22;
    const lid = (lift: number) => sheetOf(1, 1, (u, v) => [(u - 0.5) * l, h + w * (1 - v) * Math.cos(lean) + 0.02, -w / 2 - w * (1 - v) * Math.sin(lean) + lift]);
    kit.add(lid(0.016), kit.printed("top"));
    kit.add(lid(-0.016), deeper(kit));
    const edge = kit.add(new RoundedBoxGeometry(l * 1.012, w * 1.01, 0.03, 2, 0.01), own(kit));
    edge.position.set(0, h + (w / 2) * Math.cos(lean) + 0.02, -w / 2 - (w / 2) * Math.sin(lean) - 0.004);
    edge.rotation.x = -lean;
    kit.footprint(false);
  },
  band_box: (kit, l, w, h) => {
    const seam = 0.6;
    sides(kit, { x: l * 0.485, z: w * 0.485, y: 0 }, { x: l * 0.485, z: w * 0.485, y: h * seam }, 1 - seam, 1);
    sides(kit, { x: l / 2, z: w / 2, y: h * seam }, { x: l / 2, z: w / 2, y: h }, 0, 1 - seam);
    kit.add(plate(l / 2, w / 2, h), kit.printed("top"));
    kit.add(plate(l / 2, w / 2, h * seam, false), own(kit));
    const tie = kit.plain(({ ink }) => ink, 0.5, { sheen: 0.6 });
    const [wide, x] = [l * 0.13, -l * 0.36];
    kit.add(new RoundedBoxGeometry(wide, 0.012, w * 1.008, 1, 0.004), tie).position.set(x, h + 0.006, 0);
    for (const s of [1, -1]) kit.add(new RoundedBoxGeometry(wide, h, 0.012, 1, 0.004), tie).position.set(x, h / 2, s * w * 0.502);
    kit.footprint(false);
  },
  garment_bag: (kit, l, w, h) => {
    const outline = shoulders(l, h);
    kit.add(new ExtrudeGeometry(outline, { depth: w, bevelEnabled: false, curveSegments: 24 }), own(kit, 0.95)).position.z = -w / 2;
    const face = cut(outline, l, h, w / 2 + 0.004);
    kit.add(face, kit.printed("front"));
    kit.add(face, kit.printed("back")).rotation.y = Math.PI;
    zip(kit, [-l * 0.36, h * 0.84, w / 2 + 0.01], [-l * 0.36, h * 0.06, w / 2 + 0.01]);
    hook(kit, h);
    kit.footprint(false, l * 0.96, 0.8);
  },
  garment_cover: (kit, l, w, h) => {
    const [x, coat] = [l * 0.43, kit.plain("#2e3440", 0.95)];
    const jacket = new Outline([[-0.62, 0.12], [0.62, 0.12], [0.65, 0.7], [0.72, 0.2], [0.92, 0.22], [0.86, 0.8], [0.2, 0.95], [-0.2, 0.95], [-0.86, 0.8], [-0.92, 0.22], [-0.72, 0.2], [-0.65, 0.7]].map(([a = 0, b = 0]) => new Vector2(a * x, b * h)));
    kit.add(new ExtrudeGeometry(jacket, { depth: w * 0.35, bevelEnabled: true, bevelSize: 0.05, bevelThickness: 0.08, bevelSegments: 4 }), coat).position.z = -w * 0.17;
    const shirt = new Outline([new Vector2(-x * 0.2, h * 0.95), new Vector2(0, h * 0.55), new Vector2(x * 0.2, h * 0.95)]);
    kit.add(new ShapeGeometry(shirt), kit.plain("#f3efe6", 0.9)).position.z = w * 0.17 + 0.09;
    const face = cut(shoulders(l, h), l, h, w / 2);
    const film = plastic(kit, 0.2, 0.08);
    for (const [side, turn] of [["front", 0], ["back", Math.PI]] as const) {
      over(kit.add(face, film), 2).rotation.y = turn;
      over(kit.add(face, kit.printed(side)), 3).rotation.y = turn;
    }
    hook(kit, h);
    kit.footprint(false, l * 0.96, 0.8);
  },
};

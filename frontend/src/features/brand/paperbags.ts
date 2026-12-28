import { CatmullRomCurve3, DoubleSide, ExtrudeGeometry, Path, Shape as Outline, SphereGeometry, TorusGeometry, TubeGeometry, Vector3 } from "three";
import type { BufferGeometry, Material } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { luminance } from "../designs/model";
import { cut } from "./bags";
import type { Kit, P3, Shape } from "./kit";
import { sheetOf } from "./kit";
import type { PackCode } from "./packs";
import { mix } from "./world";

/** Shop bags of stiff paper: rope, ribbon and bows, cut and folded the way they are sold. */

/** The outer paper on both sides of a folded edge. */
const paper = (kit: Kit) => kit.plain(({ base }) => base, 0.82, { side: DoubleSide });
const inside = (kit: Kit) => kit.plain(({ base }) => mix(base, luminance(base) > 0.6 ? "#d8cdbd" : "#000000", luminance(base) > 0.6 ? 0.35 : 0.28), 0.92, { side: DoubleSide });
const satin = (kit: Kit) => kit.plain(({ ink }) => ink, 0.36, { side: DoubleSide, sheen: 0.8, sheenRoughness: 0.3, clearcoat: 0.25, clearcoatRoughness: 0.4 });
const thread = (kit: Kit) => kit.plain(({ ink }) => ink, 0.78);

interface Form { l: number; w: number; h: number; /** The top's width and depth, as parts of the foot's. */ top?: [number, number]; /** How far the ends fold in at the top. */ fold?: number }
/** How far out the front is at a height. */
type Front = (y: number) => number;
/** Four stiff walls, standing open, with their folds. */
function stand(kit: Kit, { l, w, h, top: [narrow, thin] = [1, 0.97], fold = 0.1 }: Form, front?: BufferGeometry): Front {
  const half = (y: number) => (l / 2) * (1 + ((narrow - 1) * y) / h);
  const deep: Front = (y) => (w / 2) * (1 + ((thin - 1) * y) / h);
  const lining = inside(kit);
  const wide = front ?? sheetOf(12, 12, (u, v) => {
    const y = h * (1 - v);
    // Stiff, but never perfectly flat.
    return [(u - 0.5) * 2 * half(y), y, deep(y) + 0.012 * Math.sin(Math.PI * u) * Math.sin(Math.PI * v)];
  });
  for (const [side, turn] of [["front", 0], ["back", Math.PI]] as const) {
    kit.add(wide, kit.printed(side)).rotation.y = turn;
    const back = kit.add(wide, lining);
    back.rotation.y = turn;
    back.scale.set(0.997, 1, 0.985);
  }
  // Each end is two flat halves with a sharp line between, folded in towards the top.
  const into = (y: number) => fold * w * Math.max(0, (y / h - 0.2) / 0.8) ** 1.2;
  const end = (from: number) => sheetOf(1, 20, (u, v) => {
    const [y, at] = [h * (1 - v), from + u / 2];
    return [half(y) - into(y) * (1 - Math.abs(2 * at - 1)), y, (0.5 - at) * 2 * deep(y)];
  }, (u, v) => [from + u / 2, v]);
  for (const [side, turn] of [["right", 0], ["left", Math.PI]] as const) {
    const skin = kit.printed(side);
    for (const shape of [end(0), end(0.5)]) {
      kit.add(shape, skin).rotation.y = turn;
      const back = kit.add(shape, lining);
      back.rotation.y = turn;
      back.scale.set(0.992, 1, 0.985);
    }
  }
  kit.footprint(false);
  return deep;
}
/** The paper turned over at the mouth. */
function mouth(kit: Kit, l: number, h: number, front: Front, material = paper(kit)): void {
  for (const s of [1, -1]) kit.add(new RoundedBoxGeometry(l * 1.001, 0.03, 0.02, 1, 0.006), material).position.set(0, h - 0.014, s * front(h));
}

const lineOf = (points: P3[]) => new CatmullRomCurve3(points.map((p) => new Vector3(...p)), false, "centripetal");
/** Three strands laid round each other. */
function rope(kit: Kit, points: P3[], r: number, material: Material): void {
  const line = lineOf(points);
  const steps = Math.max(40, Math.round(line.getLength() * 34));
  const frames = line.computeFrenetFrames(steps, false);
  const turns = line.getLength() / (r * 9);
  for (const phase of [0, 1, 2]) {
    const strand = Array.from({ length: steps + 1 }, (_, i) => {
      const a = ((i / steps) * turns + phase / 3) * Math.PI * 2;
      return line.getPointAt(i / steps).addScaledVector(frames.normals[i] ?? new Vector3(), Math.cos(a) * r * 0.52).addScaledVector(frames.binormals[i] ?? new Vector3(), Math.sin(a) * r * 0.52);
    });
    kit.add(new TubeGeometry(new CatmullRomCurve3(strand), steps, r * 0.6, 7), material);
  }
}
/** A flat ribbon along a line; `face` turns its flat side, from the front (0) to the side (1). */
function strip(points: P3[], width: number, face: (v: number) => number = () => 0): BufferGeometry {
  const line = lineOf(points);
  return sheetOf(4, 64, (u, v) => {
    const [p, t] = [line.getPointAt(v), line.getTangentAt(v)];
    const turn = (face(v) * Math.PI) / 2;
    const across = new Vector3(t.y, -t.x, 0);
    if (across.lengthSq() < 0.001) across.set(1, 0, 0);
    across.normalize().multiplyScalar(Math.cos(turn)).add(new Vector3(0, 0, Math.sin(turn))).multiplyScalar((u - 0.5) * width);
    return [p.x + across.x, p.y + across.y, p.z + across.z];
  });
}
/** The handle hangs down the wall it is threaded through, front and back. */
function hanging(front: Front, h: number, half: number, down: number, from: number, out = 0.05): P3[] {
  const y = h - from;
  const z = (at: number, by: number) => front(at) + by;
  const low = y - down;
  return [
    [-half, y, z(y, -0.03)], [-half * 1.01, y - 0.015, z(y, out)], [-half * 0.99, y - down * 0.35, z(y, out * 1.25)], [-half * 0.82, y - down * 0.74, z(low, out * 1.15)], [-half * 0.42, low + down * 0.05, z(low, out)],
    [0, low, z(low, out)],
    [half * 0.42, low + down * 0.05, z(low, out)], [half * 0.82, y - down * 0.74, z(low, out * 1.15)], [half * 0.99, y - down * 0.35, z(y, out * 1.25)], [half * 1.01, y - 0.015, z(y, out)], [half, y, z(y, -0.03)],
  ];
}
const behind = (points: P3[]): P3[] => points.map(([x, y, z]) => [x, y, -z]);
/** Metal rings where a cord goes through. */
function eyelets(kit: Kit, front: Front, y: number, half: number): void {
  const metal = kit.plain("#cfc3a8", 0.3, { metalness: 1 });
  for (const s of [1, -1]) for (const x of [-half, half]) kit.add(new TorusGeometry(0.042, 0.011, 8, 24), metal).position.set(x, y, s * (front(y) + 0.004));
}

/** A satin bow lying on the front: two open loops, a knot and two tails. */
function bow(kit: Kit, x: number, y: number, z: number, size: number, material: Material, tails = 1): void {
  for (const s of [1, -1]) {
    kit.add(sheetOf(40, 8, (u, v) => {
      const out = Math.sin(Math.PI * u);
      const wide = size * (0.1 + 0.34 * out ** 0.8);
      const lift = s > 0 ? 0.24 : 0.17;
      const bulge = Math.sin(2 * Math.PI * u);
      return [
        x + s * size * 0.86 * out ** 0.85 * (1 - 0.05 * (2 * v - 1) ** 2),
        y + size * lift * out + (0.5 - v) * wide + size * 0.1 * bulge * out,
        z + size * (0.1 + 0.17 * bulge * (1 - 0.25 * Math.abs(2 * v - 1))) + 0.012 * out * Math.cos(v * 9),
      ];
    }), material);
    const long = size * (s > 0 ? 1.18 : 1.36) * tails;
    kit.add(sheetOf(6, 40, (u, v) => {
      const wide = size * (0.1 + 0.2 * Math.min(1, v * 4));
      // The end is cut at a slant.
      const down = v * long + (v * (u - 0.5) * s * size * 0.2);
      return [x + s * size * (0.04 + 0.36 * v ** 0.8 + 0.03 * Math.sin(v * 7)) + (u - 0.5) * wide, y - down, z + size * (0.1 + 0.07 * Math.sin(v * 8 + s) * (1 - v * 0.4)) + 0.02 * Math.sin(u * 3.1)];
    }), material);
  }
  const knot = kit.add(new SphereGeometry(size * 0.13, 24, 16), material);
  knot.scale.set(0.95, 1.15, 0.8);
  knot.position.set(x, y, z + size * 0.13);
}
/** Lines printed along every edge of the front and the back. */
function trim(kit: Kit, l: number, h: number, front: Front, wide = 0.045): void {
  const line = kit.plain(({ ink }) => ink, 0.6, { side: DoubleSide });
  for (const s of [1, -1]) {
    for (const [x, y, a, b] of [[0, h - wide / 2, l, wide], [0, wide / 2, l, wide], [-(l - wide) / 2, h / 2, wide, h], [(l - wide) / 2, h / 2, wide, h]] as const) {
      const lean = sheetOf(1, 1, (u, v) => { const at = y + (0.5 - v) * b; return [x + (u - 0.5) * a, at, front(at) + 0.014]; });
      kit.add(lean, line).rotation.y = s > 0 ? 0 : Math.PI;
    }
    for (const t of [1, -1]) kit.add(sheetOf(1, 1, (u, v) => { const at = h * (1 - v); return [(s * l) / 2 + s * 0.004, at, t * (front(at) - u * wide)]; }), line);
  }
}

const slotted = (y: number, half: number, r: number) => {
  const hole = new Path();
  hole.moveTo(-half, y - r);
  hole.absarc(half, y, r, -Math.PI / 2, Math.PI / 2, false);
  hole.absarc(-half, y, r, Math.PI / 2, Math.PI * 1.5, false);
  return hole;
};
const round = (y: number, r: number) => {
  const hole = new Path();
  hole.absarc(0, y, r, 0, Math.PI * 2, false);
  return hole;
};
/** A bag whose front and back lean together until they meet, with a hole through both. */
function wedge(kit: Kit, l: number, w: number, h: number, narrow: number, hole: Path): void {
  const shape = new Outline();
  shape.moveTo(-l / 2, 0);
  shape.lineTo(l / 2, 0);
  shape.lineTo((l / 2) * narrow, h);
  shape.lineTo((-l / 2) * narrow, h);
  shape.closePath();
  shape.holes.push(hole);
  const lean = Math.atan((w / 2 - 0.035) / h);
  const face = cut(shape, l, h, 0);
  const board = new ExtrudeGeometry(shape, { depth: 0.02, bevelEnabled: false, curveSegments: 24 });
  const edge = paper(kit);
  for (const [side, turn] of [["front", 0], ["back", Math.PI]] as const) {
    const skin = kit.printed(side);
    for (const [part, material, out] of [[face, skin, 0.003], [board, edge, -0.02]] as const) {
      const made = kit.add(part, material);
      made.rotation.order = "YXZ";
      made.rotation.set(-lean, turn, 0);
      made.position.set(0, 0, (w / 2 + out) * (turn ? -1 : 1));
    }
  }
  // The ends fold in along their middle.
  const end = (from: number) => sheetOf(1, 16, (u, v) => {
    const [k, at] = [1 - v, from + u / 2];
    const half = (l / 2) * (1 + (narrow - 1) * k) - 0.004;
    return [half - 0.3 * w * k ** 1.3 * (1 - Math.abs(2 * at - 1)), h * Math.cos(lean) * k, (0.5 - at) * 2 * (w / 2 - 0.004 + (0.028 - w / 2) * k)];
  }, (u, v) => [from + u / 2, v]);
  for (const [side, turn] of [["right", 0], ["left", Math.PI]] as const) {
    const skin = kit.printed(side);
    for (const shape of [end(0), end(0.5)]) kit.add(shape, skin).rotation.y = turn;
  }
  kit.footprint(false);
}

/** Handles of twisted paper, standing, glued under the mouth. */
function paperHandles(kit: Kit, front: Front, h: number, half: number, up: number, r = 0.03): void {
  const cord = kit.plain(({ base }) => mix(base, luminance(base) > 0.35 ? "#3a2410" : "#ffffff", 0.14), 0.92);
  for (const s of [1, -1]) {
    const z = s * (front(h) - 0.035);
    // Never quite the same: hands have opened them.
    const lean = s > 0 ? 0.05 : -0.09;
    rope(kit, [[-half, h - 0.16, z], [-half * 1.02, h + up * 0.3, z + lean * 0.3], [-half * 0.86, h + up * 0.76, z + lean * 0.8], [-half * 0.4, h + up * 0.98, z + lean], [half * 0.4, h + up, z + lean], [half * 0.86, h + up * 0.78, z + lean * 0.8], [half * 1.02, h + up * 0.3, z + lean * 0.3], [half, h - 0.16, z]], r, cord);
  }
}
/** The cut of a paper mill's knife along the mouth. */
const teeth = (l: number, h: number, w: number, thin: number): BufferGeometry => {
  const cols = 64;
  return sheetOf(cols, 14, (u, v) => {
    const y = h * (1 - v) + (v === 0 && Math.round(u * cols) % 2 ? 0.035 : 0);
    return [(u - 0.5) * l, y, (w / 2) * (1 + ((thin - 1) * y) / h) + 0.014 * Math.sin(u * 7 + v * 5) * Math.sin(Math.PI * u) * (1 - v * 0.6)];
  });
};
/** Two sheets joined at their sides, full below and closing upwards. `foot`: how thick it stands. */
function envelopeOf(kit: Kit, l: number, w: number, h: number, foot: number, open: number): void {
  const cols = 48;
  const face = sheetOf(cols, 32, (u, v) => {
    const full = open + (1 - open) * Math.sin(Math.PI * Math.min(1, 0.08 + v * 0.72)) ** 0.8;
    const low = v > 0.8 ? 1 + (foot - 1) * ((v - 0.8) / 0.2) ** 1.6 : 1;
    const y = h * (1 - v) + (v === 0 && Math.round(u * cols) % 2 ? 0.03 : 0);
    return [(u - 0.5) * l, y, 0.004 + (w / 2) * full * low * (1 - Math.abs(2 * u - 1) ** 2.4) + 0.012 * Math.sin(u * 11 + v * 6) * Math.sin(Math.PI * u) * Math.sin(Math.PI * v)];
  });
  const lining = inside(kit);
  for (const [side, turn] of [["front", 0], ["back", Math.PI]] as const) {
    kit.add(face, kit.printed(side)).rotation.y = turn;
    const back = kit.add(face, lining);
    back.rotation.y = turn;
    back.scale.set(0.996, 0.998, 0.94);
  }
  kit.footprint(false, l * 0.92, w * Math.max(0.5, foot));
}

export const PAPER_BAGS: Partial<Record<PackCode, Shape>> = {
  // Twisted rope hanging down the front.
  rope_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h });
    mouth(kit, l, h, front);
    const [half, y] = [l * 0.15, h - 0.24];
    eyelets(kit, front, y, half);
    const line = hanging(front, h, half, h * 0.3, 0.24, 0.05);
    for (const points of [line, behind(line)]) rope(kit, points, 0.032, thread(kit));
  },
  // The same with a flat satin ribbon.
  drape_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h });
    mouth(kit, l, h, front);
    const tie = satin(kit);
    const line = hanging(front, h, l * 0.15, h * 0.33, 0.22, 0.05);
    // It turns over itself where it bends.
    for (const points of [line, behind(line)]) kit.add(strip(points, 0.16, (v) => 0.55 * Math.sin(Math.PI * v) ** 6 + 0.18 * Math.sin(v * 12)), tie);
  },
  // A line round every edge, a rope and a bow.
  trim_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h });
    trim(kit, l, h, front);
    const half = l * 0.14;
    const line = hanging(front, h, half, h * 0.3, 0.26, 0.045);
    for (const points of [line, behind(line)]) rope(kit, points, 0.026, thread(kit));
    const tie = satin(kit);
    for (const s of [1, -1]) kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * 0.15, h + 0.012 - v * 0.17, s * (front(h) + 0.02)]), tie);
    kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * 0.15, h + 0.012, (v - 0.5) * 2 * front(h)]), tie);
    bow(kit, 0, h - 0.13, front(h) + 0.03, 0.62, tie, 0.85);
  },
  // Long cords gathered over it, and a bow at their foot.
  bow_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h, top: [0.95, 0.9] });
    mouth(kit, l * 0.95, h, front);
    const cord = thread(kit);
    const up = h * 0.72;
    for (const s of [1, -1]) {
      const points: P3[] = [[-l * 0.16, h - 0.2, front(h) + 0.03], [-l * 0.155, h, front(h) + 0.035], [-l * 0.09, h + up * 0.55, front(h) * 0.5], [-l * 0.03, h + up * 0.95, 0.05], [0, h + up, 0.03], [l * 0.03, h + up * 0.95, 0.05], [l * 0.09, h + up * 0.55, front(h) * 0.5], [l * 0.155, h, front(h) + 0.035], [l * 0.16, h - 0.2, front(h) + 0.03]];
      kit.add(new TubeGeometry(lineOf(points.map(([x, y, z]) => [x, y, z * s])), 90, 0.024, 10), cord);
    }
    bow(kit, 0, h - 0.12, front(h) + 0.04, 0.62, satin(kit), 0.85);
  },
  // Leaning walls, a round hole, and a wide ribbon knotted through it.
  knot_bag: (kit, l, w, h) => {
    const y = h - 0.36;
    wedge(kit, l, w, h, 0.84, round(y, 0.22));
    const tie = satin(kit);
    const out = (at: number) => 0.035 + (w / 2 - 0.035) * (1 - at / h);
    // Up over the mouth and down through the hole, twice round.
    for (const [x, wide] of [[-0.06, 0.24], [0.07, 0.2]] as const)
      kit.add(sheetOf(4, 24, (u, v) => {
        const a = v * Math.PI;
        const thick = out(y) + 0.045 + (x > 0 ? 0.02 : 0);
        return [x + (u - 0.5) * wide, y + 0.03 + (h - y + 0.05) * Math.sin(a) ** 0.6, thick * Math.cos(a)];
      }), tie);
    // Its end falls to the side.
    kit.add(strip(Array.from({ length: 9 }, (_, i): P3 => {
        const k = i / 8;
        const at = h - 0.1 + 0.1 * Math.sin(Math.PI * Math.min(1, k * 1.7)) - h * 0.62 * k ** 1.5;
        return [-0.02 - l * 0.36 * k ** 0.8, at, out(at) + 0.1 + 0.05 * Math.sin(k * 7)];
      }), 0.25, (v) => 0.32 * Math.sin(v * 6 + 3.2)), tie);
    const knot = kit.add(new SphereGeometry(0.12, 20, 14), tie);
    knot.scale.set(1.15, 0.8, 0.6);
    knot.position.set(0, h - 0.12, out(h) + 0.06);
  },
  // Food and groceries.
  sos_bag: (kit, l, w, h) => { stand(kit, { l, w, h, top: [1, 0.86], fold: 0.3 }, teeth(l, h, w, 0.86)); },
  twist_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h, fold: 0.2 });
    mouth(kit, l, h, front);
    paperHandles(kit, front, h, l * 0.16, Math.min(0.72, h * 0.26));
  },
  cake_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h, top: [1, 0.72], fold: 0.16 });
    mouth(kit, l, h, front);
    paperHandles(kit, front, h, l * 0.15, 0.85, 0.034);
  },
  // From the pharmacy and the baker.
  v_bag: (kit, l, w, h) => { envelopeOf(kit, l, w, h, 0.42, 0.34); },
  flat_pouch: (kit, l, w, h) => { envelopeOf(kit, l, w, h, 0.7, 0.2); },
  // Laminated, with a silk cord that stands.
  dori_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h });
    mouth(kit, l, h, front);
    const [half, y, up] = [l * 0.17, h - 0.2, 0.62];
    eyelets(kit, front, y, half);
    const cord = kit.plain(({ ink }) => ink, 0.4, { sheen: 0.8, sheenRoughness: 0.3 });
    for (const s of [1, -1]) {
      const z = (by: number) => s * (front(h) + by);
      rope(kit, [[-half, y, s * (front(y) - 0.03)], [-half, y + 0.03, z(0.045)], [-half * 1.04, h + up * 0.35, z(0.03)], [-half * 0.72, h + up * 0.86, z(-0.05)], [0, h + up, z(-0.09)], [half * 0.72, h + up * 0.86, z(-0.05)], [half * 1.04, h + up * 0.35, z(0.03)], [half, y + 0.03, z(0.045)], [half, y, s * (front(y) - 0.03)]], 0.034, cord);
    }
  },
  // Wide ribbons to carry it by, and a small bow where one begins.
  loop_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h });
    mouth(kit, l, h, front);
    const tie = satin(kit);
    const [half, up] = [l * 0.16, 0.7];
    for (const s of [1, -1]) {
      const z = (by: number) => s * (front(h) + by);
      kit.add(strip([[-half, h - 0.26, s * (front(h - 0.26) + 0.018)], [-half, h, z(0.02)], [-half * 0.96, h + up * 0.45, z(-0.03)], [-half * 0.55, h + up * 0.9, z(-0.1)], [0, h + up, z(-0.13)], [half * 0.55, h + up * 0.9, z(-0.1)], [half * 0.96, h + up * 0.45, z(-0.03)], [half, h, z(0.02)], [half, h - 0.26, s * (front(h - 0.26) + 0.018)]], 0.17, (v) => 0.12 * Math.sin(v * 9)), tie);
    }
    bow(kit, half, h - 0.1, front(h) + 0.03, 0.36, tie, 0.8);
  },
  // Plain board, a slot for the hand.
  slot_bag: (kit, l, w, h) => { wedge(kit, l, w, h, 1, slotted(h - 0.36, l * 0.115, 0.085)); },
  slot_box: (kit, l, w, h) => { wedge(kit, l, w, h, 0.88, slotted(h - 0.3, l * 0.13, 0.085)); },
  // A short cord, pulled straight between two holes.
  bar_bag: (kit, l, w, h) => {
    const front = stand(kit, { l, w, h, fold: 0.16 });
    mouth(kit, l, h, front);
    const cord = thread(kit);
    const [half, y] = [l * 0.2, h - 0.2];
    for (const s of [1, -1]) {
      const points: P3[] = [[-half, y, front(y) - 0.03], [-half * 0.98, y, front(y) + 0.035], [0, y - 0.035, front(y) + 0.05], [half * 0.98, y, front(y) + 0.035], [half, y, front(y) - 0.03]];
      kit.add(new TubeGeometry(lineOf(points.map(([a, b, c]) => [a, b, c * s])), 50, 0.03, 10), cord);
      for (const x of [-half, half]) kit.add(new SphereGeometry(0.05, 14, 10), cord).position.set(x, y, s * (front(y) - 0.05));
    }
  },
};

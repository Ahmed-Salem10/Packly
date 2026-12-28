import { BackSide, CatmullRomCurve3, CircleGeometry, CylinderGeometry, DoubleSide, SphereGeometry, TorusGeometry, TubeGeometry, Vector3 } from "three";
import type { BufferGeometry, Material } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { luminance } from "../designs/model";
import type { Kit, Shape } from "./kit";
import { PAPER, TURN, ease, lathe, over, plastic, plate, rim, scatter, sheetOf, sides, taper, tub, wall } from "./kit";
import type { PackCode } from "./packs";

/** Packaging for what is worn, given and used: bottles and jars, boxes that slide or tie, cloth and flowers. */
const METAL = { metalness: 1, envMapIntensity: 1.3 };
/** The metal of caps and rings: warm on dark brands, steel on light ones. */
const cap = (kit: Kit) => kit.plain(({ base }) => (luminance(base) < 0.35 ? "#d9b877" : "#2a2623"), 0.3, { clearcoat: 0.4 });
const post = (kit: Kit, r: number, h: number, y: number, material: Material, top = r) => {
  const mesh = kit.add(new CylinderGeometry(top, r, h, 48), material);
  mesh.position.y = y + h / 2;
  return mesh;
};

/** A round bottle: the printed wall, a shoulder in the same colour, and a neck. */
function bottle(kit: Kit, l: number, h: number, neck: number): void {
  const r = l / 2;
  kit.add(wall(h * 0.97, () => r, 72, 2), kit.printed("wrap")).position.y = h * 0.03;
  const body = kit.plain(({ base }) => base, 0.4, { clearcoat: 0.4, side: DoubleSide });
  kit.add(lathe([[0.001, 0], [r * 0.94, 0], [r, h * 0.03]]), body);
  const rise = r * 0.42;
  kit.add(lathe([[r, h], ...Array.from({ length: 9 }, (_, i): [number, number] => { const a = ((i + 1) / 9) * (Math.PI / 2); return [neck + (r - neck) * Math.cos(a), h + rise * Math.sin(a)]; }), [neck, h + rise + 0.06]]), body);
  kit.footprint(true, l, l);
}

/** A soft bow of the brand's own colour. */
function bow(kit: Kit, x: number, y: number, z: number, size: number, satin: Material): void {
  for (const s of [1, -1]) {
    const loop = sheetOf(28, 4, (u, v) => {
      const a = u * TURN;
      const out = 0.5 - 0.5 * Math.cos(a);
      return [x + s * size * out * (0.95 + 0.05 * v), y + size * (0.36 * Math.sin(a) * out ** 0.4 + 0.2 * out) + 0.02, z + (v - 0.5) * size * 0.42 * (0.45 + out * 0.7)];
    });
    kit.add(loop, satin);
    const tail = sheetOf(14, 3, (u, v) => [x + s * size * (0.1 + u * 0.62), y + 0.03 + size * 0.1 * Math.sin(u * Math.PI) - size * 0.05 * u, z + size * (0.15 + u * 0.5) + (v - 0.5) * size * 0.28]);
    kit.add(tail, satin);
  }
  const knot = kit.add(new SphereGeometry(size * 0.15, 18, 12), satin);
  knot.scale.set(1, 0.8, 1.2);
  knot.position.set(x, y + size * 0.12, z);
}
const satin = (kit: Kit) => kit.plain(({ ink }) => ink, 0.42, { side: DoubleSide, sheen: 0.6 });

/** A box wearing its print, between two heights. */
function block(kit: Kit, l: number, w: number, y0: number, y1: number, v0 = 0, v1 = 1, top = true): void {
  const at = (y: number) => ({ x: l / 2, z: w / 2, y });
  sides(kit, at(y0), at(y1), v0, v1);
  if (top) kit.add(plate(l / 2, w / 2, y1), kit.printed("top"));
}

const ROSES = ["#c22745", "#e2728a", "#f3c3c9", "#f7ece2", "#a81838"];
/** Petals wound round each other. */
function rose(kit: Kit, petals: BufferGeometry, x: number, y: number, z: number, r: number, color: Material, spin: number): void {
  const mesh = kit.add(petals, color);
  mesh.position.set(x, y, z);
  mesh.scale.setScalar(r);
  mesh.rotation.set(Math.cos(spin) * 0.18, spin, Math.sin(spin) * 0.18);
}
const petals = () => sheetOf(150, 7, (u, v) => {
  const a = u * TURN * 4.4;
  const far = 0.1 + 0.9 * u;
  const open = 1 - v;
  const wave = 1 + 0.1 * Math.sin(a * 2.4 + 1);
  return [far * (0.55 + 0.45 * open ** 0.7) * wave * Math.cos(a), open * (0.95 - 0.42 * u) + 0.05 * Math.sin(a * 2.4), far * (0.55 + 0.45 * open ** 0.7) * wave * Math.sin(a)];
});
function flowers(kit: Kit, y: number, half: number, n: number, r: number, bulge: number): void {
  const [next, shape] = [scatter(41), petals()];
  const colors = ROSES.map((c) => kit.plain(c, 0.7, { side: DoubleSide }));
  const green = kit.plain("#5c7f45", 0.65, { side: DoubleSide });
  const leaf = sheetOf(6, 8, (u, v) => [(u - 0.5) * 0.34 * Math.sin(Math.PI * (0.06 + v * 0.94)), 0.55 * (1 - v), 0.07 * Math.sin(v * 3)]);
  const height = (k: number) => y + bulge * (1 - k * k);
  for (let i = 0; i < 26; i++) {
    const a = i * 2.4;
    const mesh = kit.add(leaf, green);
    mesh.position.set(half * 0.93 * Math.cos(a), height(0.95) - 0.04, half * 0.93 * Math.sin(a));
    mesh.rotation.set(Math.sin(a) * 0.9, next() * 6, -Math.cos(a) * 0.9);
  }
  for (let i = 0; i < n; i++) {
    const [a, k] = [i * 2.39996, Math.sqrt((i + 0.4) / n) * 0.9];
    rose(kit, shape, half * k * Math.cos(a), height(k) - r * 0.35, half * k * Math.sin(a), r * (0.9 + next() * 0.25), colors[i % 5] as Material, a);
  }
}

const NECK = 0.17;
/** One side of a sack drawn together near its top. */
export const sackSide = (l: number, w: number, h: number) => sheetOf(72, 48, (u, v) => {
  const tight = Math.exp(-(((v - NECK) / 0.05) ** 2));
  const across = Math.max(0, Math.sin(Math.PI * u)) ** 0.55;
  const gather = 0.035 * Math.sin(u * 62) * Math.exp(-(((v - NECK) / 0.13) ** 2));
  const wide = 1 - 0.3 * tight - 0.07 * (1 - ease(NECK, 0.5, v));
  return [(u - 0.5) * l * wide, h * (1 - v) - 0.03 * Math.abs(2 * u - 1) ** 6 * v, across * (w / 2) * (0.2 + 0.8 * ease(NECK, 0.62, v)) + gather * across + 0.008 + 0.01 * Math.sin(u * 9 + v * 8) * across];
});
/** Its cord, with two loose ends. */
export function cords(kit: Kit, l: number, h: number): void {
  const cord = kit.plain(({ ink }) => ink, 0.75);
  const y = h * (1 - NECK);
  const ring = kit.add(new TorusGeometry(l * 0.355, 0.024, 8, 60), cord);
  ring.rotation.x = Math.PI / 2;
  ring.scale.y = 0.24;
  ring.position.y = y;
  for (const s of [1, -1]) {
    const tail = new CatmullRomCurve3([[l * 0.33, y, 0.04], [l * 0.42, y - 0.12, 0.1 * s + 0.1], [l * 0.45, y - 0.45, 0.12 * s + 0.1], [l * 0.43, y - 0.75, 0.1 * s + 0.12]].map(([a = 0, b = 0, c = 0]) => new Vector3(a, b, c)));
    kit.add(new TubeGeometry(tail, 24, 0.02, 8), cord);
  }
}

export const GOODS: Partial<Record<PackCode, Shape>> = {
  dropper: (kit, l, _w, h) => {
    bottle(kit, l, h, l * 0.24);
    const y = h + l * 0.21;
    post(kit, l * 0.3, 0.17, y, cap(kit));
    kit.add(lathe([[l * 0.2, y + 0.17], [l * 0.2, y + 0.38], [l * 0.17, y + 0.5], [0.001, y + 0.55]]), kit.plain("#26211f", 0.6));
  },
  pump: (kit, l, _w, h) => {
    bottle(kit, l, h, l * 0.24);
    const [y, metal] = [h + l * 0.21, cap(kit)];
    post(kit, l * 0.3, 0.2, y, metal);
    post(kit, 0.05, 0.24, y + 0.2, metal);
    post(kit, 0.15, 0.13, y + 0.42, metal, 0.14);
    const spout = kit.add(new RoundedBoxGeometry(0.44, 0.08, 0.1, 2, 0.03), metal);
    spout.position.set(-0.24, y + 0.49, 0);
    spout.rotation.z = 0.09;
  },
  cream_jar: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap"));
    kit.add(lathe([[0.001, h], [r * 0.98, h], [r, h - 0.01]]), kit.plain(({ base }) => base, 0.5, { side: DoubleSide }));
    kit.add(lathe([[r * 0.95, h + 0.015], [r * 1.02, h + 0.02], [r * 1.02, h + 0.19], [r * 0.99, h + 0.215], [0.001, h + 0.22]]), cap(kit));
    kit.footprint(true, l, l);
  },
  tube: (kit, l, w, h) => {
    const foot = 0.24;
    const side = sheetOf(32, 28, (u, v) => {
      const a = (u - 0.5) * Math.PI;
      const round = ease(0.02, 0.85, v);
      return [(l / 2) * (1 - 0.18 * round) * Math.sin(a), foot + (h - foot) * (1 - v), 0.012 + (w / 2) * round * Math.cos(a)];
    });
    kit.add(side, kit.printed("front"));
    kit.add(side, kit.printed("back")).rotation.y = Math.PI;
    // The welded end.
    kit.add(new RoundedBoxGeometry(l * 1.01, 0.1, 0.035, 2, 0.012), kit.plain(({ base }) => base, 0.45)).position.y = h - 0.04;
    kit.add(new CylinderGeometry(l * 0.39, l * 0.36, foot, 48), cap(kit)).position.y = foot / 2;
    kit.footprint(true, l * 0.8, l * 0.8);
  },
  perfume_bottle: (kit, l, w, h) => {
    const [y, juice] = [0.09, kit.plain("#f0d2a4", 0.12, { clearcoat: 0.8 })];
    kit.add(new RoundedBoxGeometry(l * 0.86, h * 0.72, w * 0.66, 4, 0.05), juice).position.y = y + h * 0.36;
    over(kit.add(new RoundedBoxGeometry(l, h, w, 5, 0.07), plastic(kit, 0.3, 0.03)), 2).position.y = h / 2;
    over(kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * l * 0.94, h * (1 - v), w / 2 + 0.004]), kit.printed("front")), 3);
    post(kit, l * 0.13, 0.08, h, kit.plain("#d9b877", 0.25, METAL));
    kit.add(new RoundedBoxGeometry(l * 0.4, 0.34, w * 0.78, 4, 0.04), cap(kit)).position.y = h + 0.24;
    kit.footprint(false, l, w);
  },
  drawer: (kit, l, w, h) => {
    block(kit, l, w, 0, h);
    // The tray, pulled out by its ribbon.
    const out = 0.42;
    const tray = kit.plain(({ base }) => (luminance(base) > 0.35 ? base : PAPER), 0.8);
    const x = l / 2 + out / 2;
    kit.add(new RoundedBoxGeometry(out, h * 0.12, w * 0.93, 2, 0.01), tray).position.set(x, h * 0.1, 0);
    kit.add(new RoundedBoxGeometry(0.035, h * 0.84, w * 0.93, 2, 0.01), tray).position.set(l / 2 + out, h * 0.46, 0);
    for (const s of [1, -1]) kit.add(new RoundedBoxGeometry(out, h * 0.84, 0.035, 2, 0.01), tray).position.set(x, h * 0.46, s * w * 0.45);
    const tissue = kit.plain("#fbf6ee", 0.9, { side: DoubleSide });
    kit.add(sheetOf(12, 20, (u, v) => [l / 2 + u * out, h * (0.6 + 0.1 * Math.sin(u * 7 + v * 13) * Math.sin(v * 19)), (v - 0.5) * w * 0.88]), tissue);
    const pull = kit.add(new TorusGeometry(0.11, 0.035, 10, 28), satin(kit));
    pull.scale.z = 0.4;
    pull.position.set(l / 2 + out + 0.07, h * 0.46, 0);
    pull.rotation.x = Math.PI / 2;
    kit.footprint(false, l * 1.1, w);
  },
  magnet: (kit, l, w, h) => {
    block(kit, l * 0.985, w * 0.97, 0, h * 0.96, 0.04, 1, false);
    // The cover folds over the front.
    kit.add(new RoundedBoxGeometry(l, 0.035, w, 2, 0.012), kit.plain(({ base }) => base, 0.7)).position.y = h * 0.97;
    kit.add(plate(l / 2 - 0.01, w / 2 - 0.01, h * 0.97 + 0.02), kit.printed("top"));
    const tie = satin(kit);
    kit.add(new RoundedBoxGeometry(l * 0.07, 0.012, w * 1.004, 1, 0.004), tie).position.set(-l * 0.33, h * 0.97 + 0.026, 0);
    for (const s of [1, -1]) kit.add(new RoundedBoxGeometry(l * 0.07, h * 0.98, 0.012, 1, 0.004), tie).position.set(-l * 0.33, h * 0.49, (s * w) / 2);
    kit.footprint(false);
  },
  ribbon_box: (kit, l, w, h) => {
    const seam = 0.74;
    block(kit, l * 0.965, w * 0.965, 0, h * seam, 1 - seam, 1, false);
    block(kit, l, w, h * seam, h, 0, 1 - seam);
    kit.add(plate(l / 2, w / 2, h * seam, false), kit.plain(({ base }) => base, 0.8));
    const tie = satin(kit);
    const [band, x] = [l * 0.085, -l * 0.33];
    kit.add(new RoundedBoxGeometry(band, 0.012, w * 1.008, 1, 0.004), tie).position.set(x, h + 0.006, 0);
    kit.add(new RoundedBoxGeometry(l * 1.008, 0.012, band, 1, 0.004), tie).position.set(0, h + 0.007, -w * 0.3);
    for (const s of [1, -1]) {
      kit.add(new RoundedBoxGeometry(band, h, 0.012, 1, 0.004), tie).position.set(x, h / 2, s * w * 0.502);
      kit.add(new RoundedBoxGeometry(0.012, h, band, 1, 0.004), tie).position.set(s * l * 0.502, h / 2, -w * 0.3);
    }
    bow(kit, x, h, -w * 0.3, Math.min(l, w) * 0.32, tie);
    kit.footprint(false);
  },
  hat_box: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r * 0.97, 72, 2), kit.printed("wrap"));
    const lid = kit.plain(({ base }) => base, 0.7, { side: DoubleSide });
    kit.add(lathe([[r, h * 0.8], [r, h * 1.015], [r * 0.99, h * 1.025], [0.001, h * 1.025]]), lid);
    const tie = satin(kit);
    kit.add(wall(0.13, () => r + 0.008, 72, 1), tie).position.y = h * 0.8;
    bow(kit, 0, h * 1.025, 0, r * 0.62, tie);
    kit.footprint(true, l, l);
  },
  flower_box: (kit, l, w, h) => {
    tub(kit, l, w, h);
    flowers(kit, h * 0.98, l * 0.5, 22, l * 0.13, l * 0.22);
  },
  tin: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap"));
    const metal = kit.plain("#cfd2d4", 0.28, METAL);
    const lid = kit.plain(({ base, ink }) => (luminance(base) > 0.5 ? ink : base), 0.35, { clearcoat: 0.5 });
    kit.add(lathe([[r, 0], [r + 0.012, 0.012], [r + 0.012, 0.035], [r, 0.045]]), metal);
    kit.add(lathe([[r + 0.014, h - 0.2], [r + 0.02, h - 0.19], [r + 0.02, h + 0.02], [r + 0.005, h + 0.035], [r - 0.05, h + 0.035], [r - 0.06, h + 0.015], [0.001, h + 0.015]]), lid);
    kit.footprint(true, l, l);
  },
  jar: (kit, l, _w, h) => {
    const r = l / 2;
    const next = scatter(13);
    kit.add(lathe([[0.001, 0.04], [r * 0.85, 0.04], [r * 0.85, h * 0.84], [0.001, h * 0.84]]), kit.plain("#b9803f", 0.8, { bumpMap: kit.grain, bumpScale: 5 }));
    const [bean, one] = [kit.plain("#c98f4b", 0.6), new SphereGeometry(0.07, 10, 8)];
    for (let i = 0; i < 90; i++) {
      const a = next() * TURN;
      const y = 0.08 + next() * h * 0.78;
      if (y > h * 0.24 && y < h * 0.66) continue;
      const nut = kit.add(one, bean);
      nut.position.set(r * 0.84 * Math.sin(a), y, r * 0.84 * Math.cos(a));
      nut.rotation.y = a;
      nut.scale.set(1.2, 0.8, 0.7);
    }
    over(kit.add(lathe([[0.001, 0], [r * 0.96, 0], [r, 0.05], [r, h * 0.88], [r * 0.86, h * 0.97], [r * 0.84, h]]), plastic(kit, 0.2, 0.04)), 2);
    over(kit.add(wall(h, () => r + 0.006, 72, 2, 0.12, 0.9), kit.printed("wrap")), 3);
    post(kit, r * 0.93, 0.2, h * 0.98, cap(kit));
    kit.footprint(true, l, l);
  },
  candle_jar: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(lathe([[0.001, 0.05], [r * 0.93, 0.05], [r * 0.93, h * 0.8], [0.001, h * 0.8]]), kit.plain("#f8efdf", 0.5));
    kit.add(new CylinderGeometry(0.012, 0.012, 0.14, 8), kit.plain("#2b2320", 0.9)).position.y = h * 0.8 + 0.06;
    const flame = kit.add(new SphereGeometry(0.055, 16, 12), kit.plain("#ffd27a", 0.5, { emissive: "#ffab3d", emissiveIntensity: 1.6 }));
    flame.scale.y = 1.9;
    flame.position.y = h * 0.8 + 0.21;
    flame.castShadow = false;
    over(kit.add(lathe([[0.001, 0], [r * 0.95, 0], [r, 0.05], [r, h]]), plastic(kit, 0.22, 0.04)), 2);
    over(kit.add(wall(h, () => r + 0.006, 72, 2, 0.17, 0.92), kit.printed("wrap")), 3);
    const edge = kit.add(new TorusGeometry(r, 0.014, 10, 64), plastic(kit, 0.6));
    edge.rotation.x = Math.PI / 2;
    edge.position.y = h;
    kit.footprint(true, l, l);
  },
  dust_bag: (kit, l, w, h) => {
    const side = sackSide(l, w, h);
    kit.add(side, kit.printed("front"));
    kit.add(side, kit.printed("back")).rotation.y = Math.PI;
    const inner = kit.plain(({ base }) => base, 0.95, { side: BackSide });
    kit.add(side, inner);
    kit.add(side, inner).rotation.y = Math.PI;
    cords(kit, l, h);
    kit.footprint(false, l, w * 0.9);
  },
  ribbon_bag: (kit, l, w, h) => {
    const [low, high] = [{ x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: (w / 2) * 0.94, y: h }];
    sides(kit, low, high, 0, 1, undefined, true);
    const tie = satin(kit);
    for (const s of [1, -1]) {
      const line = new CatmullRomCurve3([[-l * 0.17, h - 0.16], [-l * 0.175, h + 0.22], [-l * 0.09, h + 0.55], [l * 0.09, h + 0.55], [l * 0.175, h + 0.22], [l * 0.17, h - 0.16]].map(([a = 0, b = 0]) => new Vector3(a, b, 0)));
      const strap = new TubeGeometry(line, 48, 0.055, 10);
      strap.scale(1, 1, 0.16);
      kit.add(strap, tie).position.z = s * (w * 0.47 + 0.012);
    }
    bow(kit, 0, h - 0.16, w * 0.47 + 0.05, 0.26, tie);
    const tissue = kit.plain("#fdf8f1", 0.95, { side: DoubleSide });
    for (const s of [1, -1]) kit.add(sheetOf(30, 8, (u, v) => [(u - 0.5) * l * 0.88, h - 0.2 + (0.24 + 0.17 * Math.abs(Math.sin(u * 8 + s))) * (1 - v), s * w * 0.15 + 0.05 * Math.sin(u * 19 + s)]), tissue);
    kit.footprint(false);
  },
  poly: (kit, l, w, h) => {
    const side = sheetOf(44, 44, (u, v) => {
      const swell = (Math.max(0, Math.sin(Math.PI * u)) * Math.max(0, Math.sin(Math.PI * Math.min(1, v * 1.02)))) ** 0.42;
      const crease = 0.018 * swell * (Math.sin(u * 17 + v * 11) + Math.sin(u * 7 - v * 21));
      return [(u - 0.5) * l * (1 - 0.03 * swell), h * (1 - v), 0.006 + (w / 2) * swell + crease];
    });
    kit.add(side, kit.printed("front"));
    kit.add(side, kit.printed("back")).rotation.y = Math.PI;
    kit.add(new RoundedBoxGeometry(l, 0.24, 0.02, 1, 0.006), kit.plain(({ base }) => base, 0.5)).position.set(0, h - 0.12, 0);
    kit.footprint(false, l * 0.95, w);
  },
  gable: (kit, l, w, h) => {
    const [x, z, eave] = [l / 2, w / 2, h * 0.62];
    sides(kit, { x: x * 0.95, z: z * 0.95, y: 0 }, { x, z, y: eave }, 0.38, 1);
    const board = kit.plain(({ base }) => base, 0.8, { side: DoubleSide });
    for (const s of [1, -1]) {
      kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * l * (0.86 + 0.14 * v), h + (eave - h) * v, s * (0.012 + z * v)]), board);
      kit.add(sheetOf(1, 6, (u, v) => [s * x * (1 - 0.14 * (1 - v)) - s * 0.05 * Math.sin(v * Math.PI), h + (eave - h) * v, (u - 0.5) * 2 * z * v]), board);
      // The handle, with its opening shown as a darker slot.
      kit.add(sheetOf(12, 2, (u, v) => [(u - 0.5) * l * 0.56 * (1 - 0.22 * (1 - v) ** 2), h + 0.34 * (1 - v), s * 0.014]), board);
    }
    const slot = kit.plain("#2b211b", 0.95);
    for (const s of [1, -1]) kit.add(new RoundedBoxGeometry(l * 0.27, 0.1, 0.006, 2, 0.003), slot).position.set(0, h + 0.17, s * 0.017);
    kit.footprint(false, l * 0.96, w * 0.96);
  },
  bouquet: (kit) => {
    // A sheet rolled into a cone round the stems, tied at the waist.
    const [tall, waist] = [2.5, 0.27];
    const cone = (lift: number, more: number) => sheetOf(90, 24, (u, v) => {
      const a = (u - 0.5) * TURN * 0.985;
      const y = tall * (1 - v);
      const k = y / tall;
      const r = k < waist ? 0.3 - 0.1 * ease(0, waist, k) : 0.2 + 0.95 * ((k - waist) / (1 - waist)) ** 0.8;
      const edge = 0.2 * k ** 4 * (0.4 + Math.abs(Math.sin(a * 2.5 + more)) - (Math.cos(a) > 0 ? 0.55 * Math.cos(a) : 0));
      const fold = 1 + 0.035 * Math.sin(a * 13 + more) * (1 - Math.abs(k - waist)) + lift;
      return [r * fold * Math.sin(a), y * (1 + edge), r * fold * Math.cos(a) * 0.86];
    }, (u, v) => [0.5 + (u - 0.5) * 1.5, 0.08 + v * 0.95]);
    const outer = cone(0, 0);
    kit.add(outer, kit.printed("sheet"));
    kit.add(outer, kit.plain(PAPER, 0.95, { side: BackSide }));
    kit.add(cone(-0.05, 1.4), kit.plain("#fbf4ea", 0.9, { side: DoubleSide }));
    const tie = satin(kit);
    const band = kit.add(new CylinderGeometry(0.235, 0.215, 0.15, 40, 1, true), tie);
    band.position.y = tall * waist;
    bow(kit, 0, tall * waist - 0.04, 0.24, 0.36, tie);
    flowers(kit, tall * 0.98, 1.02, 19, 0.29, 0.34);
    kit.footprint(true, 0.6, 0.6);
  },
  hang_box: (kit, l, w, h) => {
    block(kit, l, w, 0, h);
    const card = kit.plain(({ base }) => base, 0.7, { side: DoubleSide });
    kit.add(new RoundedBoxGeometry(l, 0.36, 0.025, 2, 0.01), card).position.set(0, h + 0.17, -w / 2 + 0.013);
    const hole = kit.add(new CircleGeometry(0.075, 28), kit.plain("#2b2522", 0.95));
    hole.position.set(0, h + 0.2, -w / 2 + 0.03);
    kit.footprint(false);
  },
  yogurt: (kit, l, w, h) => {
    tub(kit, l, w, h);
    const r = taper(l / 2, w / 2);
    kit.add(lathe([[r(0) + 0.03, h - 0.02], [r(0) + 0.03, h + 0.01], [0.001, h + 0.015]]), kit.plain("#d7dadc", 0.3, METAL));
    rim(kit, r(0) + 0.01, h, 0.014);
  },
};

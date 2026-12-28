import { CapsuleGeometry, CatmullRomCurve3, CircleGeometry, CylinderGeometry, DoubleSide, ExtrudeGeometry, Path, Shape as Outline, SphereGeometry, TorusGeometry, TubeGeometry, Vector3 } from "three";
import type { BufferGeometry, Material } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { luminance } from "../designs/model";
import { ORANGES, band, cut, deeper, own, panel, pillow, soft, steel } from "./bags";
import type { Kit, P3, Shape } from "./kit";
import { TURN, ease, lathe, over, plastic, plate, scatter, sheetOf, sides, tub, wall } from "./kit";
import type { PackCode } from "./packs";

/** What stands on a grocer's shelf: cartons, cans, bottles with a label, and boxes with a shape of their own. */
const lidded = (kit: Kit, roughness = 0.4) => kit.plain(({ base, ink }) => (luminance(base) > 0.5 ? ink : base), roughness, { clearcoat: 0.4, side: DoubleSide });
const round = (kit: Kit, r: number, h: number, y: number, material: Material, top = r) => {
  const mesh = kit.add(new CylinderGeometry(top, r, h, 56), material);
  mesh.position.y = y + h / 2;
  return mesh;
};
const slab = (kit: Kit, l: number, h: number, w: number, at: P3, material: Material, r = 0.02) => {
  const mesh = kit.add(new RoundedBoxGeometry(l, h, w, 3, Math.min(r, l / 2.1, h / 2.1, w / 2.1)), material);
  mesh.position.set(...at);
  return mesh;
};
const tubeOf = (points: P3[], r: number, more = 60) => new TubeGeometry(new CatmullRomCurve3(points.map((p) => new Vector3(...p))), more, r, 10);
/** A label wound round, `y` above the ground. */
const label = (kit: Kit, r: number, h: number, y: number) => {
  const mesh = over(kit.add(wall(h, () => r + 0.006, 72, 2), kit.printed("wrap")), 4);
  mesh.position.y = y;
  return mesh;
};
const glass = (kit: Kit, line: [number, number][], opacity = 0.2) => over(kit.add(lathe(line), plastic(kit, opacity, 0.04)), 3);
/** Flat faces between the edges of a wall that is not round; a face, not an edge, looks forward. */
function edged(sidesOf: number, h: number, r: number, low = r): BufferGeometry {
  const step = TURN / sidesOf;
  const made = wall(h, (v, a) => ((r + (low - r) * v) * Math.cos(step / 2)) / Math.cos((((a + step / 2) % step) + step) % step - step / 2), sidesOf * 12, 1).toNonIndexed();
  made.computeVertexNormals();
  return made;
}
const flatTop = (n: number, r: number) => new CircleGeometry(r, n, Math.PI / 2 + Math.PI / n).rotateX(-Math.PI / 2);
/** A pressed, matt pulp. */
const pulp = (kit: Kit) => kit.plain("#b9ab97", 1, { bumpMap: kit.grain, bumpScale: 6, side: DoubleSide });

export const SHELF: Partial<Record<PackCode, Shape>> = {
  // ───────────── from the dairy ─────────────
  egg_box: (kit, l, w, h) => {
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h }, 0, 1, undefined, true);
    const [shells, one] = [["#c98d62", "#d9a87f", "#e6c3a0", "#bf7f55"].map((c) => kit.plain(c, 0.6, { bumpMap: kit.grain, bumpScale: 0.8 })), new SphereGeometry(0.225, 32, 24)];
    const next = scatter(7);
    for (let i = 0; i < 3; i++) for (let j = 0; j < 2; j++) {
      const [x, z] = [(i - 1) * (l / 3), (j - 0.5) * (w / 2)];
      const egg = kit.add(one, shells[Math.floor(next() * 4)] as Material);
      egg.scale.y = 1.3;
      egg.position.set(x, h * 0.92, z);
    }
    const board = own(kit);
    for (const s of [-1, 1]) slab(kit, 0.025, h * 0.92, w * 0.97, [s * (l / 6), h * 0.52, 0], board, 0.005);
    // The middle wall climbs into a handle.
    const [x, top] = [l / 2 - 0.02, h + 0.62];
    const grip = new Outline();
    grip.moveTo(-x, 0.02);
    grip.lineTo(x, 0.02);
    grip.lineTo(x, h * 0.9);
    grip.bezierCurveTo(x * 0.6, h, x * 0.75, top, x * 0.36, top);
    grip.lineTo(-x * 0.36, top);
    grip.bezierCurveTo(-x * 0.75, top, -x * 0.6, h, -x, h * 0.9);
    const hole = new Path();
    hole.absellipse(0, top - 0.17, x * 0.34, 0.085, 0, TURN, false, 0);
    grip.holes.push(hole);
    kit.add(new ExtrudeGeometry(grip, { depth: 0.03, bevelEnabled: false, curveSegments: 20 }), board).position.z = -0.015;
    kit.footprint(false);
  },
  milk_carton: (kit, l, w, h) => {
    const [x, z, rise] = [l / 2, w / 2, w * 0.52];
    sides(kit, { x, z, y: 0 }, { x, z, y: h });
    const roof = own(kit, 0.5);
    for (const s of [1, -1]) {
      kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * l, h + rise * (1 - v), s * (0.02 + (z - 0.02) * v)]), roof);
      kit.add(sheetOf(10, 6, (u, v) => { const [k, up] = [(u - 0.5) * 2, 1 - v]; return [s * (x - 0.36 * up * (1 - Math.abs(k))), h + rise * up, k * (0.02 + (z - 0.02) * v)]; }), deeper(kit, 0.6));
    }
    slab(kit, l, 0.2, 0.045, [0, h + rise + 0.09, 0], roof, 0.01);
    const cap = kit.add(new CylinderGeometry(0.125, 0.125, 0.13, 32), kit.plain("#f7f4ee", 0.4));
    cap.position.set(0, h + rise * 0.52 + 0.05, z * 0.5 + 0.05);
    cap.rotation.x = Math.atan2(rise, z);
    kit.footprint(false);
  },
  juice_box: (kit, l, w, h) => {
    const [x, z] = [l / 2, w / 2];
    sides(kit, { x, z, y: 0 }, { x, z, y: h });
    kit.add(plate(x, z, h), own(kit, 0.5));
    slab(kit, l, 0.012, 0.1, [0, h + 0.01, 0], deeper(kit, 0.5), 0.005);
    const straw = kit.plain("#f5f2ec", 0.4);
    kit.add(tubeOf([[x * 0.45, h - 0.05, z * 0.4], [x * 0.48, h + 0.3, z * 0.4], [x * 0.53, h + 0.4, z * 0.4], [x * 1.2, h + 0.62, z * 0.4]], 0.03), straw);
    kit.add(new CircleGeometry(0.07, 24), steel(kit)).position.set(x * 0.45, h + 0.004, z * 0.4);
    kit.footprint(false);
  },
  milk_bottle: (kit, l, _w, h) => {
    const [r, tall] = [l / 2, h * 2.15];
    const inner = r * 0.94;
    kit.add(lathe([[0.001, 0.05], [inner, 0.05], [inner, tall * 0.56], [r * 0.5, tall * 0.76], [0.001, tall * 0.77]]), kit.plain("#fdfaf2", 0.35));
    glass(kit, [[0.001, 0], [r * 0.95, 0], [r, 0.06], [r, tall * 0.56], [r * 0.52, tall * 0.78], [r * 0.5, tall * 0.9], [r * 0.58, tall * 0.92], [r * 0.58, tall * 0.96], [r * 0.5, tall * 0.97]]);
    label(kit, r, h, tall * 0.07);
    round(kit, r * 0.62, 0.16, tall * 0.94, lidded(kit));
    kit.footprint(true, l, l);
  },
  yogurt_drink: (kit, l, _w, h) => {
    const r = l / 2;
    const at = (v: number) => r * (1 - 0.13 * Math.exp(-(((v - 0.24) / 0.09) ** 2)));
    kit.add(wall(h, at, 72, 40), kit.printed("wrap")).position.y = 0.03;
    const body = own(kit, 0.4);
    kit.add(lathe([[0.001, 0], [r * 0.93, 0], [r, 0.03]]), body);
    kit.add(lathe([[r, h + 0.03], [r * 0.9, h + 0.12], [r * 0.6, h + 0.2], [r * 0.56, h + 0.24]]), body);
    round(kit, r * 0.66, 0.2, h + 0.23, lidded(kit));
    kit.footprint(true, l, l);
  },
  // ───────────── bottles and cans ─────────────
  water_bottle: (kit, l, _w, h) => {
    const [r, tall] = [l / 2, h * 2.9];
    const ribs: [number, number][] = Array.from({ length: 48 }, (_, i) => { const y = 0.06 + (i / 47) * tall * 0.66; return [r * (1 - (y > tall * 0.29 && y < tall * 0.66 ? 0 : 0.045 * (0.5 + 0.5 * Math.cos(i * 1.5)))), y]; });
    over(kit.add(lathe([[0.001, 0.05], [r * 0.9, 0.05], [r * 0.93, tall * 0.7], [r * 0.6, tall * 0.8], [0.001, tall * 0.8]]), kit.plain("#cfe6f2", 0.05, { transparent: true, opacity: 0.42, depthWrite: false })), 2);
    glass(kit, [[0.001, 0.04], [r * 0.8, 0], [r * 0.94, 0.03], ...ribs, [r * 0.92, tall * 0.76], [r * 0.4, tall * 0.87], [r * 0.38, tall * 0.92]], 0.26);
    label(kit, r, h, tall * 0.3);
    round(kit, r * 0.44, 0.17, tall * 0.92, lidded(kit));
    kit.footprint(true, l, l);
  },
  oil_bottle: (kit, l, _w, h) => {
    const [r, tall] = [l / 2, h * 1.95];
    const dark = kit.plain("#25301a", 0.1, { clearcoat: 1, clearcoatRoughness: 0.05, side: DoubleSide });
    kit.add(lathe([[0.001, 0], [r * 0.93, 0], [r, 0.05], [r, tall * 0.64], [r * 0.95, tall * 0.69], [r * 0.45, tall * 0.76], [r * 0.38, tall * 0.8], [r * 0.38, tall * 0.96], [r * 0.46, tall * 0.965], [r * 0.46, tall], [0.001, tall]]), dark);
    label(kit, r, h, tall * 0.08);
    round(kit, r * 0.33, 0.13, tall, kit.plain("#c79a63", 0.95, { bumpMap: kit.grain, bumpScale: 5 }));
    round(kit, r * 0.42, 0.1, tall + 0.13, kit.plain("#2a2623", 0.5));
    kit.footprint(true, l, l);
  },
  sauce_bottle: (kit, l, _w, h) => {
    const r = l / 2;
    const at = (v: number) => r * (0.72 + 0.28 * Math.sin(Math.PI * Math.min(1, 0.12 + v * 0.62)) ** 0.8) * (1 - 0.18 * ease(0.8, 1, v));
    kit.add(wall(h, at, 72, 40), kit.printed("wrap")).position.y = 0.3;
    const body = own(kit, 0.35);
    kit.add(lathe([[at(0), h + 0.3], [at(0) * 0.93, h + 0.37], [at(0) * 0.7, h + 0.41], [0.001, h + 0.42]]), body);
    round(kit, r * 0.74, 0.3, 0, lidded(kit), at(1) * 1.01);
    kit.footprint(true, l * 0.8, l * 0.8);
  },
  cleaner_jug: (kit, l, w, h) => {
    const [x, top] = [l * 0.68, h * 1.45];
    const shape = new Outline();
    shape.moveTo(-x * 0.92, 0);
    shape.lineTo(x * 0.92, 0);
    shape.quadraticCurveTo(x, 0, x, h * 0.1);
    shape.lineTo(x, h * 0.95);
    shape.bezierCurveTo(x, h * 1.32, x * 0.7, top, x * 0.2, top);
    shape.lineTo(-x * 0.3, top);
    shape.bezierCurveTo(-x * 0.75, top, -x * 0.7, h * 1.12, -x, h * 0.95);
    shape.lineTo(-x, h * 0.1);
    shape.quadraticCurveTo(-x, 0, -x * 0.92, 0);
    const hand = new Path();
    hand.moveTo(x * 0.22, h * 1.14);
    hand.bezierCurveTo(x * 0.24, h * 1.34, x * 0.74, h * 1.36, x * 0.8, h * 1.08);
    hand.bezierCurveTo(x * 0.82, h * 1, x * 0.72, h * 1, x * 0.6, h * 1.03);
    hand.bezierCurveTo(x * 0.4, h * 1.08, x * 0.24, h * 1.04, x * 0.22, h * 1.14);
    shape.holes.push(hand);
    const body = kit.plain(({ base }) => base, 0.35, { clearcoat: 0.3 });
    kit.add(new ExtrudeGeometry(shape, { depth: w * 0.6, bevelEnabled: true, bevelSize: 0.09, bevelThickness: w * 0.2, bevelSegments: 8, curveSegments: 24 }), body).position.set(0, 0.09, -w * 0.3);
    const face = cut(panel(l, 0, h), l, h, w * 0.5 + 0.006).translate(0, 0.07, 0);
    kit.add(face, kit.printed("front"));
    kit.add(face, kit.printed("back")).rotation.y = Math.PI;
    round(kit, 0.22, 0.34, top + 0.16, lidded(kit)).position.x = -x * 0.08;
    round(kit, 0.17, 0.12, top + 0.1, body).position.x = -x * 0.08;
    kit.footprint(false, x * 2, w);
  },
  spray_bottle: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap")).position.y = 0.04;
    const body = own(kit, 0.35);
    kit.add(lathe([[0.001, 0], [r * 0.93, 0], [r, 0.04]]), body);
    kit.add(lathe([[r, h + 0.04], [r * 0.94, h + 0.16], [r * 0.5, h + 0.42], [r * 0.34, h + 0.62]]), body);
    const head = lidded(kit);
    const y = h + 0.6;
    round(kit, r * 0.42, 0.2, y, head);
    const gun = new Outline();
    gun.moveTo(0.16, 0);
    gun.lineTo(0.2, 0.34);
    gun.quadraticCurveTo(0.2, 0.46, 0.06, 0.48);
    gun.lineTo(-0.56, 0.46);
    gun.lineTo(-0.56, 0.3);
    gun.lineTo(-0.16, 0.26);
    gun.lineTo(-0.14, 0);
    gun.closePath();
    kit.add(new ExtrudeGeometry(gun, { depth: 0.16, bevelEnabled: true, bevelSize: 0.03, bevelThickness: 0.04, bevelSegments: 4 }), head).position.set(0, y + 0.2, -0.08);
    slab(kit, 0.1, 0.13, 0.13, [-0.63, y + 0.58, 0], kit.plain("#f7f4ee", 0.4));
    kit.add(tubeOf([[-0.26, y + 0.45, 0], [-0.34, y + 0.28, 0], [-0.33, y + 0.12, 0], [-0.4, y - 0.02, 0]], 0.045), kit.plain("#f7f4ee", 0.4));
    kit.footprint(true, l, l);
  },
  pill_bottle: (kit, l, _w, h) => {
    const r = l / 2;
    const body = own(kit, 0.4);
    kit.add(lathe([[0.001, 0], [r * 0.94, 0], [r, 0.05], [r, h + 0.14], [r * 0.93, h + 0.22], [r * 0.7, h + 0.28]]), body);
    label(kit, r, h, 0.07);
    const lid = kit.plain("#f7f4ee", 0.45);
    kit.add(wall(0.26, (_, a) => r * 0.86 + 0.008 * Math.sin(a * 60), 360, 1), lid).position.y = h + 0.26;
    kit.add(lathe([[r * 0.87, h + 0.51], [r * 0.82, h + 0.54], [0.001, h + 0.54]]), lid);
    kit.footprint(true, l, l);
  },
  deodorant: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap")).position.y = 0.1;
    round(kit, r * 0.95, 0.1, 0, kit.plain("#2a2623", 0.5));
    kit.add(lathe([[r * 1.005, h + 0.115], [r * 1.005, h + 0.5], [r * 0.95, h + 0.56], [0.001, h + 0.58]]), lidded(kit));
    kit.footprint(true, l, l);
  },
  food_can: (kit, l, _w, h) => {
    const [r, metal] = [l / 2, steel(kit)];
    const line: [number, number][] = [[0.001, 0.02], [r * 0.95, 0.02], [r + 0.02, 0], [r + 0.02, 0.035], [r, 0.05], [r, h + 0.07], [r + 0.02, h + 0.085], [r + 0.02, h + 0.12], [r * 0.95, h + 0.12], [r * 0.94, h + 0.07], [r * 0.7, h + 0.07], [r * 0.68, h + 0.085], [0.001, h + 0.085]];
    kit.add(lathe(line), metal);
    label(kit, r, h, 0.06);
    const pull = kit.add(new TorusGeometry(0.09, 0.016, 8, 28), metal);
    pull.rotation.x = Math.PI / 2;
    pull.position.set(0, h + 0.105, r * 0.32);
    slab(kit, 0.07, 0.015, 0.18, [0, h + 0.1, r * 0.56], metal, 0.005);
    kit.footprint(true, l, l);
  },
  honey_jar: (kit, l, _w, h) => {
    const [r, tall] = [l / 2, h * 1.75];
    const honey = edged(6, tall, r * 0.94);
    kit.add(honey, kit.plain("#d98a16", 0.12, { emissive: "#7a3c00", emissiveIntensity: 0.5, clearcoat: 1 })).position.y = 0.02;
    kit.add(flatTop(6, r * 0.93), kit.plain("#e09a2a", 0.15)).position.y = tall;
    over(kit.add(edged(6, tall, r), plastic(kit, 0.16, 0.04)), 3);
    over(kit.add(edged(6, h, r + 0.008), kit.printed("wrap")), 4).position.y = tall * 0.2;
    round(kit, r * 0.72, 0.1, tall, kit.plain("#e6a93d", 0.2));
    const lid = kit.plain("#d8b36a", 0.3, { metalness: 1, envMapIntensity: 1.2 });
    round(kit, r * 0.82, 0.2, tall + 0.08, lid);
    kit.footprint(true, l * 0.95, l * 0.95);
  },
  clip_jar: (kit, l, _w, h) => {
    const [r, tall] = [l / 2, h * 1.9];
    const [next, one] = [scatter(23), new SphereGeometry(0.11, 16, 12)];
    const olives = ["#7d8a3a", "#97a34b", "#5f6b2c"].map((c) => kit.plain(c, 0.35, { clearcoat: 0.6 }));
    for (let i = 0; i < 120; i++) {
      const [a, y] = [i * 2.4, 0.13 + (i / 120) * (tall * 0.82)];
      const olive = kit.add(one, olives[i % 3] as Material);
      olive.position.set((r - 0.14) * Math.sin(a), y, (r - 0.14) * Math.cos(a));
      olive.scale.y = 1.2;
      olive.rotation.z = next() * 3;
    }
    glass(kit, [[0.001, 0], [r * 0.95, 0], [r, 0.06], [r, tall * 0.86], [r * 0.84, tall * 0.97], [r * 0.84, tall]], 0.22);
    label(kit, r, h, tall * 0.16);
    round(kit, r * 0.86, 0.045, tall, kit.plain("#c4502f", 0.7));
    glass(kit, [[r * 0.92, tall + 0.045], [r * 0.92, tall + 0.12], [r * 0.8, tall + 0.2], [0.001, tall + 0.23]], 0.45);
    const wire = steel(kit);
    for (const y of [tall * 0.93, tall + 0.09]) { const ring = kit.add(new TorusGeometry(r * 0.92, 0.018, 8, 60), wire); ring.rotation.x = Math.PI / 2; ring.position.y = y; }
    kit.add(tubeOf([[-0.12, tall + 0.09, r * 0.92], [-0.13, tall - 0.12, r * 1.06], [-0.1, tall - 0.42, r * 1.06], [0, tall - 0.46, r * 1.07], [0.1, tall - 0.42, r * 1.06], [0.13, tall - 0.12, r * 1.06], [0.12, tall + 0.09, r * 0.92]], 0.018), wire);
    kit.footprint(true, l, l);
  },
  // ───────────── tins, tubs and buckets ─────────────
  pail: (kit, l, _w, h) => {
    const [r, metal] = [l / 2, steel(kit)];
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap")).position.y = 0.05;
    kit.add(lathe([[0.001, 0.02], [r * 0.97, 0.02], [r + 0.02, 0], [r + 0.02, 0.04], [r, 0.055]]), metal);
    kit.add(lathe([[r, h + 0.04], [r + 0.035, h + 0.05], [r + 0.035, h + 0.1], [r * 0.94, h + 0.12], [r * 0.92, h + 0.08], [0.001, h + 0.08]]), metal);
    for (const s of [1, -1]) {
      const ear = kit.add(new CylinderGeometry(0.1, 0.1, 0.03, 28), metal);
      ear.rotation.z = Math.PI / 2;
      ear.position.set(s * (r + 0.015), h * 0.84, 0);
    }
    const arc = Array.from({ length: 17 }, (_, i): P3 => { const a = (i / 16) * Math.PI; return [Math.cos(a) * (r + 0.05), h * 0.84 + Math.sin(a) * (r + 0.24), -Math.sin(a) * 0.22]; });
    kit.add(tubeOf(arc, 0.024, 90), metal);
    const grip = kit.add(new CylinderGeometry(0.06, 0.06, 0.5, 20), kit.plain("#f3efe6", 0.5));
    grip.rotation.z = Math.PI / 2;
    grip.position.set(0, h * 0.84 + r + 0.24, -0.22);
    kit.footprint(true, l, l);
  },
  bucket: (kit, l, w, h) => {
    tub(kit, l, w, h);
    const next = scatter(31);
    const crumbs = ["#c9822f", "#d8993f", "#b96f24"].map((c) => kit.plain(c, 0.85, { bumpMap: kit.grain, bumpScale: 9 }));
    const piece = [0, 1, 2].map((n) => {
      const made = new SphereGeometry(0.34, 40, 28);
      const p = made.getAttribute("position");
      for (let i = 0; i < p.count; i++) {
        const [x, y, z] = [p.getX(i), p.getY(i), p.getZ(i)];
        const k = 1 + 0.12 * Math.sin(x * 11 + n * 2) * Math.sin(y * 9 + n) + 0.05 * Math.sin(z * 17 + x * 12);
        p.setXYZ(i, x * k * 1.25, y * k * 0.85, z * k);
      }
      made.computeVertexNormals();
      return made;
    });
    for (let i = 0; i < 17; i++) {
      const [a, k] = [i * 2.4, Math.sqrt(i / 17) * (l / 2 - 0.3)];
      const mesh = kit.add(piece[i % 3] as BufferGeometry, crumbs[i % 3] as Material);
      mesh.position.set(Math.cos(a) * k, h + 0.3 - 0.36 * (k / (l / 2)) ** 2, Math.sin(a) * k);
      mesh.rotation.set(next() * 3, next() * 3, next() * 3);
    }
  },
  paper_tube: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(wall(h, () => r, 72, 2), kit.printed("wrap")).position.y = 0.05;
    const ends = lidded(kit, 0.75);
    kit.add(lathe([[0.001, 0], [r * 1.02, 0], [r * 1.02, 0.06], [r, 0.06]]), ends);
    kit.add(lathe([[r, h * 0.94], [r * 1.03, h * 0.94], [r * 1.03, h + 0.09], [r * 1.02, h + 0.1], [r * 0.95, h + 0.1], [r * 0.94, h + 0.08], [0.001, h + 0.08]]), ends);
    kit.footprint(true, l, l);
  },
  // ───────────── boxes with a shape of their own ─────────────
  hex_box: (kit, l, _w, h) => {
    const r = l / 2;
    kit.add(edged(6, h, r), kit.printed("wrap"));
    kit.add(edged(6, 0.3, r * 1.03), deeper(kit)).position.y = h - 0.02;
    kit.add(flatTop(6, r * 1.03), deeper(kit)).position.y = h + 0.28;
    const inlay = kit.add(flatTop(6, r * 0.8), kit.plain(({ ink }) => ink, 0.6));
    inlay.position.y = h + 0.284;
    inlay.castShadow = false;
    kit.add(flatTop(6, r * 0.77), deeper(kit)).position.y = h + 0.288;
    kit.footprint(true, l * 0.95, l * 0.95);
  },
  pyramid_box: (kit, l, w, h) => {
    const [half, tip] = [{ x: l / 2, z: w / 2 }, 0.1];
    (["front", "right", "back", "left"] as const).forEach((side, i) => {
      const [x, z] = i % 2 ? [half.z, half.x] : [half.x, half.z];
      const at = (v: number) => tip + (1 - tip) * v;
      kit.add(sheetOf(1, 24, (u, v) => [(u - 0.5) * 2 * x * at(v), h * (1 - v), z * at(v)], (u, v) => [0.5 + (u - 0.5) * at(v), v]), kit.printed(side)).rotation.y = (i * Math.PI) / 2;
    });
    const tie = kit.plain(({ ink }) => ink, 0.45, { side: DoubleSide, sheen: 0.6 });
    const knot = kit.add(new SphereGeometry(0.1, 20, 14), tie);
    knot.position.y = h + 0.02;
    for (const s of [1, -1]) {
      const loop = kit.add(new TorusGeometry(0.15, 0.03, 10, 32), tie);
      loop.position.set(s * 0.19, h + 0.09, 0);
      loop.scale.set(1.25, 0.75, 2);
      loop.rotation.z = s * 0.35;
    }
    kit.footprint(false);
  },
  pillow_box: (kit, l, w, h) => {
    const dish = (v: number) => 0.13 * l * Math.sin(Math.PI * v);
    const top = (s: number) => sheetOf(24, 32, (u, v) => [(u - 0.5) * (l - 2 * dish(v)), h / 2 + (s * h * Math.sin(Math.PI * v)) / 2, (v - 0.5) * w]);
    kit.add(top(1), kit.printed("top"));
    kit.add(top(-1), own(kit));
    for (const s of [1, -1]) kit.add(sheetOf(12, 24, (u, v) => { const k = Math.sin(Math.PI * v); return [s * (l / 2 - dish(v) - 0.1 * k * (1 - (2 * u - 1) ** 2)), h / 2 + (u - 0.5) * h * k, (v - 0.5) * w]; }), deeper(kit));
    kit.footprint(false, l * 0.7, w * 0.5);
  },
  petal_box: (kit, l, _w, h) => {
    const r = l / 2;
    const n = 8;
    kit.add(edged(n, h, r, r * 0.86), kit.printed("wrap"));
    const leaves = [own(kit), deeper(kit)];
    for (let i = 0; i < n; i++) {
      const leaf = sheetOf(14, 14, (u, v) => {
        const reach = r * 0.985 * (1 - 1.12 * v);
        const wide = Math.tan(Math.PI / n) * r * 0.97 * (1 - v ** 2.2) * 2;
        return [(u - 0.5) * wide + 0.16 * v * r, h + 0.34 * Math.sin(v * 1.5) + (u - 0.5) * 0.1 * v + 0.004 * i, reach];
      });
      kit.add(leaf, leaves[i % 2] as Material).rotation.y = (i / n) * TURN;
    }
    kit.footprint(true, l * 0.9, l * 0.9);
  },
  handle_box: (kit, l, w, h) => {
    const seam = 0.66;
    sides(kit, { x: l * 0.485, z: w * 0.485, y: 0 }, { x: l * 0.485, z: w * 0.485, y: h * seam }, 1 - seam, 1);
    sides(kit, { x: l / 2, z: w / 2, y: h * seam }, { x: l / 2, z: w / 2, y: h }, 0, 1 - seam);
    kit.add(plate(l / 2, w / 2, h), kit.printed("top"));
    kit.add(plate(l / 2, w / 2, h * seam, false), own(kit));
    const strap = kit.plain(({ ink }) => ink, 0.8, { side: DoubleSide });
    const [x, z] = [l * 0.34, -w * 0.3];
    kit.add(band([[-x, h * 0.98, z], [-x * 0.96, h + 0.34, z], [-x * 0.6, h + 0.62, z], [0, h + 0.68, z], [x * 0.6, h + 0.62, z], [x * 0.96, h + 0.34, z], [x, h * 0.98, z]], 0.14), strap).rotation.x = 0;
    for (const s of [1, -1]) slab(kit, 0.24, 0.02, 0.1, [s * x, h + 0.01, z], strap, 0.008);
    kit.footprint(false);
  },
  choco_box: (kit, l, w, h) => {
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h }, 0, 1, undefined, true);
    const [dark, foil] = [kit.plain("#4a2817", 0.4, { clearcoat: 0.3 }), kit.plain("#d9c08a", 0.35, { metalness: 1, bumpMap: kit.grain, bumpScale: 5 })];
    slab(kit, l * 0.93, 0.34, w * 0.8, [0, h + 0.02, 0], foil, 0.02);
    slab(kit, l * 0.88, 0.62, w * 0.5, [0, h + 0.2, 0], dark, 0.02);
    for (let i = 0; i < 3; i++) slab(kit, l * 0.25, 0.27, w * 0.68, [(i - 1) * l * 0.29, h + 0.35, 0], dark, 0.03);
    kit.footprint(false);
  },
  window_box: (kit, l, w, h) => {
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h });
    kit.add(plate(l / 2, w / 2, h), kit.printed("top"));
    const [half, low, high, z] = [l * 0.39, h * 0.06, h * 0.45, w / 2];
    slab(kit, half * 2 + 0.05, high - low + 0.05, 0.012, [0, (low + high) / 2, z], deeper(kit), 0.005);
    slab(kit, half * 2, high - low, 0.012, [0, (low + high) / 2, z + 0.004], kit.plain("#3a261a", 0.95), 0.005);
    const biscuit = ["#c98f4d", "#d9a662", "#b87d3d"].map((c) => kit.plain(c, 0.85, { bumpMap: kit.grain, bumpScale: 5 }));
    const chip = kit.plain("#43271a", 0.5);
    const r = (high - low) / 4;
    const n = Math.floor((half * 2) / (r * 2));
    for (let j = 0; j < 2; j++) for (let i = 0; i < n; i++) {
      const [x, y] = [((i + 0.5) / n - 0.5) * half * 2, low + r + j * r * 2];
      const one = kit.add(new CylinderGeometry(r * 0.94, r * 0.94, 0.05, 36), biscuit[(i + j) % 3] as Material);
      one.rotation.x = Math.PI / 2;
      one.position.set(x, y, z + 0.02);
      for (let k = 0; k < 5; k++) kit.add(new SphereGeometry(r * 0.13, 10, 8), chip).position.set(x + Math.cos(k * 2.4 + i) * r * 0.55 * (k ? 1 : 0), y + Math.sin(k * 2.4 + i) * r * 0.55 * (k ? 1 : 0), z + 0.045);
    }
    over(slab(kit, half * 2, high - low, 0.01, [0, (low + high) / 2, z + 0.075], plastic(kit, 0.16, 0.05), 0.004), 4);
    kit.footprint(false);
  },
  display_box: (kit, l, w, h) => {
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h }, 0, 1, undefined, true);
    const bars = [kit.plain(({ ink }) => ink, 0.35, { clearcoat: 0.4 }), deeper(kit, 0.35)];
    for (let i = 0; i < 7; i++) {
      const bar = slab(kit, l * 0.88, h * 0.95, 0.09, [0, h * 0.72, ((i + 0.5) / 7 - 0.5) * w * 0.84], bars[i % 2] as Material, 0.03);
      bar.rotation.x = -0.12;
    }
    const x = l / 2;
    const [low, top] = [h * 0.8, h + 0.95];
    const back = new Outline();
    back.moveTo(-x, 0.02);
    back.lineTo(x, 0.02);
    back.lineTo(x, low + 0.4);
    back.bezierCurveTo(x, top - 0.05, x * 0.55, top, 0, top);
    back.bezierCurveTo(-x * 0.55, top, -x, top - 0.05, -x, low + 0.4);
    kit.add(new ExtrudeGeometry(back, { depth: 0.03, bevelEnabled: false, curveSegments: 24 }), kit.plain(({ ink }) => ink, 0.7)).position.z = -w / 2 - 0.02;
    kit.footprint(false);
  },
  wood_box: (kit, l, w, h) => {
    const wood = kit.plain("#d3a971", 0.75, { bumpMap: kit.grain, bumpScale: 3 });
    const [L, W] = [l * 1.75, w * 0.985];
    slab(kit, L, h * 0.8, W, [0, h * 0.4, 0], wood, 0.02);
    slab(kit, L * 1.01, h * 0.17, W * 1.008, [0, h * 0.9, 0], wood, 0.02);
    const line = kit.plain("#8f6a3d", 0.9);
    for (const s of [1, -1]) for (let i = 1; i < 4; i++) slab(kit, (L - l) / 2 - 0.04, 0.004, 0.008, [s * (l / 2 + (L - l) / 4), h * 0.987, (i / 4 - 0.5) * W], line, 0.001);
    sides(kit, { x: l / 2, z: w / 2 + 0.006, y: 0 }, { x: l / 2, z: w / 2 + 0.006, y: h });
    kit.add(plate(l / 2, w / 2 + 0.006, h + 0.002), kit.printed("top"));
    kit.footprint(false, L, w);
  },
  cloth_wrap: (kit, l, w, h) => {
    const bulge = (v: number) => 0.05 * Math.sin(Math.PI * v);
    (["front", "right", "back", "left"] as const).forEach((side, i) => {
      const [a, b] = i % 2 ? [w, l] : [l, w];
      kit.add(sheetOf(14, 14, (u, v) => [(u - 0.5) * a, h * (1 - v), b / 2 + bulge(v) * Math.sin(Math.PI * u) + 0.012 * Math.sin(u * 14 + v * 8) * Math.sin(Math.PI * u) * Math.sin(Math.PI * v)]), kit.printed(side)).rotation.y = (i * Math.PI) / 2;
    });
    const cloth = own(kit, 0.95, { sheen: 0.4 });
    const corner = (a: number) => 1 / Math.max(Math.abs(Math.cos(a)), Math.abs(Math.sin(a)));
    // Four corners drawn up into a knot.
    kit.add(sheetOf(128, 18, (u, v) => {
      const a = (u - 0.5) * TURN;
      const k = v ** 0.8;
      const fold = 0.035 * Math.sin(a * 10) * Math.sin(Math.PI * Math.min(1, v * 1.02));
      const out = 0.1 + (corner(a) - 0.1) * k;
      return [Math.sin(a) * out * (l / 2), h + 0.32 * (1 - v) ** 1.7 + fold, Math.cos(a) * out * (w / 2)];
    }), cloth);
    const knot = kit.add(new SphereGeometry(0.17, 28, 20), cloth);
    knot.position.y = h + 0.36;
    knot.scale.set(1.15, 0.8, 1);
    for (const [turn, s] of [[0.35, 1], [0.35, -1], [-0.9, 1], [-0.9, -1]] as const) {
      const ear = kit.add(sheetOf(10, 18, (u, v) => { const k = 1 - v; return [s * (0.06 + 0.62 * k), h + 0.38 + 0.36 * Math.sin(k * 2.1) + (u - 0.5) * 0.1, (u - 0.5) * 0.46 * Math.sin(Math.PI * Math.min(1, 0.12 + k * 0.86)) + 0.02 * Math.sin(k * 9)]; }), cloth);
      ear.rotation.y = turn;
    }
    kit.footprint(false);
  },
  fruit_tray: (kit, l, w, h) => {
    const [L, W] = [l * 2.05, w * 0.96];
    const tray = pulp(kit);
    sides(kit, { x: L * 0.46, z: W * 0.44, y: 0 }, { x: L / 2, z: W / 2, y: h * 0.52 }, 0, 1, [tray, tray, tray, tray]);
    kit.add(plate(L * 0.47, W * 0.45, 0.04), tray);
    slab(kit, L * 1.02, 0.03, W * 1.02, [0, h * 0.5, 0], tray, 0.01).visible = false;
    const [r, skins] = [0.34, ORANGES.map((c) => kit.plain(c, 0.58, { bumpMap: kit.grain, bumpScale: 2 }))];
    const n = Math.round(L / (r * 2));
    for (let i = 0; i < n; i++) for (const s of [1, -1]) kit.add(new SphereGeometry(r, 28, 20), skins[(i + (s > 0 ? 1 : 0)) % 3] as Material).position.set(((i + 0.5) / n - 0.5) * L * 0.95, r + 0.06, s * W * 0.235);
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h });
    kit.add(plate(l / 2, w / 2, h), kit.printed("top"));
    kit.footprint(false, L, w);
  },
  meal_sleeve: (kit, l, w, h) => {
    const [L, W] = [l * 1.55, w * 0.97];
    const tray = kit.plain("#22201f", 0.5, { side: DoubleSide });
    sides(kit, { x: L * 0.45, z: W * 0.42, y: 0 }, { x: L / 2, z: W / 2, y: h * 0.86 }, 0, 1, [tray, tray, tray, tray]);
    kit.add(plate(L * 0.49, W * 0.48, h * 0.5), kit.plain("#e9d9b4", 0.9, { bumpMap: kit.grain, bumpScale: 9 }));
    const next = scatter(47);
    const bits = ["#4f8f3a", "#c94f2e", "#e2a63b", "#7a4424"].map((c) => kit.plain(c, 0.6));
    for (let i = 0; i < 70; i++) {
      const bit = kit.add(new CapsuleGeometry(0.045, 0.08, 4, 10), bits[i % 4] as Material);
      bit.position.set((i % 2 ? 1 : -1) * (l / 2 + next() * (L - l) * 0.42), h * 0.55 + next() * 0.06, (next() - 0.5) * W * 0.84);
      bit.rotation.set(next() * 3, next() * 3, next() * 3);
    }
    over(kit.add(plate(L / 2, W / 2, h * 0.87), plastic(kit, 0.16, 0.05)), 3);
    sides(kit, { x: l / 2, z: w / 2, y: 0 }, { x: l / 2, z: w / 2, y: h });
    kit.add(plate(l / 2, w / 2, h), kit.printed("top"));
    kit.footprint(false, L, w);
  },
  // ───────────── film and paper, filled ─────────────
  chips: (kit, l, w, h) => {
    pillow(kit, l, w, h, 0.05, 0);
    const seal = own(kit, 0.4);
    for (const y of [0.05, h - 0.05]) for (let i = 0; i < 4; i++) slab(kit, l, 0.012, 0.022, [0, y + (i - 1.5) * 0.026, 0], seal, 0.004);
  },
  choco_bar: (kit, l, w, h) => {
    const side = sheetOf(60, 24, (u, v) => {
      const k = Math.min(1, Math.max(0, (Math.min(u, 1 - u) - 0.06) / 0.05));
      const full = Math.min(1, Math.max(0, Math.sin(Math.PI * v)) ** 0.25) * k * k * (3 - 2 * k);
      const jag = u < 0.004 || u > 0.996 ? 0.025 * (Math.round(v * 24) % 2) : 0;
      return [(u - 0.5) * l + (u < 0.5 ? jag : -jag), h * (1 - v), 0.006 + (w / 2) * full + 0.006 * Math.sin(u * 90) * (1 - k)];
    });
    kit.add(side, kit.printed("front"));
    kit.add(side, kit.printed("back")).rotation.y = Math.PI;
    kit.footprint(false, l * 0.86, w);
  },
  big_sack: (kit, l, w, h) => {
    pillow(kit, l, w, h, 0.02, 0.05);
    slab(kit, l * 1.01, 0.24, 0.06, [0, h - 0.06, 0], deeper(kit, 0.9), 0.02);
    const thread = kit.plain(({ ink }) => ink, 0.8);
    for (let i = 0; i < 24; i++) slab(kit, l * 0.026, 0.016, 0.07, [((i + 0.5) / 24 - 0.5) * l * 0.97, h - 0.08, 0], thread, 0.005);
  },
  spout_pouch: (kit, l, w, h) => {
    soft(kit, l, w, h, panel(l, h * 0.9, h), h * 0.9);
    round(kit, 0.12, 0.14, h - 0.03, kit.plain("#f7f4ee", 0.4));
    round(kit, 0.2, 0.19, h + 0.09, lidded(kit));
  },
  drink_pouch: (kit, l, w, h) => {
    soft(kit, l, w, h, panel(l, h * 0.92, h), h * 0.92);
    const straw = lidded(kit);
    kit.add(tubeOf([[l * 0.2, h * 0.84, 0.05], [l * 0.24, h * 1.02, 0.12], [l * 0.28, h * 1.16, 0.16], [l * 0.33, h * 1.21, 0.18], [l * 0.55, h * 1.27, 0.2]], 0.032), straw);
  },
  stick_packs: (kit, l, w, h) => {
    const side = sheetOf(16, 40, (u, v) => {
      const across = Math.max(0, Math.sin(Math.PI * u)) ** 0.5;
      const k = Math.min(1, Math.max(0, (Math.min(v, 1 - v) - 0.04) / 0.12));
      return [(u - 0.5) * l, h * (1 - v), 0.006 + (w / 2) * across * k];
    });
    for (const [x, z, lean] of [[-l * 1.12, -0.12, 0.07], [0, 0.05, 0], [l * 1.12, -0.12, -0.07]] as const) for (const [name, turn] of [["front", 0], ["back", Math.PI]] as const) {
      const mesh = kit.add(side, kit.printed(name));
      mesh.position.set(x, 0, z);
      mesh.rotation.set(0, turn, turn ? -lean : lean);
    }
    kit.footprint(false, l * 3.3, w);
  },
  blister: (kit, l, _w, h) => {
    const hole = new Path();
    hole.absellipse(0, h - 0.13, 0.17, 0.05, 0, TURN, false, 0);
    const card = panel(l, 0, h, hole);
    kit.add(cut(card, l, h, 0.012), kit.printed("front"));
    kit.add(cut(card, l, h, 0.012), kit.printed("back")).rotation.y = Math.PI;
    const [y, tall] = [h * 0.26, h * 0.38];
    slab(kit, l * 0.76, tall + 0.08, 0.02, [0, y, 0.02], plastic(kit, 0.3, 0.1), 0.01);
    const tone = lidded(kit);
    const loop = kit.add(new TorusGeometry(tall * 0.32, 0.03, 12, 60), kit.plain("#f7f4ee", 0.35));
    loop.position.set(0, y, 0.14);
    for (const s of [1, -1]) {
      const bud = kit.add(new CapsuleGeometry(0.075, 0.1, 6, 16), tone);
      bud.position.set(s * tall * 0.33, y - tall * 0.18, 0.16);
    }
    const dome = kit.add(new RoundedBoxGeometry(l * 0.68, tall, 0.34, 6, 0.12), plastic(kit, 0.2, 0.04));
    dome.position.set(0, y, 0.16);
    over(dome, 4);
    kit.footprint(false, l, 0.4);
  },
  wax_wrap: (kit, l, w, h) => {
    // A sweet twisted at both ends.
    const side = (s: number) => sheetOf(72, 24, (u, v) => {
      const x = (u - 0.5) * 2;
      const twist = Math.exp(-(((Math.abs(x) - 0.68) / 0.07) ** 2));
      const fan = Math.abs(x) > 0.68 ? 0.62 + 0.38 * ease(0.68, 1, Math.abs(x)) : 1;
      const tall = (h / 2) * fan * (1 - 0.72 * twist);
      const a = (v - 0.5) * Math.PI;
      const deep = Math.abs(x) < 0.68 ? (w / 2) * (1 - twist * 0.8) : 0.05 + 0.05 * Math.sin(v * 30);
      return [(x * l) / 2, h / 2 - Math.sin(a) * tall, s * (Math.cos(a) * deep + 0.004)];
    });
    kit.add(side(1), kit.printed("front"));
    kit.add(side(1), kit.printed("back")).rotation.y = Math.PI;
    kit.footprint(false, l * 0.6, w);
  },
};

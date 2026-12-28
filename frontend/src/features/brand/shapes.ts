import {
  BackSide, BufferGeometry, CapsuleGeometry, CatmullRomCurve3, CircleGeometry, CylinderGeometry, DoubleSide, Float32BufferAttribute, SphereGeometry, TorusGeometry, TubeGeometry, Vector3,
} from "three";
import type { Material, Mesh } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { Side } from "../designs/model";
import { luminance } from "../designs/model";
import { BAGS } from "./bags";
import { CANS } from "./cans";
import { GOODS } from "./goods";
import type { Kit, Shape } from "./kit";
import { PAPER, TURN, ease, lathe, over, plastic, plate, rim, scatter, sheetOf, sides, taper, tub, wall } from "./kit";
import { PAPER_BAGS } from "./paperbags";
import { SHELF } from "./shelf";
import type { PackCode } from "./packs";

/**
 * The shapes food and drinks are sold in: cups of every kind, bowls, and boxes
 * that open like a book. Pictures to choose a direction from, not cutting drawings.
 */
// ───────────── drinks ─────────────

type Glass = "clear" | "frost" | "black";
interface Drink { top: string; low: string; pearls?: boolean; ice?: boolean }
const LATTE: Drink = { top: "#7b4a2a", low: "#e6c9a4", ice: true };
const MILK_TEA: Drink = { top: "#c99a6b", low: "#e2bf97", pearls: true };
const MATCHA: Drink = { top: "#8fae5a", low: "#f0ead6", ice: true };
const ORANGE: Drink = { top: "#f49a2a", low: "#f7b64a", ice: true };
const BERRY: Drink = { top: "#e2607a", low: "#f3a9b4", ice: true };
const CREAM: Drink = { top: "#f3d9c4", low: "#f0b9b0", pearls: true };

/** Two colours running into each other, as a drink poured in layers. */
function layered(kit: Kit, shape: BufferGeometry, { top, low }: Drink, h: number): void {
  const place = shape.getAttribute("position");
  const rgb = (hex: string) => [1, 3, 5].map((i) => (parseInt(hex.slice(i, i + 2), 16) / 255) ** 2.2);
  const [a, b] = [rgb(top), rgb(low)];
  const colors: number[] = [];
  for (let i = 0; i < place.count; i++) {
    const k = ease(0.34, 0.68, place.getY(i) / h + 0.05 * Math.sin(place.getX(i) * 7 + place.getZ(i) * 4));
    colors.push(...a.map((c, n) => c * k + (b[n] ?? 0) * (1 - k)));
  }
  shape.setAttribute("color", new Float32BufferAttribute(colors, 3));
  kit.add(shape, kit.plain("#ffe6cc", 0.6, { vertexColors: true }));
}

function straw(kit: Kit, y: number, long: number, lean = 0.13, thick = 0.045): void {
  const tube = kit.add(new CylinderGeometry(thick, thick, long, 20, 1, true), kit.plain(({ ink }) => ink, 0.5, { side: DoubleSide }));
  tube.position.set(0.08 + lean * 0.5, y, -0.04);
  tube.rotation.z = -lean;
}

type Cover = "flat" | "dome" | "none";
/** A plastic cup and what is in it. */
function glass(r: (v: number, a: number) => number, drink: Drink, cover: Cover, look: Glass = "clear", rows = 32): Shape {
  return (kit, _l, w, h) => {
    const full = 0.86;
    const radius = (v: number, a: number) => r(v, a);
    if (look === "black") {
      kit.add(wall(h, radius, 96, rows), kit.plain("#17181a", 0.22, { clearcoat: 0.6, side: DoubleSide }));
      const top = kit.add(new CircleGeometry(radius(0.12, 0) * 0.96, 48), kit.plain("#3b2416", 0.2));
      top.rotation.x = -Math.PI / 2;
      top.position.y = h * 0.88;
    } else {
      const inside = sheetOf(96, rows, (u, v) => {
        const [a, k] = [(u - 0.5) * TURN, 1 - full + v * full];
        const q = Math.max(0.01, radius(k, a) - 0.02);
        return [q * Math.sin(a), Math.max(0.03, h * (1 - k)), q * Math.cos(a)];
      });
      layered(kit, inside, drink, h);
      const lid = kit.add(new CircleGeometry(radius(1 - full, 0) - 0.02, 48), kit.plain(drink.top, 0.25));
      lid.rotation.x = -Math.PI / 2;
      lid.position.y = h * full;
      const next = scatter(71);
      if (drink.ice) {
        const ice = kit.plain("#ffffff", 0.12, { transparent: true, opacity: 0.5, envMapIntensity: 1.8 });
        for (let i = 0; i < 9; i++) {
          const cube = kit.add(new RoundedBoxGeometry(0.2, 0.2, 0.2, 2, 0.04), ice);
          const a = i * 2.4;
          const far = (radius(0.2, a) - 0.17) * Math.sqrt((i + 0.5) / 9);
          cube.position.set(far * Math.sin(a), h * (full - 0.01) + next() * 0.05, far * Math.cos(a));
          cube.rotation.set(next() * 3, next() * 3, next() * 3);
          over(cube, 1);
        }
      }
      if (drink.pearls) {
        const pearl = kit.plain("#1d0f0a", 0.18, { clearcoat: 0.6 });
        const ball = new SphereGeometry(0.052, 14, 10);
        for (let row = 0; row < 3; row++)
          for (let i = 0; i < 22; i++) {
            if (row === 2 && next() < 0.45) continue;
            const a = ((i + (row % 2) / 2 + next() * 0.3) / 22) * TURN;
            const v = 0.955 - row * 0.062 - next() * 0.02;
            const q = Math.max(0.05, radius(v, a) - 0.05);
            kit.add(ball, pearl).position.set(q * Math.sin(a), h * (1 - v), q * Math.cos(a));
          }
      }
      over(kit.add(wall(h, radius, 96, rows), plastic(kit, look === "frost" ? 0.5 : 0.06, look === "frost" ? 0.6 : 0.05)), 2);
    }
    // The print sits on the outside of the wall.
    over(kit.add(wall(h, (v, a) => radius(v, a) + 0.004, 96, rows), kit.printed("wrap")), 3);
    const top = radius(0, 0);
    const rim = kit.add(new TorusGeometry(top + 0.006, 0.016, 10, 72), look === "black" ? kit.plain("#17181a", 0.25) : plastic(kit, 0.6));
    rim.rotation.x = Math.PI / 2;
    rim.position.y = h;
    if (cover !== "none") {
      const dome = cover === "dome";
      const shape: [number, number][] = dome
        ? [[top + 0.02, h - 0.04], [top + 0.03, h + 0.03], ...Array.from({ length: 11 }, (_, i): [number, number] => { const a = (i / 10) * 1.32; return [top * Math.cos(a), h + 0.05 + top * 0.86 * Math.sin(a)]; })]
        : [[top + 0.02, h - 0.05], [top + 0.032, h + 0.02], [top - 0.01, h + 0.05], [top - 0.05, h + 0.05], [top - 0.07, h + 0.02], [0.07, h + 0.02]];
      over(kit.add(lathe(shape), plastic(kit, dome ? 0.24 : 0.42)), 4);
      straw(kit, h * (dome ? 0.95 : 0.86) + 0.35, h * 0.8 + 0.7, 0.13, drink.pearls ? 0.062 : 0.042);
    }
    kit.footprint(true, w * 1.05, w * 1.05);
  };
}
/** Straight sides that round in at the foot. */
const rounded = (top: number, low: number) => (v: number) => (v < 0.7 ? top + (low * 1.12 - top) * (v / 0.7) : low * 1.12 * (0.52 + 0.48 * Math.sqrt(Math.max(0, 1 - ((v - 0.7) / 0.3) ** 2))));
/** A square with soft corners. */
const squared = (half: (v: number) => number) => (v: number, a: number) => half(v) / (Math.abs(Math.cos(a)) ** 7 + Math.abs(Math.sin(a)) ** 7) ** (1 / 7);
/** Five toes at the foot. */
const paw = (top: number, low: number) => (v: number, a: number) => rounded(top, low)(v) + 0.07 * ease(0.52, 0.72, v) * (1 - ease(0.9, 1, v)) * (Math.abs(Math.cos(a * 2.5)) ** 0.8 - 0.35);

// ───────────── paper cups and tubs ─────────────

function hotLid(kit: Kit, top: number, h: number): void {
  const at: [number, number][] = [[top + 0.012, h - 0.075], [top + 0.034, h - 0.06], [top + 0.036, h + 0.015], [top + 0.012, h + 0.035], [top - 0.02, h + 0.05], [top - 0.05, h + 0.17], [top - 0.075, h + 0.185], [top - 0.1, h + 0.17], [top - 0.115, h + 0.12], [0.001, h + 0.12]];
  kit.add(lathe(at), kit.plain(({ base }) => (luminance(base) > 0.35 ? "#26211f" : PAPER), 0.38, { side: DoubleSide }));
}
const paperLid = (kit: Kit, top: number, h: number) =>
  kit.add(lathe([[top + 0.02, h - 0.11], [top + 0.035, h - 0.1], [top + 0.035, h + 0.03], [top + 0.015, h + 0.045], [top - 0.03, h + 0.045], [top - 0.045, h + 0.02], [0.001, h + 0.02]]), kit.plain(({ base }) => base, 0.8, { side: DoubleSide }));

// ───────────── food ─────────────

/** Leaves, tomatoes, carrots and seeds, heaped in a bowl. */
function salad(kit: Kit, y: number, half: number, square = false): void {
  const next = scatter(23);
  const spot = (far: number): [number, number] => {
    if (square) return [(next() * 2 - 1) * half * far, (next() * 2 - 1) * half * far];
    const [a, r] = [next() * TURN, Math.sqrt(next()) * half * far];
    return [r * Math.cos(a), r * Math.sin(a)];
  };
  const heap = (x: number, z: number) => y + 0.13 * Math.max(0, 1 - (x * x + z * z) / (half * half * 1.4));
  const bed = kit.add(new SphereGeometry(half * 0.98, 32, 12, 0, TURN, 0, Math.PI / 2), kit.plain("#3f6a24", 0.8));
  bed.scale.y = 0.16 / half;
  bed.position.y = y - 0.03;
  const greens = ["#5d9a34", "#7fb64a", "#3f7a2a", "#93c25a", "#6b2c46"].map((c) => kit.plain(c, 0.55, { side: DoubleSide }));
  const leaf = [0, 1, 2].map((n) => sheetOf(14, 8, (u, v) => {
    const [a, k] = [u * TURN, 1 - v];
    const frill = 1 + 0.13 * Math.sin(a * 7 + n);
    return [0.2 * k * frill * Math.cos(a), 0.07 * k * k + 0.03 * k * Math.sin(a * 5 + n * 2), 0.14 * k * frill * Math.sin(a)];
  }));
  for (let i = 0; i < 54; i++) {
    const [x, z] = spot(0.86);
    const mesh = kit.add(leaf[i % 3] as BufferGeometry, greens[i % 5] as Material);
    mesh.position.set(x, heap(x, z) + next() * 0.05, z);
    mesh.rotation.set((next() - 0.5) * 1.5, next() * 6, (next() - 0.5) * 1.5);
  }
  const place = (mesh: Mesh, up: number) => {
    const [x, z] = spot(0.72);
    mesh.position.set(x, heap(x, z) + up, z);
    mesh.rotation.set(next(), next() * 6, next());
  };
  const [tomato, carrot, corn] = [kit.plain("#d5321f", 0.25, { clearcoat: 0.5 }), kit.plain("#ee8a2c", 0.5), kit.plain("#f5cf52", 0.45)];
  for (let i = 0; i < 6; i++) place(kit.add(new SphereGeometry(0.085, 18, 12, 0, TURN, 0, Math.PI * 0.6), tomato), 0.07);
  for (let i = 0; i < 22; i++) place(kit.add(new CapsuleGeometry(0.012, 0.2, 3, 6), carrot), 0.08);
  for (let i = 0; i < 16; i++) place(kit.add(new SphereGeometry(0.026, 8, 6), corn), 0.09);
}

// ───────────── boxes that flare ─────────────

/** Opens like a book: the lid and the tray lean towards each other. */
const clam = (lean: number, seam: number): Shape => (kit, l, w, h) => {
  const [x, z, mid] = [l / 2, w / 2, h * seam];
  const skins = sides(kit, { x: x - lean, z: z - lean, y: 0 }, { x: x - 0.012, z: z - 0.012, y: mid }, 1 - seam, 1);
  sides(kit, { x, z, y: mid }, { x: x - lean * 1.15, z: z - lean * 1.15, y: h }, 0, 1 - seam, skins);
  // The edge where they meet, and the tab that closes it.
  const edge = kit.plain(({ base }) => base, 0.85);
  kit.add(new RoundedBoxGeometry(l + 0.03, 0.028, w + 0.03, 2, 0.012), edge).position.y = mid;
  kit.add(plate(x - lean * 1.15, z - lean * 1.15, h), kit.printed("top"));
  kit.footprint(false, l * 0.94, w * 0.94);
};

/** Pressed fibre: soft corners, a deep lid. */
const fibre: Shape = (kit, l, w, h) => {
  const body = kit.plain(({ base }) => base, 0.92, { bumpMap: kit.grain, bumpScale: 1.4 });
  const half = (y: number, tall: number, flip: boolean) => {
    const shape = sheetOf(96, 10, (u, v) => {
      const a = u * TURN;
      const k = flip ? 1 - v : v;
      const pull = 1 - 0.16 * k - 0.1 * ease(0.75, 1, k);
      const q = 1 / (Math.abs(Math.cos(a)) ** 6 + Math.abs(Math.sin(a)) ** 6) ** (1 / 6);
      return [(l / 2) * pull * q * Math.sin(a), y + (flip ? tall * k : -tall * k), (w / 2) * pull * q * Math.cos(a)];
    });
    kit.add(shape, body);
  };
  half(h * 0.46, h * 0.46, false);
  half(h * 0.5, h * 0.44, true);
  kit.add(new RoundedBoxGeometry(l + 0.07, 0.045, w + 0.07, 3, 0.02), body).position.y = h * 0.48;
  const top = kit.add(new RoundedBoxGeometry(l * 0.76, 0.06, w * 0.76, 4, 0.03), body);
  top.position.y = h * 0.925;
  kit.add(plate(l * 0.35, w * 0.35, h * 0.925 + 0.036), kit.printed("top"));
  kit.footprint(false, l * 0.86, w * 0.86);
};

const fries: Shape = (kit, l, w, h) => {
  const face = (tall: (u: number) => number, turn: number, side: Side) => {
    const shape = sheetOf(24, 12, (u, v) => {
      const y = tall(u) * (1 - v);
      const wide = 0.66 + 0.34 * (y / h);
      return [(u - 0.5) * l * wide, y, (w / 2) * Math.cos((u - 0.5) * Math.PI) ** 0.8 * (0.62 + 0.38 * (y / h)) + 0.004];
    }, (u, v) => [u, 1 - (tall(u) / h) * (1 - v)]);
    kit.add(shape, kit.printed(side)).rotation.y = turn;
    kit.add(shape, kit.plain(PAPER, 0.85, { side: BackSide })).rotation.y = turn;
  };
  face((u) => h * (0.86 - 0.16 * Math.sin(Math.PI * u)), 0, "front");
  face((u) => h * (0.9 + 0.1 * Math.sin(Math.PI * u)), Math.PI, "back");
  const next = scatter(9);
  const gold = ["#efbe55", "#e6ab3d", "#f3cd70"].map((c) => kit.plain(c, 0.55));
  for (let i = 0; i < 44; i++) {
    const long = h * (0.55 + next() * 0.3);
    const stick = kit.add(new RoundedBoxGeometry(0.075, long, 0.075, 1, 0.012), gold[i % 3] as Material);
    const x = (next() - 0.5) * l * 0.62;
    const lean = -x * 0.42 + (next() - 0.5) * 0.16;
    stick.rotation.set((next() - 0.5) * 0.12, 0, lean);
    stick.position.set(x - Math.sin(lean) * long * 0.2, h * (0.72 + next() * 0.16), (next() - 0.5) * w * 0.4 * Math.cos((x / l) * Math.PI) - 0.02);
  }
  kit.footprint(false, l * 0.68, w * 0.66);
};

const noodle: Shape = (kit, l, w, h) => {
  const [x, z, top] = [l / 2, w / 2, h * 0.8];
  sides(kit, { x: x * 0.76, z: z * 0.76, y: 0 }, { x, z, y: top });
  // Four flaps folded over each other, and the wire.
  const flap = kit.plain(({ base }) => base, 0.7, { side: DoubleSide });
  for (const s of [1, -1]) {
    kit.add(sheetOf(1, 6, (u, v) => [(u - 0.5) * l * (1 - 0.1 * v), top + (h - top) * Math.sin((v * Math.PI) / 2) ** 0.8 + (s > 0 ? 0.012 : 0), s * z * (1 - v * 1.12)]), flap);
    kit.add(sheetOf(1, 4, (u, v) => [s * x * (1 - 0.14 * v), top + (h - top) * v * 0.86, (u - 0.5) * w * (1 - v)]), flap);
  }
  kit.add(plate(x * 0.99, z * 0.99, top - 0.01), flap);
  const tab = kit.add(new RoundedBoxGeometry(l * 0.34, 0.016, z * 0.8, 2, 0.006), flap);
  tab.position.set(0, h - 0.035, z * 0.3);
  tab.rotation.x = 0.32;
  const wire = new CatmullRomCurve3([[-x - 0.01, top * 0.9], [-x * 0.98, h + 0.12], [-x * 0.55, h + 0.36], [x * 0.55, h + 0.36], [x * 0.98, h + 0.12], [x + 0.01, top * 0.9]].map(([a = 0, b = 0]) => new Vector3(a, b, 0)));
  kit.add(new TubeGeometry(wire, 60, 0.011, 8), kit.plain("#c9ccd0", 0.25, { metalness: 1 }));
  kit.footprint(false, l * 0.78, w * 0.78);
};

const folded: Shape = (kit, l, w, h) => {
  const [x, z] = [l / 2, w / 2];
  sides(kit, { x: x * 0.84, z: z * 0.84, y: 0 }, { x, z, y: h * 0.972 });
  kit.add(plate(x, z, h * 0.972), kit.printed("top"));
  // The two leaves of the lid, one tucked into the other.
  const leaf = kit.plain(({ base }) => base, 0.85, { side: DoubleSide });
  const flap = kit.add(sheetOf(20, 6, (u, v) => {
    const k = Math.cos((u - 0.5) * Math.PI) ** 0.55;
    return [(u - 0.5) * l * 0.99, h * (0.978 + 0.035 * Math.sin(v * Math.PI)), z - v * (z * 0.55 + z * 0.75 * k)];
  }), leaf);
  flap.position.y = 0.004;
  kit.add(new RoundedBoxGeometry(l * 0.3, 0.02, 0.035, 2, 0.008), kit.plain("#3a2c20", 0.9)).position.set(0, h * 0.99, -z * 0.26);
  kit.footprint(false, l * 0.86, w * 0.86);
};

const carrier: Shape = (kit, l, w, h) => {
  const pulp = kit.plain("#cdbfa8", 0.95, { bumpMap: kit.grain, bumpScale: 2 });
  const tray = kit.add(new RoundedBoxGeometry(l, h * 0.8, w, 5, Math.min(0.14, h * 0.3)), pulp);
  tray.position.y = h * 0.42;
  kit.add(new RoundedBoxGeometry(l + 0.1, 0.05, w + 0.1, 3, 0.025), pulp).position.y = h * 0.8;
  kit.add(sheetOf(1, 1, (u, v) => [(u - 0.5) * l * 0.8, h * (0.74 - v * 0.62), w / 2 + 0.006]), kit.printed("front"));
  const cup = kit.plain(({ base }) => base, 0.6);
  const lid = kit.plain(({ base }) => (luminance(base) > 0.35 ? "#26211f" : PAPER), 0.4);
  for (const s of [-1, 1]) {
    const body = kit.add(new CylinderGeometry(0.43, 0.33, 1.1, 48), cup);
    body.position.set(s * l * 0.245, h * 0.4 + 0.55, 0);
    const top = kit.add(new CylinderGeometry(0.39, 0.45, 0.16, 48), lid);
    top.position.set(s * l * 0.245, h * 0.4 + 1.15, 0);
  }
  kit.footprint(false, l, w);
};

/** A thin film bag, soft, with two loops. */
const film: Shape = (kit, l, w, h) => {
  const side = sheetOf(40, 40, (u, v) => {
    const across = Math.max(0, Math.sin(Math.PI * u)) ** 0.5;
    const full = 0.12 + 0.88 * ease(0, 0.6, v);
    const crease = 0.02 * across * (Math.sin(u * 23 + v * 9) + Math.sin(u * 11 - v * 17)) * (1.2 - v * 0.6);
    return [(u - 0.5) * l * (1 - 0.05 * Math.sin(v * Math.PI)), h * (1 - v), (w / 2) * full * across + crease + 0.004];
  });
  for (const [name, turn] of [["front", 0], ["back", Math.PI]] as const) {
    kit.add(side, kit.printed(name)).rotation.y = turn;
    kit.add(side, kit.plain(({ base }) => base, 0.4, { side: BackSide })).rotation.y = turn;
  }
  const loop = kit.plain(({ base }) => base, 0.35, { side: DoubleSide });
  for (const s of [1, -1]) {
    const line = new CatmullRomCurve3([[-l * 0.2, h - 0.22], [-l * 0.19, h + 0.2], [-l * 0.08, h + 0.52], [l * 0.08, h + 0.52], [l * 0.19, h + 0.2], [l * 0.2, h - 0.22]].map(([a = 0, b = 0]) => new Vector3(a, b, 0)));
    const shape = new TubeGeometry(line, 40, 0.1, 10);
    shape.scale(1, 1, 0.1);
    kit.add(shape, loop).position.z = s * 0.075;
  }
  kit.footprint(false, l * 0.95, w);
};

export const SHAPES: Partial<Record<PackCode, Shape>> = {
  ...GOODS,
  ...BAGS, ...PAPER_BAGS,
  ...SHELF,
  ...CANS,
  burger: clam(0.13, 0.52),
  sandwich_box: clam(0.12, 0.5),
  meal_box: fibre,
  fries,
  noodle,
  takeaway_box: folded,
  carrier,
  bag_film: film,
  cup_clear: (k, l, w, h) => { glass(taper(l / 2, w / 2), LATTE, "flat")(k, l, w, h); },
  cup_dome: (k, l, w, h) => { glass(taper(l / 2, w / 2), ORANGE, "dome")(k, l, w, h); },
  cup_u: (k, l, w, h) => { glass(rounded(l / 2, w / 2), MILK_TEA, "flat")(k, l, w, h); },
  cup_frost: (k, l, w, h) => { glass(rounded(l / 2, w / 2), MATCHA, "flat", "frost")(k, l, w, h); },
  cup_black: (k, l, w, h) => { glass(rounded(l / 2, w / 2), LATTE, "none", "black")(k, l, w, h); },
  cup_square: (k, l, w, h) => { glass(squared(taper(l / 2, w / 2)), BERRY, "none")(k, l, w, h); },
  cup_paw: (k, l, w, h) => { glass(paw(l / 2, w / 2), CREAM, "flat", "clear", 56)(k, l, w, h); },
  cup_torch: (k, l, w, h) => { glass((v) => l / 2 + (w / 2 - l / 2) * v ** 0.8, BERRY, "none")(k, l, w, h); },
  cup_cold: (k, l, w, h) => {
    const r = tub(k, l, w, h);
    k.add(lathe([[r(0) + 0.02, h - 0.05], [r(0) + 0.034, h + 0.02], [r(0) - 0.01, h + 0.05], [r(0) - 0.06, h + 0.03], [0.05, h + 0.03]]), k.plain(PAPER, 0.4, { side: DoubleSide }));
    straw(k, h + 0.3, 1.1);
  },
  cup_ripple: (k, l, w, h) => {
    const r = taper(l / 2, w / 2);
    const [from, to] = [0.05, 0.96];
    k.add(wall(h, (v, a) => r(v) + 0.026 + 0.009 * Math.cos(a * 64), 640, 2, from, to), k.printed("wrap"));
    k.add(wall(h, r, 72, 2), k.plain(PAPER, 0.6, { side: DoubleSide }));
    hotLid(k, l / 2, h);
    k.footprint(true, w * 1.05, w * 1.05);
  },
  cup_double: (k, l, w, h) => {
    const r = taper(l / 2, w / 2);
    k.add(wall(h, (v) => r(v) + 0.03 * ease(0, 0.03, v - 0.07) * (1 - ease(0.93, 0.95, v)), 72, 60), k.printed("wrap"));
    k.add(wall(h, r, 72, 2), k.plain(PAPER, 0.6, { side: BackSide }));
    rim(k, l / 2, h);
    const drink = k.add(new CircleGeometry(r(0.14), 48), k.plain("#b98552", 0.3));
    drink.rotation.x = -Math.PI / 2;
    drink.position.y = h * 0.86;
    k.footprint(true, w * 1.05, w * 1.05);
  },
  cup_sleeve: (k, l, w, h) => {
    // The size is the sleeve's own; the cup in it is plain.
    const up = 0.36;
    const r = (y: number) => w / 2 + ((l - w) / 2 / h) * (y - up);
    const cup = k.add(lathe([[r(0), 0], [r(1.12), 1.12]]), k.plain(PAPER, 0.6, { side: DoubleSide }));
    cup.position.y = 0;
    k.add(wall(h, (v) => r(up + h * (1 - v)) + 0.022, 72, 2), k.printed("wrap")).position.y = up;
    hotLid(k, r(1.12), 1.12);
    k.footprint(true, r(0) * 2.1, r(0) * 2.1);
  },
  ice_cream: (k, l, w, h) => {
    const r = tub(k, l, w, h);
    const ball = new SphereGeometry(r(0) * 0.56, 40, 28);
    const at = ball.getAttribute("position");
    const next = scatter(5);
    for (let i = 0; i < at.count; i++) {
      const q = 1 + (next() - 0.5) * 0.035;
      at.setXYZ(i, at.getX(i) * q, at.getY(i) * q, at.getZ(i) * q);
    }
    ball.computeVertexNormals();
    for (const [color, x, y, z] of [["#f3b7c1", -0.36, 0.2, 0.16], ["#f6e7c8", 0.37, 0.2, 0.14], ["#7a4a30", 0, 0.22, -0.32], ["#8a5638", 0.02, 0.72, 0.02]] as const)
      k.add(ball, k.plain(color, 0.7, { bumpMap: k.grain, bumpScale: 3 })).position.set(x * r(0), h + y * r(0), z * r(0));
  },
  dessert: (k, l, w, h) => {
    const r = tub(k, l, w, h);
    const top = r(0);
    const swirl = k.plain("#fbf3e6", 0.45);
    for (let i = 0; i < 4; i++) {
      const ring = k.add(new TorusGeometry(top * (0.62 - i * 0.16), top * 0.2, 16, 40), swirl);
      ring.rotation.set(Math.PI / 2 + 0.06, 0, 0);
      ring.position.y = h + 0.02 + i * top * 0.2;
    }
    const berry = k.plain("#b3202f", 0.3, { clearcoat: 0.5 });
    for (const [x, z] of [[0.3, 0.45], [-0.34, 0.42], [0.02, 0.62]] as const) k.add(new SphereGeometry(top * 0.13, 16, 12), berry).position.set(x * top, h + top * 0.26, z * top);
    over(k.add(lathe([[top + 0.02, h - 0.04], [top + 0.03, h + 0.03], ...Array.from({ length: 11 }, (_, i): [number, number] => { const a = (i / 10) * 1.5; return [top * Math.cos(a), h + 0.05 + top * 0.95 * Math.sin(a)]; })]), plastic(k, 0.2)), 4);
  },
  soup: (k, l, w, h) => {
    tub(k, l, w, h);
    paperLid(k, l / 2, h);
  },
  bowl: (k, l, w, h) => {
    const r = tub(k, l, w, h);
    salad(k, h * 0.86, r(0.1) - 0.03);
  },
  bowl_lid: (k, l, w, h) => {
    const r = tub(k, l, w, h);
    const top = r(0);
    salad(k, h * 0.84, top - 0.05);
    over(k.add(lathe([[top + 0.02, h - 0.05], [top + 0.035, h + 0.02], [top - 0.02, h + 0.05], [top - 0.09, h + 0.24], [top - 0.14, h + 0.27], [0.001, h + 0.27]]), plastic(k, 0.24)), 4);
  },
  bowl_square: (k, l, w, h) => {
    const [x, z] = [l / 2, w / 2];
    sides(k, { x: x * 0.76, z: z * 0.76, y: 0 }, { x, z, y: h }, 0, 1, undefined, true);
    salad(k, h * 0.84, x * 0.9, true);
    k.footprint(false, l * 0.8, w * 0.8);
  },
  deli: (k, l, w, h) => {
    const r = taper(l / 2, w / 2);
    k.add(wall(h, (v) => r(v) - 0.03, 72, 2, 0.2, 0.99), k.plain("#a9c26a", 0.7));
    salad(k, h * 0.76, l / 2 - 0.13);
    over(k.add(wall(h, r, 72, 2), plastic(k, 0.2)), 2);
    over(k.add(wall(h, (v) => r(v) + 0.004, 72, 2), k.printed("wrap")), 3);
    over(k.add(lathe([[l / 2 + 0.02, h - 0.06], [l / 2 + 0.035, h + 0.02], [l / 2 - 0.04, h + 0.05], [l / 2 - 0.06, h + 0.12], [0.001, h + 0.12]]), plastic(k, 0.3)), 4);
    k.footprint(true, w * 1.05, w * 1.05);
  },
};

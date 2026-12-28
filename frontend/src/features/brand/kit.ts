import {
  BackSide, BufferGeometry, DoubleSide, Float32BufferAttribute, LatheGeometry, Mesh, MeshPhysicalMaterial, TorusGeometry, Vector2,
} from "three";
import type { Material, Texture } from "three";
import type { Side } from "../designs/model";

/** What every shape of packaging is built from. One unit is ten centimetres. */
export type P3 = [number, number, number];
export interface Tones { base: string; ink: string }
export interface Kit {
  add: (shape: BufferGeometry, material: Material | Material[]) => Mesh;
  plain: (color: string | ((c: Tones) => string), roughness?: number, more?: ConstructorParameters<typeof MeshPhysicalMaterial>[0]) => MeshPhysicalMaterial;
  printed: (side: Side) => MeshPhysicalMaterial;
  footprint: (round: boolean, width?: number, depth?: number) => void;
  grain: Texture;
}
export type Shape = (kit: Kit, l: number, w: number, h: number) => void;

/** A sheet of paper bent by `at`: `u` runs right and `v` runs down, seen from its printed side. */
export function sheetOf(cols: number, rows: number, at: (u: number, v: number) => P3, map: (u: number, v: number) => [number, number] = (u, v) => [u, v]): BufferGeometry {
  const points: number[] = [];
  const uvs: number[] = [];
  const faces: number[] = [];
  for (let r = 0; r <= rows; r++)
    for (let c = 0; c <= cols; c++) {
      const [u, v] = [c / cols, r / rows];
      const [s, t] = map(u, v);
      points.push(...at(u, v));
      uvs.push(s, 1 - t);
      if (r < rows && c < cols) {
        const a = r * (cols + 1) + c;
        const b = a + cols + 1;
        faces.push(a, b, b + 1, a, b + 1, a + 1);
      }
    }
  const made = new BufferGeometry();
  made.setAttribute("position", new Float32BufferAttribute(points, 3));
  made.setAttribute("uv", new Float32BufferAttribute(uvs, 2));
  made.setIndex(faces);
  made.computeVertexNormals();
  return made;
}
export const ease = (from: number, to: number, x: number) => {
  const k = Math.min(1, Math.max(0, (x - from) / (to - from)));
  return k * k * (3 - 2 * k);
};
/** The same scatter every time: a picture does not change when it is drawn again. */
export function scatter(seed: number): () => number {
  let s = seed;
  return () => {
    s = (s * 16807) % 2147483647;
    return s / 2147483647;
  };
}
export const TURN = Math.PI * 2;
export const PAPER = "#f7f4ee";
export const lathe = (points: [number, number][], turns = 72) => new LatheGeometry(points.map(([x, y]) => new Vector2(Math.max(0.001, x), y)), turns);

/** A round wall whose radius is `r(v, angle)`; the print's middle faces forward. */
export const wall = (h: number, r: (v: number, a: number) => number, cols = 72, rows = 24, from = 0, to = 1) =>
  sheetOf(cols, rows, (u, v) => {
    const a = (u - 0.5) * TURN;
    const k = r(from + v * (to - from), a);
    return [k * Math.sin(a), h * (1 - from - v * (to - from)), k * Math.cos(a)];
  }, (u, v) => [u, from + v * (to - from)]);

export function plastic(kit: Kit, opacity = 0.2, roughness = 0.06) {
  return kit.plain("#ffffff", roughness, { transparent: true, opacity, depthWrite: false, side: DoubleSide, envMapIntensity: 2.2, specularIntensity: 1 });
}
export const over = (mesh: Mesh, order: number) => {
  mesh.renderOrder = order;
  mesh.castShadow = false;
  return mesh;
};

export const taper = (top: number, low: number) => (v: number) => top + (low - top) * v;
export function rim(kit: Kit, r: number, y: number, thick = 0.02): void {
  const ring = kit.add(new TorusGeometry(r, thick, 12, 72), kit.plain(PAPER, 0.5));
  ring.rotation.x = Math.PI / 2;
  ring.position.y = y;
}
/** A printed paper wall, white inside. */
export function tub(kit: Kit, l: number, w: number, h: number): (v: number) => number {
  const r = taper(l / 2, w / 2);
  kit.add(wall(h, r, 72, 2), kit.printed("wrap"));
  kit.add(wall(h, r, 72, 2), kit.plain(PAPER, 0.7, { side: BackSide }));
  rim(kit, l / 2, h);
  kit.footprint(true, w * 1.05, w * 1.05);
  return r;
}
export interface Ring { x: number; z: number; y: number }
/** Four sides between two rectangles, each wearing its own print between `v0` and `v1`. */
export function sides(kit: Kit, low: Ring, high: Ring, v0 = 0, v1 = 1, skins = (["front", "right", "back", "left"] as const).map((s) => kit.printed(s)), inside = false): MeshPhysicalMaterial[] {
  const back = inside ? kit.plain(PAPER, 0.85, { side: BackSide }) : null;
  skins.forEach((skin, i) => {
    const long = i % 2 === 0;
    const shape = sheetOf(1, 1, (u, v) => {
      const half = (r: Ring) => (long ? r.x : r.z);
      const out = (r: Ring) => (long ? r.z : r.x);
      return [(u - 0.5) * 2 * (half(high) + (half(low) - half(high)) * v), high.y + (low.y - high.y) * v, out(high) + (out(low) - out(high)) * v];
    }, (u, v) => [u, v0 + v * (v1 - v0)]);
    kit.add(shape, skin).rotation.y = (i * Math.PI) / 2;
    if (back) kit.add(shape, back).rotation.y = (i * Math.PI) / 2;
  });
  return skins;
}
export const plate = (x: number, z: number, y: number, up = true) => sheetOf(1, 1, (u, v) => [(u - 0.5) * 2 * x, y, (up ? v - 0.5 : 0.5 - v) * 2 * z]);


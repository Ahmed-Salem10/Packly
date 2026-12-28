import { AddEquation, BufferGeometry, CustomBlending, DataTexture, DataUtils, DirectionalLight, DoubleSide, EquirectangularReflectionMapping, Float32BufferAttribute, HalfFloatType, LinearFilter, Mesh, MeshBasicMaterial, OneFactor, OrthographicCamera, PMREMGenerator, PerspectiveCamera, PlaneGeometry, RGBAFormat, Scene, ShaderMaterial, ShadowMaterial, Texture, Vector2, Vector3, Vector4, WebGLRenderTarget } from "three";
import type { WebGLRenderer } from "three";
import { canvasOf } from "../designs/draw";
import type { Brand } from "./draft";
import type { PackCode } from "./packs";
import { PACKS } from "./packs";
import type { Body, Model } from "./render";
import { modelOf, open } from "./render";
import type { Look } from "./starter";
import { packaging } from "./starter";
import { scatter } from "./kit";
import { mix } from "./world";

/**
 * Packaging photographed in a place. The place is a picture with an empty
 * table; the packaging is modelled, and lit by that same picture: its window
 * gives the light and the shadows, and the whole of it is what shines back from
 * film and foil. Many exposures, each with the light and the lens moved a
 * little, are laid over each other, which is what makes shadows and edges soft.
 */
export type PlaceCode = Exclude<Brand["scene"], null | "wall">;

/** Of every picture, in its pixels. */
const [WIDE, HIGH] = [1536, 1024];
/** A lens of about 50 mm, and the height its horizon is at. */
const [LENS, HORIZON] = [2100, 466];
/** In the studio the camera looks a little further down, into the open bags. */
const HIGHER = 290;

interface Table {
  /** The far and the near edge of the table, at the left and at the right of the picture. */
  far: [number, number];
  near: [number, number];
  /** Where something already stands on it, up to here. */
  from: number;
  /** How much it mirrors. */
  gloss: number;
}
const TABLES: Record<PlaceCode, Table> = {
  // No picture: a paper sweep in the brand's own colour.
  studio: { far: [560, 560], near: [1010, 1010], from: 0, gloss: 0 },
  cafe: { far: [652, 735], near: [858, 1108], from: 150, gloss: 0.34 },
  diner: { far: [618, 618], near: [907, 938], from: 0, gloss: 0.5 },
  bar: { far: [618, 667], near: [844, 994], from: 320, gloss: 0.42 },
  kitchen: { far: [642, 672], near: [906, 946], from: 170, gloss: 0.34 },
  bakery: { far: [636, 708], near: [896, 972], from: 0, gloss: 0.26 },
  souk: { far: [630, 716], near: [848, 1042], from: 0, gloss: 0.34 },
  shop: { far: [628, 710], near: [860, 1040], from: 0, gloss: 0.34 },
  shoes: { far: [637, 696], near: [875, 1010], from: 0, gloss: 0.42 },
  jewel: { far: [646, 702], near: [860, 1005], from: 0, gloss: 0.55 },
  vanity: { far: [638, 735], near: [866, 1010], from: 330, gloss: 0.5 },
  home: { far: [712, 743], near: [918, 998], from: 0, gloss: 0.34 },
  flowers: { far: [722, 775], near: [916, 1024], from: 440, gloss: 0.3 },
  kids: { far: [690, 764], near: [918, 1030], from: 440, gloss: 0.26 },
  desk: { far: [662, 716], near: [926, 1012], from: 500, gloss: 0.3 },
  stock: { far: [637, 696], near: [875, 1010], from: 0, gloss: 0.36 },
};
const at = ([left, right]: [number, number], x: number) => left + ((right - left) * x) / WIDE;

// ───────────── the picture of the place ─────────────

const pictures = new Map<string, Promise<HTMLImageElement>>();
function pictureOf(code: PlaceCode, small: boolean): Promise<HTMLImageElement> {
  const src = `/images/places/${code}${small ? "-small" : ""}.webp`;
  const known = pictures.get(src);
  if (known) return known;
  const image = new Image();
  image.src = src;
  const loaded = image.decode().then(() => image);
  pictures.set(src, loaded);
  // Asked for again the next time.
  loaded.catch(() => pictures.delete(src));
  return loaded;
}

/** A photographer's sweep: one sheet of coloured paper from the wall to the table, lit from the left. */
function sweep(color: string): HTMLCanvasElement {
  const [canvas, ctx] = canvasOf(WIDE, HIGH);
  if (!ctx) return canvas;
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, WIDE, HIGH);
  const wash = (made: CanvasGradient, stops: [number, string][]) => {
    for (const [at, tone] of stops) made.addColorStop(at, tone);
    ctx.fillStyle = made;
    ctx.fillRect(0, 0, WIDE, HIGH);
  };
  // The wall falls away from the light, and the table faces it.
  wash(ctx.createLinearGradient(0, 0, 0, HIGH), [[0, "rgba(20,12,6,.13)"], [0.42, "rgba(20,12,6,.05)"], [0.56, "rgba(20,12,6,.09)"], [0.68, "rgba(255,250,240,.03)"], [1, "rgba(255,250,240,.12)"]]);
  wash(ctx.createRadialGradient(WIDE * 0.3, HIGH * 0.4, 0, WIDE * 0.3, HIGH * 0.4, WIDE * 0.8), [[0, "rgba(255,250,240,.2)"], [0.45, "rgba(255,250,240,.05)"], [0.7, "rgba(20,12,6,.02)"], [1, "rgba(20,12,6,.17)"]]);
  return canvas;
}

const lights = new Map<string, Texture>();
/** Kept: its programs take a slow device a second to prepare. */
let maker: PMREMGenerator | undefined;
/** What stands around the packaging, told from the picture: the place ahead, and again behind the camera. */
function surroundings(gl: WebGLRenderer, code: string, image: HTMLImageElement | HTMLCanvasElement): Texture | null {
  const known = lights.get(code);
  if (known) return known;
  const [w, h] = [256, 128];
  const [, ctx] = canvasOf(w, h);
  if (!ctx) return null;
  const plain = image instanceof HTMLCanvasElement;
  const [iw, ih] = plain ? [image.width, image.height] : [image.naturalWidth, image.naturalHeight];
  const [wall, top] = [ih * 0.62, ih * 0.7];
  for (const behind of [false, true]) {
    ctx.save();
    ctx.translate(behind ? w : 0, 0);
    ctx.scale(behind ? -1 : 1, 1);
    ctx.drawImage(image, 0, 0, iw, ih * 0.03, 0, 0, w / 2, 20);
    ctx.drawImage(image, 0, 0, iw, wall, 0, 18, w / 2, h / 2 - 14);
    ctx.drawImage(image, 0, top, iw, ih * 0.12, 0, h / 2, w / 2, h / 2);
    ctx.restore();
  }
  const seen = ctx.getImageData(0, 0, w, h).data;
  const light = new Uint16Array(w * h * 4);
  /** A soft window on the camera's side, so film and lacquer have something to shine with. */
  const lamp = (x: number, y: number, cx: number, cy: number, rw: number, rh: number) => Math.max(0, Math.min(1, (1 - Math.max(Math.abs(x - cx) / rw, Math.abs(y - cy) / rh)) * 5));
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const [from, to] = [(y * w + x) * 4, ((h - 1 - y) * w + x) * 4];
      const rgb = [0, 1, 2].map((k) => (seen[from + k] ?? 0) / 255);
      const bright = ((rgb[0] ?? 0) + (rgb[1] ?? 0) + (rgb[2] ?? 0)) / 3;
      // A window is far brighter than a picture can say.
      const burn = y < h / 2 && !plain ? 1 + 25 * Math.max(0, bright - 0.72) : 1;
      const [left, right] = [lamp(x, y, w * 0.6, h * 0.33, 13, 22), lamp(x, y, w * 0.93, h * 0.36, 8, 16)];
      rgb.forEach((v, k) => {
        let value = v ** 2.2 * burn;
        value += (([7, 6.5, 5.9][k] ?? 0) - value) * left;
        value += (([2.2, 1.9, 1.5][k] ?? 0) - value) * right;
        light[to + k] = DataUtils.toHalfFloat(value);
      });
      light[to + 3] = DataUtils.toHalfFloat(1);
    }
  const map = new DataTexture(light, w, h, RGBAFormat, HalfFloatType);
  map.mapping = EquirectangularReflectionMapping;
  map.magFilter = map.minFilter = LinearFilter;
  map.needsUpdate = true;
  maker ??= new PMREMGenerator(gl);
  const made = maker.fromEquirectangular(map).texture;
  map.dispose();
  if (plain) {
    // One for every colour tried would fill a phone's memory.
    const old = [...lights.keys()].filter((k) => k.startsWith("#"));
    for (const k of old.slice(0, Math.max(0, old.length - 3))) {
      lights.get(k)?.dispose();
      lights.delete(k);
    }
  }
  lights.set(code, made);
  return made;
}

// ───────────── who stands where ─────────────

export interface Spot { code: PackCode; x: number; z: number; yaw: number }
/** Tall ones behind, low ones in front, close enough to hide a little of each other. */
export function arrange(sizes: { code: PackCode; w: number; d: number; h: number }[], gap = 0.16): Spot[] {
  const tall = [...sizes].sort((a, b) => b.h - a.h);
  const behind = tall.slice(0, Math.ceil(tall.length / 2));
  const ahead = tall.slice(behind.length);
  const row = (items: typeof tall, z: number, lean: number, shift: number): Spot[] => {
    // The tallest goes in the middle of its row.
    const order = items.length > 2 ? [items[1], items[0], items[2]].filter((i) => i !== undefined) : items;
    const all = order.reduce((n, i) => n + i.w, 0) + gap * (order.length - 1);
    let x = -all / 2 + shift;
    return order.map(({ code, w }, i) => {
      const spot = { code, x: x + w / 2, z: z + (order.length > 2 && i !== 1 ? 0.35 : 0), yaw: order.length === 1 ? lean : lean * (1 - (2 * i) / (order.length - 1)) };
      x += w + gap;
      return spot;
    });
  };
  if (tall.length === 1) return row(tall, 0, -0.42, 0);
  const deep = Math.max(...behind.map((i) => i.d)) / 2 + Math.max(0, ...ahead.map((i) => i.d)) / 2;
  const back = row(behind, 0, 0.3, 0.1);
  const fore = row(ahead, deep + 0.05, 0.42, -0.15);
  const [one, two] = fore;
  const [a, b] = ahead;
  if (one && two && a && b && fore.length === 2 && back.length === 3) {
    // Two in front stand before the gaps, so the three names behind them are read.
    // Each a little to the side of its wider neighbour, which has more to spare.
    const before = (n: number, own: number) => {
      const [i, k] = [back[n], back[n + 1]].map((spot) => ({ x: spot?.x ?? 0, w: behind.find((q) => q.code === spot?.code)?.w ?? 0 })) as [{ x: number; w: number }, { x: number; w: number }];
      return (i.x + i.w / 2 + k.x - k.w / 2) / 2 + Math.sign(k.w - i.w) * own * 0.13;
    };
    const [from, to] = [before(0, a.w), before(1, b.w)];
    const short = Math.max(0, (a.w + b.w) / 2 + gap - (to - from)) / 2;
    one.x = from - short;
    two.x = to + short;
  }
  return [...back, ...fore];
}

interface Standing { model: Model; code: PackCode; x: number; z: number; yaw: number; lean: number; scale: number }
interface Shot {
  cast: Standing[];
  /** The part of the picture that is shown: left, top, width and height. */
  crop: [number, number, number, number];
  /** How high the camera is over the table, and how far away the front of the group. */
  up: number;
  far: number;
  middle: Vector3;
  span: number;
}
const FLAT = new Set<PackCode>(["wrap"]);
function compose(models: [PackCode, Model][], table: Table, aspect: number, room: boolean): Shot | null {
  const horizon = room ? HIGHER : HORIZON;
  const bodies = models.flatMap(([code, model]) => { const body = model.stand(); return body ? [{ code, model, body }] : []; });
  if (!bodies.length) return null;
  // Small things a little larger and big ones a little smaller than life, so a serum shows beside a bag.
  const near = (size: number) => Math.min(1.5, Math.max(0.72, (2 / size) ** 0.4));
  const sized = bodies.map(({ code, body }) => {
    const k = near(Math.max(body.height, body.reach * 1.15));
    return { code, k, w: body.reach * (FLAT.has(code) ? 1.6 : 1.5) * k, d: body.depth * k, h: body.height * k };
  });
  const spots = arrange(sized, (room ? 0.34 : 0.16) + 0.3 * Math.max(0, Math.min(1, aspect - 1)));
  const [one, two] = spots;
  if (room && one && two && spots.length === 2) {
    // Two bags stand beside each other, the smaller one half a step ahead.
    const [a, b] = [one, two].map((p) => sized.find((i) => i.code === p.code)?.w ?? 1) as [number, number];
    two.x = one.x - (a + b) * 0.48;
    two.z = one.z + 0.55;
    two.yaw = one.yaw;
  }
  if (room && spots.length === 3) {
    // The small one stands before the gap, so that all three names are read.
    const [a, b, c] = spots as [Spot, Spot, Spot];
    const wide = (p: Spot) => sized.find((i) => i.code === p.code)?.w ?? 1;
    const part = Math.max(0, wide(c) * 0.62 - (Math.abs(b.x - a.x) - (wide(a) + wide(b)) / 2));
    const way = Math.sign(b.x - a.x);
    a.x -= (way * part) / 2;
    b.x += (way * part) / 2;
    c.x = (a.x + (way * wide(a)) / 2 + b.x - (way * wide(b)) / 2) / 2;
  }
  const sizeOf = (code: PackCode) => sized.find((i) => i.code === code) ?? { k: 1, w: 1, d: 1, h: 1 };
  const left = Math.min(...spots.map((p) => p.x - sizeOf(p.code).w / 2));
  const right = Math.max(...spots.map((p) => p.x + sizeOf(p.code).w / 2));
  const front = Math.max(...spots.map((p) => p.z + sizeOf(p.code).d / 2));
  const tall = Math.max(...sized.map((i) => i.h));

  const cw = Math.min(WIDE, HIGH * aspect);
  const ch = cw / aspect;
  // What already stands on the table stays out of a narrow picture, and beside the group in a wide one.
  const x0 = Math.max(0, Math.min(WIDE - cw, (table.from + WIDE) / 2 - cw / 2));
  const start = Math.max(x0, Math.min(table.from, x0 + cw * 0.3));
  const cx = (start + x0 + cw) / 2;
  const foot = at(table.far, cx) + (at(table.near, cx) - at(table.far, cx)) * 0.8;
  const y0 = Math.max(0, Math.min(HIGH - ch, at(table.near, cx) + 45 - ch));

  // Pixels of the picture for ten centimetres: as large as the picture lets it be.
  let scale = Math.min(spots.length > 1 ? 225 : 290, ((x0 + cw - start) * 0.86) / (right - left));
  const topOf = () => Math.min(...spots.map((p) => {
    const away = LENS / scale + front - p.z;
    return horizon + ((foot - horizon) * LENS) / scale / away - (sizeOf(p.code).h * LENS) / away;
  }));
  while (scale > 40 && topOf() < y0 + ch * 0.08) scale *= 0.96;
  const far = LENS / scale;
  const up = ((foot - horizon) / LENS) * far;
  // The table runs away a little; the group stands along it.
  const turn = Math.min(0.26, ((table.near[1] - table.near[0]) / WIDE) * 2.2);
  const across = ((cx - WIDE / 2) / LENS) * far;
  const cast = spots.flatMap((p) => {
    const model = bodies.find((b) => b.code === p.code)?.model;
    const [x, z] = [p.x - (left + right) / 2, p.z - front];
    return model ? [{ model, code: p.code, x: across + x * Math.cos(turn) - z * Math.sin(turn), z: -far + z * Math.cos(turn) + x * Math.sin(turn), yaw: 0, lean: p.yaw - turn * 0.5 + across / far, scale: sizeOf(p.code).k }] : [];
  });
  // A cup is read from the front only: it faces the camera. A box shows two of its sides.
  for (const c of cast) c.yaw = PACKS[c.code].angle[0] === 0 ? Math.atan2(-c.x, -c.z) + c.lean * 0.25 : c.lean;
  return { cast, crop: [x0, y0, cw, ch], up, far, middle: new Vector3(across, tall * 0.35, -far - front * 0.4), span: Math.max(right - left, tall) * 0.85 + 0.4 };
}

/** The floor of the studio, and behind it the same paper bending up into a wall: shadows run along both. */
function paperSweep(back: number): BufferGeometry {
  const line: [y: number, z: number][] = [[0, 12], [0, back + 1.6]];
  for (let i = 1; i <= 12; i++) { const a = (i / 12) * (Math.PI / 2); line.push([1.6 * (1 - Math.cos(a)), back + 1.6 * (1 - Math.sin(a))]); }
  line.push([16, back]);
  const made = new BufferGeometry();
  made.setAttribute("position", new Float32BufferAttribute(line.flatMap(([y, z]) => [-24, y, z, 24, y, z]), 3));
  made.setIndex(line.slice(1).flatMap((_, i) => [2 * i, 2 * i + 1, 2 * i + 2, 2 * i + 1, 2 * i + 3, 2 * i + 2]));
  made.computeVertexNormals();
  return made;
}
/** Branches outside the window. They are never seen, only their shadow: at the edges, never over a name. */
function branches(): BufferGeometry {
  const at: number[] = [];
  const next = scatter(29);
  const leaf = (x: number, y: number, long: number, turn: number, fat: number) => {
    const [c, n] = [Math.cos(turn), Math.sin(turn)];
    const to = (a: number, b: number) => [x + a * c - b * n, y + a * n + b * c, 0];
    const rim = [[0.3, fat], [0.65, fat * 0.85]] as const;
    const edge = [to(0, 0), ...rim.map(([a, b]) => to(a * long, b * long)), to(long, 0), ...[...rim].reverse().map(([a, b]) => to(a * long, -b * long))];
    for (let i = 1; i + 1 < edge.length; i++) at.push(...(edge[0] ?? []), ...(edge[i] ?? []), ...(edge[i + 1] ?? []));
  };
  // Measured in the size of the group, as the sun sees it.
  for (const [x, y, long, turn, bend] of [[-1.55, 1.35, 1.5, -0.5, 0.5], [-1.6, 0.75, 1, -0.3, -0.4], [0.35, 1.62, 1.3, -0.75, 0.5], [1.5, 1.45, 1.1, -2.2, 0.4]] as const) {
    let [a, b] = [x, y];
    for (let i = 0; i < 11; i++) {
      const on = turn + (bend * i) / 11;
      leaf(a, b, long / 9, on, 0.07);
      if (i > 1) leaf(a, b, 0.24 + next() * 0.12, on + (i % 2 ? 1 : -1) * (0.75 + next() * 0.4), 0.17);
      a += (Math.cos(on) * long) / 11;
      b += (Math.sin(on) * long) / 11;
    }
  }
  const made = new BufferGeometry();
  made.setAttribute("position", new Float32BufferAttribute(at, 3));
  return made;
}

// ───────────── the exposures ─────────────

/** Numbers that fill a range evenly, however many are taken. */
function even(i: number, base: number): number {
  let [f, r, n] = [1 / base, 0, i];
  while (n > 0) {
    r += f * (n % base);
    n = Math.floor(n / base);
    f /= base;
  }
  return r;
}
const VERTEX = "varying vec2 v;void main(){v=uv;gl_Position=vec4(position.xy,0.,1.);}";
const FRAGMENT = `
uniform sampler2D packs, mirror, photo;
uniform vec4 crop;
uniform vec2 near, dither;
uniform float n, m, gloss, camera, depth;
varying vec2 v;
vec3 lin(vec3 c) { return pow(c, vec3(2.2)); }
// Highlights roll off as they do on film, and colours stay the brand's own.
vec3 tone(vec3 c) {
  float x = max(c.r, max(c.g, c.b));
  if (x < .76) return c;
  float d = .24, p = 1. - d * d / (x + d - .76);
  return mix(c * p / x, vec3(p), 1. - 1. / (.15 * (x - p) + 1.));
}
void main() {
  vec2 at = crop.xy + vec2(v.x, 1. - v.y) * crop.zw;
  vec3 back = lin(texture2D(photo, vec2(at.x / ${WIDE}., 1. - at.y / ${HIGH}.)).rgb);
  // Nothing falls on the front of the table.
  float edge = smoothstep(3., -3., at.y - mix(near.x, near.y, at.x / ${WIDE}.));
  vec4 r = vec4(0.);
  float w = 0.;
  for (int i = -6; i <= 6; i++) for (int j = -2; j <= 2; j++) {
    float k = exp(-float(i * i) / 14. - float(j * j) / 3.);
    r += k * texture2D(mirror, v + vec2(float(j) * 2.4, float(i) * 4.3) / crop.zw);
    w += k;
  }
  r /= w * m;
  back = back * (1. - r.a * gloss * edge) + tone(r.rgb) * gloss * edge;
  vec4 c = texture2D(packs, v) / n;
  // A table in a dim room keeps less light under a thing than paper in the sun does.
  float shadow = max(c.r, max(c.g, c.b)) < .004 ? (1. - pow(1. - min(c.a, 1.), depth)) * edge : c.a;
  vec3 o = pow(clamp(back * (1. - shadow) + tone(c.rgb), 0., 1.), vec3(1. / 2.2));
  // What a camera adds: a little more depth in the darks, corners that fall off, and grain where it is dim.
  o = mix(o, o * o * (3. - 2. * o), camera * .32);
  vec2 off = (v - .5) * vec2(1.05, 1.);
  o *= 1. - camera * .17 * smoothstep(.26, .78, length(off));
  float light = dot(o, vec3(.3, .59, .11));
  o += (fract(sin(dot(gl_FragCoord.xy + dither, vec2(12.99, 78.23))) * 43758.5) - .5) * mix(.012, .042 - .022 * light, camera);
  gl_FragColor = vec4(o, 1.);
}`;
/** More than this many pixels show nothing the place's picture has. */
const ENOUGH = 2.2e6;
/** Pictures under this size are the little ones to choose from. */
const SMALL = 420;
const pause = () => new Promise((done) => setTimeout(done, 12));

export interface Exposure {
  /** Of the print on the packaging. */
  px?: number;
  /** How many exposures; the first few are shown at once. */
  count?: number;
  /** Called as soon as there is something to see. */
  onFirst?: () => void;
  signal?: AbortSignal;
}
/** One picture at a time: several at once make a slow device answer nobody. */
let turn: Promise<unknown> = Promise.resolve();
/** Draws the packs in a place; false where the device cannot, and the caller draws its own ground. */
export async function photograph(...job: Parameters<typeof take>): Promise<boolean> {
  const [, w, h, , , code] = job;
  // Nobody waits in line for another picture's download.
  if (code !== "studio") await Promise.allSettled([pictureOf(code, Math.max(w, h) < SMALL), pictureOf(code, true)]);
  const made = turn.then(() => take(...job));
  turn = made.catch(() => undefined);
  return made;
}
async function take(ctx: CanvasRenderingContext2D, w: number, h: number, look: Look, packs: PackCode[], code: PlaceCode, { px = 1000, count = 96, onFirst, signal }: Exposure = {}): Promise<boolean> {
  if (signal?.aborted) return true;
  const s = open();
  if (!s || w < 2 || h < 2) return false;
  const small = Math.max(w, h) < SMALL;
  const room = code === "studio";
  let photo: HTMLImageElement | HTMLCanvasElement;
  let around: Texture | null;
  try {
    const [large, little] = room ? [sweep(look.stage), null] : await Promise.all([pictureOf(code, small), pictureOf(code, true)]);
    photo = large;
    around = surroundings(s.gl, little ? code : look.stage, little ?? large);
  } catch {
    return false;
  }
  if (signal?.aborted) return true;
  const { gl, scene, key } = s;
  const models = packs.map((p): [PackCode, Model] => [p, modelOf(packaging(look, p), p, px)]);
  const table = TABLES[code];
  const shot = compose(models, table, w / h, room);
  const less = Math.min(1, Math.sqrt(ENOUGH / (w * h)));
  const [vw, vh] = [Math.round(w * less), Math.round(h * less)];

  const kind = { type: HalfFloatType, format: RGBAFormat, minFilter: LinearFilter, magFilter: LinearFilter };
  const one = new WebGLRenderTarget(vw, vh, kind);
  const straight = new WebGLRenderTarget(vw, vh, { ...kind, depthBuffer: false });
  const mirror = new WebGLRenderTarget(vw, vh, { ...kind, depthBuffer: false });
  const place = new Texture(photo);
  place.needsUpdate = true;
  const floor = new Mesh(room ? paperSweep(shot ? shot.middle.z - shot.span * 0.5 - 3 : -20) : new PlaneGeometry(80, 80).rotateX(-Math.PI / 2), new ShadowMaterial({ color: room ? mix(look.stage, "#140a04", 0.64) : "#0b0602", side: DoubleSide }));
  floor.receiveShadow = true;
  const outside = room ? new Mesh(branches(), new MeshBasicMaterial({ colorWrite: false, depthWrite: false, side: DoubleSide })) : null;
  if (outside && shot) {
    outside.castShadow = true;
    outside.frustumCulled = false;
    outside.position.copy(shot.middle).addScaledVector(new Vector3(Math.sin(-0.98) * Math.cos(0.56), Math.sin(0.56), Math.cos(-0.98) * Math.cos(0.56)), shot.span * 1.4);
    outside.lookAt(shot.middle);
    outside.scale.set(-shot.span, shot.span, 1);
  }
  const add = new ShaderMaterial({
    uniforms: { t: { value: one.texture } }, vertexShader: VERTEX, fragmentShader: "uniform sampler2D t;varying vec2 v;void main(){gl_FragColor=texture2D(t,v);}",
    blending: CustomBlending, blendEquation: AddEquation, blendSrc: OneFactor, blendDst: OneFactor, blendSrcAlpha: OneFactor, blendDstAlpha: OneFactor, depthTest: false, depthWrite: false, transparent: true,
  });
  const develop = new ShaderMaterial({
    uniforms: {
      packs: { value: straight.texture }, mirror: { value: mirror.texture }, photo: { value: place }, crop: { value: new Vector4(...(shot?.crop ?? [0, 0, 1, 1])) },
      near: { value: room ? new Vector2(9e3, 9e3) : new Vector2(...table.near) }, dither: { value: new Vector2() }, n: { value: 1 }, m: { value: 1 }, gloss: { value: table.gloss }, camera: { value: room ? 1 : 0.55 }, depth: { value: room ? 1 : 1.8 },
    },
    vertexShader: VERTEX, fragmentShader: FRAGMENT, depthTest: false, depthWrite: false,
  });
  const quad = new Mesh(new PlaneGeometry(2, 2), add);
  quad.frustumCulled = false;
  const flat = new Scene();
  flat.add(quad);
  const plain = new OrthographicCamera(-1, 1, 1, -1, 0, 1);
  const camera = new PerspectiveCamera((2 * Math.atan(HIGH / 2 / LENS) * 180) / Math.PI, WIDE / HIGH, 0.5, 90);
  const tilt = Math.atan((HIGH / 2 - (room ? HIGHER : HORIZON)) / LENS);
  const finish = () => {
    for (const it of [one, straight, mirror, place, floor.geometry, floor.material, ...(outside ? [outside.geometry, outside.material] : []), add, develop, quad.geometry]) it.dispose();
    for (const [, model] of models) model.dispose();
  };
  if (!shot) {
    finish();
    return false;
  }

  const { cast, crop, up, far, middle, span } = shot;
  const others = scene.children.filter((o) => o instanceof DirectionalLight && o !== key);
  const beam = new Vector3();
  const expose = (i: number, sum: WebGLRenderTarget, mirrored: boolean, bodies: Body[]) => {
    const [a, b, c, d] = [even(i, 2), even(i, 3), even(i, 5), even(i, 7)];
    const sun = i % 8 < (room ? 5 : 6);
    // The window is high on the left, so shadows lie along the table; the rest comes from the whole room.
    const [round, high] = sun && room ? [-0.98 + (a - 0.5) * 0.1, 0.56 + (b - 0.5) * 0.07] : sun ? [-1.24 + (a - 0.5) * 0.34, 0.68 + (b - 0.5) * 0.24] : [a * Math.PI * 2, Math.asin(Math.sqrt(0.04 + 0.96 * b))];
    key.color.set(sun ? (room ? "#fff6ea" : "#fff0dc") : room ? "#fff4e8" : "#ffe6cc");
    key.intensity = sun ? (room ? 6.9 : 6.6) : room ? 1.9 : 2;
    beam.set(Math.sin(round) * Math.cos(high), Math.sin(high) * (mirrored ? -1 : 1), Math.cos(round) * Math.cos(high));
    key.position.copy(middle).addScaledVector(beam, span * 3);
    // The opening of the lens, sharp at the front of the group, and another spot inside every pixel.
    const [wide, way] = [(room ? 0.0075 : 0.0055) * far * Math.sqrt(c), d * Math.PI * 2];
    const [dx, dy] = [wide * Math.cos(way), wide * Math.sin(way)];
    camera.position.set(dx, up + dy, 0);
    camera.rotation.set(-tilt, 0, 0);
    const dot = crop[2] / vw;
    camera.setViewOffset(WIDE, HIGH, crop[0] - (dx * LENS) / far + (even(i, 11) - 0.5) * 1.3 * dot, crop[1] + (dy * LENS) / far + (even(i, 13) - 0.5) * 1.3 * dot, crop[2], crop[3]);
    floor.visible = !mirrored;
    if (outside) outside.visible = sun;
    bodies.forEach((body, n) => { body.group.scale.setScalar(cast[n]?.scale ?? 1); if (mirrored) body.group.scale.y *= -1; });
    gl.setRenderTarget(one);
    gl.clear();
    gl.render(scene, camera);
    quad.material = add;
    gl.setRenderTarget(sum);
    gl.render(flat, plain);
  };
  /** The studio is lent for a few exposures at a time: the page keeps drawing in between. */
  const session = (from: number, to: number) => {
    const bodies = cast.flatMap(({ model, x, z, yaw }) => {
      const body = model.stand();
      if (!body) return [];
      body.group.position.set(x, 0, z);
      body.group.rotation.y = yaw;
      return [body];
    });
    for (const { group } of bodies) group.visible = true;
    const before = { environment: scene.environment, intensity: scene.environmentIntensity, color: key.color.clone(), power: key.intensity, bias: key.shadow.bias, normal: key.shadow.normalBias, radius: key.shadow.radius };
    scene.environment = around;
    scene.environmentIntensity = room ? 0.36 : 0.4;
    for (const o of others) o.visible = false;
    s.floor.visible = false;
    scene.add(floor);
    if (outside) scene.add(outside);
    const seen = span * (room ? 1.8 : 1);
    key.target.position.copy(middle);
    Object.assign(key.shadow, { bias: -0.0004, normalBias: 0.004, radius: 1 });
    Object.assign(key.shadow.camera, { left: -seen, right: seen, top: seen, bottom: -seen, near: span, far: span * (room ? 7 : 5) });
    key.shadow.camera.updateProjectionMatrix();
    gl.setScissorTest(false);
    gl.autoClear = false;
    if (from === 0) for (const target of [straight, mirror]) { gl.setRenderTarget(target); gl.clear(); }
    for (let i = from + 1; i <= to; i++) {
      expose(i, straight, false, bodies);
      if (i <= 8) expose(i, mirror, true, bodies);
    }
    gl.setRenderTarget(null);
    gl.autoClear = true;
    scene.remove(floor);
    if (outside) scene.remove(outside);
    s.floor.visible = true;
    for (const o of others) o.visible = true;
    scene.environment = before.environment;
    scene.environmentIntensity = before.intensity;
    key.color.copy(before.color);
    key.intensity = before.power;
    Object.assign(key.shadow, { bias: before.bias, normalBias: before.normal, radius: before.radius });
    for (const { group } of bodies) {
      group.position.set(0, 0, 0);
      group.scale.setScalar(1);
      group.visible = false;
    }
  };
  /** Developed on the page's own canvas, then copied. */
  const print = (n: number) => {
    const canvas = gl.domElement;
    gl.setScissorTest(false);
    gl.setRenderTarget(null);
    if (canvas.width < vw || canvas.height < vh) gl.setSize(Math.max(canvas.width, vw), Math.max(canvas.height, vh), false);
    gl.setViewport(0, 0, vw, vh);
    quad.material = develop;
    Object.assign(develop.uniforms, { n: { value: n }, m: { value: Math.min(8, n) } });
    gl.render(flat, plain);
    ctx.drawImage(canvas, 0, canvas.height - vh, vw, vh, 0, 0, w, h);
  };
  // A slow device takes a few exposures at a time, so the page still answers, and stops when it is good enough.
  const [least, patience] = small ? [8, 1200] : [12, 4000];
  const began = performance.now();
  let [step, shown, cost] = [2, 0, 0];
  for (let done = 0; done < count && !signal?.aborted;) {
    const from = performance.now();
    const to = Math.min(count, done + step);
    session(done, to);
    gl.getContext().finish();
    const now = performance.now();
    step = Math.max(1, Math.min(done ? 6 : 10, Math.floor((120 * (to - done)) / Math.max(1, now - from))));
    done = to;
    const last = done === count || (done >= least && now - began > patience);
    if (last || (shown ? now - shown > 4 * cost : done >= 12 || (done >= 4 && now - began > 1500))) {
      print(done);
      if (!shown) onFirst?.();
      shown = performance.now();
      cost = shown - now;
    }
    if (last) break;
    await pause();
  }
  finish();
  return true;
}

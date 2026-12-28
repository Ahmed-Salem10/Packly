import {
  BackSide, Box3, CanvasTexture, CapsuleGeometry, CatmullRomCurve3, CircleGeometry, Color, DirectionalLight, DoubleSide, Group, LatheGeometry, Mesh,
  MeshBasicMaterial, MeshPhysicalMaterial, NeutralToneMapping, PMREMGenerator, PerspectiveCamera, PlaneGeometry, RepeatWrapping, SRGBColorSpace, Scene, ShadowMaterial, SphereGeometry, TorusGeometry, TubeGeometry, Vector2,
  Vector3, WebGLRenderer,
} from "three";
import type { BufferGeometry, Material, Texture } from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { Images } from "../designs/draw";
import { canvasOf, drawFinish, drawLayer, drawModel, renderFaces } from "../designs/draw";
import type { Doc, Side } from "../designs/model";
import { artOf, luminance, sideSize, sidesOf } from "../designs/model";
import type { PackCode } from "./packs";
import { PACKS } from "./packs";
import type { Tones } from "./kit";
import { ease, scatter, sheetOf } from "./kit";
import { SHAPES } from "./shapes";
import { isRaw } from "./world";

/**
 * The packaging as a photographed product: real shapes, paper that takes light,
 * foil that reflects, and a shadow under it. One renderer draws for every canvas
 * on the page. A device without WebGL gets the flat drawing Studio uses.
 */
export interface Model {
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number, yaw: number, pitch: number) => void;
  dispose: () => void;
  /** Dressed in its print and standing in the studio, for a picture of several; `null` without WebGL. */
  stand: () => Body | null;
}

const NO_IMAGES: Images = new Map();
const GOLD = "#f0cd88";
/** One unit is ten centimetres. */
const MM = 0.01;
const WHITE = "#f7f4ee";

// ───────────── shapes ─────────────

/** A pack's shape: `skins` take the design, `tints` take a colour from it. */
export interface Body {
  group: Group;
  skins: [Side, MeshPhysicalMaterial][];
  tints: [MeshPhysicalMaterial, (colors: Tones) => string][];
  /** Half its widest turn, and its height. */
  reach: number;
  height: number;
  depth: number;
}

let grain: Texture | undefined;
/** The tooth of uncoated paper. */
function paperGrain(): Texture {
  if (grain) return grain;
  const [canvas, ctx] = canvasOf(256, 256);
  if (ctx) {
    const data = ctx.createImageData(256, 256);
    for (let i = 0; i < data.data.length; i += 4) {
      const v = 128 + (Math.random() - 0.5) * 90;
      data.data.set([v, v, v, 255], i);
    }
    ctx.putImageData(data, 0, 0);
  }
  grain = new CanvasTexture(canvas);
  grain.wrapS = grain.wrapT = RepeatWrapping;
  grain.repeat.set(3, 3);
  return grain;
}

const stocks = new Map<string, HTMLCanvasElement>();
/** What paper adds to its colour: a cloudy tone and, where it is raw, the fibres and flecks it was made from. */
function stockOf(raw: boolean, solid = false): HTMLCanvasElement {
  const id = `${raw} ${solid}`;
  const known = stocks.get(id);
  if (known) return known;
  const S = 1024;
  const [canvas, ctx] = canvasOf(S, S);
  const next = scatter(raw ? 71 : 53);
  if (ctx) {
    if (solid) {
      ctx.fillStyle = "#ffffff";
      ctx.fillRect(0, 0, S, S);
    }
    /** Whatever leaves the tile on one side comes in on the other. */
    const around = (x: number, y: number, r: number, draw: () => void) => {
      for (const dx of [-S, 0, S]) for (const dy of [-S, 0, S]) if (x + dx > -r && x + dx < S + r && y + dy > -r && y + dy < S + r) {
        ctx.save();
        ctx.translate(x + dx, y + dy);
        draw();
        ctx.restore();
      }
    };
    for (let i = 0; i < 40; i++) {
      const [r, tone] = [120 + next() * 200, `${i % 2 ? "255,246,228" : "62,40,20"},${(raw ? 0.02 : 0.012) * (0.5 + next())}`];
      around(next() * S, next() * S, r, () => {
        const cloud = ctx.createRadialGradient(0, 0, 0, 0, 0, r);
        cloud.addColorStop(0, `rgba(${tone})`);
        cloud.addColorStop(1, `rgba(${tone.replace(/,[^,]*$/, "")},0)`);
        ctx.fillStyle = cloud;
        ctx.fillRect(-r, -r, r * 2, r * 2);
      });
    }
    for (let i = 0; i < (raw ? 9000 : 2400); i++) {
      const [long, turn, bend, dark] = [3 + next() ** 2 * (raw ? 26 : 12), next() * 6.28, (next() - 0.5) * 9, next() > 0.42];
      ctx.strokeStyle = `rgba(${dark ? "66,40,18" : "255,244,222"},${(raw ? 0.2 : 0.06) * (0.35 + next())})`;
      ctx.lineWidth = 0.5 + next() * 0.8;
      around(next() * S, next() * S, 40, () => {
        ctx.rotate(turn);
        ctx.beginPath();
        ctx.moveTo(-long / 2, 0);
        ctx.quadraticCurveTo(0, bend, long / 2, 0);
        ctx.stroke();
      });
    }
    if (raw) for (let i = 0; i < 420; i++) {
      const r = 0.6 + next() ** 3 * 1.8;
      ctx.fillStyle = `rgba(58,34,14,${0.18 + next() * 0.3})`;
      around(next() * S, next() * S, 4, () => { ctx.beginPath(); ctx.ellipse(0, 0, r * 1.5, r, next() * 3, 0, 7); ctx.fill(); });
    }
  }
  stocks.set(id, canvas);
  return canvas;
}
let rawMap: Texture | undefined;
/** The same raw paper for flaps, lids and folds that carry no print. */
function rawPaper(): Texture {
  if (rawMap) return rawMap;
  rawMap = new CanvasTexture(stockOf(true, true));
  rawMap.colorSpace = SRGBColorSpace;
  rawMap.wrapS = rawMap.wrapT = RepeatWrapping;
  rawMap.repeat.set(1, 1);
  return rawMap;
}

/** Lines pressed into a sheet by hands and filling: never perfectly flat. */
const creases = new Map<"film" | "sheet", Texture>();
function creased(kind: "film" | "sheet"): Texture {
  const known = creases.get(kind);
  if (known) return known;
  const [canvas, ctx] = canvasOf(1024, 1024);
  const next = scatter(7);
  const [count, wide, dark] = kind === "film" ? [70, 16, 0.3] : [26, 30, 0.16];
  if (ctx) {
    ctx.fillStyle = "#808080";
    ctx.fillRect(0, 0, 1024, 1024);
    ctx.lineCap = "round";
    for (let i = 0; i < count; i++) {
      const long = 120 + next() * 420;
      ctx.save();
      // Drawn off the canvas: its shadow is the soft line.
      ctx.shadowBlur = wide * (1 + next() * 2);
      ctx.shadowOffsetX = 4000;
      ctx.shadowColor = next() > 0.5 ? `rgba(255,255,255,${dark})` : `rgba(0,0,0,${dark})`;
      ctx.translate(next() * 1024 - 4000, next() * 1024);
      ctx.rotate(next() * 6.28);
      ctx.lineWidth = wide * (0.6 + next() * 1.6);
      ctx.beginPath();
      ctx.moveTo(-long / 2, 0);
      ctx.quadraticCurveTo(0, (next() - 0.5) * long * 0.5, long / 2, 0);
      ctx.stroke();
      ctx.restore();
    }
  }
  const made = new CanvasTexture(canvas);
  made.wrapS = made.wrapT = RepeatWrapping;
  creases.set(kind, made);
  return made;
}
let woven: Texture | undefined;
/** Threads over and under each other. */
function weave(): Texture {
  if (woven) return woven;
  const [canvas, ctx] = canvasOf(64, 64);
  if (ctx)
    for (let i = 0; i < 8; i++) for (let j = 0; j < 8; j++) {
      const over = (i + j) % 2 === 0;
      const tone = ctx.createLinearGradient(i * 8, j * 8, i * 8 + (over ? 0 : 8), j * 8 + (over ? 8 : 0));
      for (const [at, color] of [[0, "#4a4a4a"], [0.5, "#dcdcdc"], [1, "#4a4a4a"]] as const) tone.addColorStop(at, color);
      ctx.fillStyle = tone;
      ctx.fillRect(i * 8, j * 8, 8, 8);
    }
  woven = new CanvasTexture(canvas);
  woven.wrapS = woven.wrapT = RepeatWrapping;
  woven.repeat.set(26, 26);
  woven.anisotropy = 8;
  return woven;
}
let twist: Texture | undefined;
/** Paper cord, twisted. */
function cordTwist(): Texture {
  if (twist) return twist;
  const [canvas, ctx] = canvasOf(64, 64);
  if (ctx) {
    ctx.fillStyle = "#888888";
    ctx.fillRect(0, 0, 64, 64);
    ctx.lineWidth = 4;
    for (let x = -64; x < 128; x += 16)
      for (const [color, by] of [["#111111", 0], ["#ffffff", 8]] as const) {
        ctx.strokeStyle = color;
        ctx.beginPath();
        ctx.moveTo(x + by, 0);
        ctx.lineTo(x + by + 64, 64);
        ctx.stroke();
      }
  }
  twist = new CanvasTexture(canvas);
  twist.wrapS = twist.wrapT = RepeatWrapping;
  twist.repeat.set(18, 1);
  return twist;
}

const FILM = new Set<PackCode>(["pouch", "coffee_pouch", "sachet"]);
const COATED = new Set<PackCode>(["dori_bag", "loop_bag", "serum", "perfume", "jewel", "gift", "box", "shoe", "soap", "cup", "cup_large", "cup_small"]);

function bodyFor(code: PackCode, doc: Doc): Body {
  const [l, w, h] = [doc.size.length_mm * MM, doc.size.width_mm * MM, doc.size.height_mm * MM];
  const group = new Group();
  const skins: Body["skins"] = [];
  const tints: Body["tints"] = [];
  const film = FILM.has(code) || PACKS[code].feel === "film";
  const printed = (side: Side) => {
    const { feel } = PACKS[code];
    const made = new MeshPhysicalMaterial(feel === "cloth" ? { roughness: 0.96, metalness: 1, bumpMap: weave(), bumpScale: 2.2, sheen: 0.35, sheenRoughness: 0.8 } : PACKS[code].glass ? { roughness: 1, metalness: 1, transparent: true, depthWrite: false } : {
      specularIntensity: film ? 1 : 0.5, roughness: film ? 0.36 : COATED.has(code) ? 0.55 : 0.85, metalness: 1, clearcoat: film ? 0.5 : COATED.has(code) ? 0.3 : 0, clearcoatRoughness: film ? 0.3 : 0.4,
      ...(film ? { bumpMap: creased("film"), bumpScale: 9 } : doc.product === "paper_bag" ? { bumpMap: creased("sheet"), bumpScale: 7 } : { bumpMap: paperGrain(), bumpScale: COATED.has(code) ? 0.12 : 0.5 }),
    });
    skins.push([side, made]);
    return made;
  };
  const plain = (color: string | ((c: Tones) => string), roughness = 0.8, more: ConstructorParameters<typeof MeshPhysicalMaterial>[0] = {}) => {
    const made = new MeshPhysicalMaterial({ roughness, ...more, ...(typeof color === "string" ? { color } : {}) });
    if (typeof color !== "string") tints.push([made, color]);
    return made;
  };
  const add = (shape: BufferGeometry, material: Material | Material[]) => {
    const mesh = new Mesh(shape, material);
    mesh.castShadow = mesh.receiveShadow = true;
    group.add(mesh);
    return mesh;
  };
  const footprint = (round: boolean, width = l, depth = w) => {
    const [canvas, ctx] = canvasOf(256, 256);
    if (ctx) {
      // Drawn off the canvas: only its blurred shadow lands on it.
      ctx.shadowColor = "#000";
      ctx.shadowBlur = 34;
      ctx.shadowOffsetX = 400;
      ctx.beginPath();
      if (round) ctx.arc(128 - 400, 128, 78, 0, 7);
      else ctx.rect(50 - 400, 50, 156, 156);
      ctx.fill();
    }
    const spot = new Mesh(new PlaneGeometry((width * 256) / 156, (depth * 256) / 156), new MeshBasicMaterial({ map: new CanvasTexture(canvas), transparent: true, opacity: 0.62, depthWrite: false }));
    spot.rotation.x = -Math.PI / 2;
    spot.position.y = 0.004;
    group.add(spot);
  };

  const shaped = SHAPES[code];
  if (shaped) shaped({ add, plain, printed, footprint, grain: paperGrain() }, l, w, h);
  else switch (doc.product) {
    case "paper_bag": {
      const closed = code === "bakery";
      const depth = (v: number) => (closed ? 0.05 + 0.95 * ease(0.06, 0.42, v) : 0.82 + 0.18 * ease(0, 0.8, v));
      const crease = (v: number) => (closed ? (1 - depth(v)) * 0.34 + 0.02 : 0.24 * (1 - ease(0, 0.92, v))) * w;
      const soft = (u: number, v: number) => (closed ? 0.022 * Math.sin(u * 9 + v * 6) * Math.sin(v * 11) * Math.sin(Math.PI * u) : 0.012 * Math.sin(Math.PI * u) * Math.sin(Math.PI * v));
      const wide = sheetOf(16, 24, (u, v) => [(u - 0.5) * l, h * (1 - v), (w / 2) * depth(v) + soft(u, v)]);
      // Each side folds in along its middle: two flat halves with a sharp line between.
      const half = (from: number) => sheetOf(1, 24, (u, v) => [l / 2 - crease(v) * (1 - Math.abs(2 * (from + u / 2) - 1)), h * (1 - v), (0.5 - from - u / 2) * w * depth(v)], (u, v) => [from + u / 2, v]);
      const halves = [half(0), half(0.5)];
      const inside = plain(({ base }) => (luminance(base) > 0.35 ? "#d9d2c6" : base), 0.95, { side: BackSide });
      for (const [side, shapes, turn] of [["front", [wide], 0], ["back", [wide], Math.PI], ["right", halves, 0], ["left", halves, Math.PI]] as const) {
        const skin = printed(side);
        for (const shape of shapes) {
          add(shape, skin).rotation.y = turn;
          add(shape, inside).rotation.y = turn;
        }
      }
      if (closed) {
        // The top rolled over once.
        const roll = add(new RoundedBoxGeometry(l * 1.005, h * 0.09, 0.075, 3, 0.03), plain(({ base }) => base, 0.85));
        roll.position.set(0, h * 0.965, 0.02);
      } else {
        const flat = doc.structure === "flat_handle";
        const [half, up, low] = flat ? [l * 0.17, 0.5, 0.02] : [l * 0.16, Math.min(0.62, h * 0.24), 0.2];
        const cord = plain(({ base, ink }) => (flat ? base : ink), flat ? 0.85 : 0.95, flat ? {} : { bumpMap: cordTwist(), bumpScale: 3 });
        for (const front of [1, -1]) {
          const z = front * ((w / 2) * depth(0.06) + (flat ? -0.02 : 0.02));
          const line = new CatmullRomCurve3(
            ([[-half, h - low], [-half, h + up * 0.45], [-half * 0.62, h + up * 0.92], [0, h + up], [half * 0.62, h + up * 0.92], [half, h + up * 0.45], [half, h - low]] as const).map(([x, y]) => new Vector3(x, y, 0)),
          );
          const shape = new TubeGeometry(line, 48, flat ? 0.075 : 0.026, 10);
          if (flat) shape.scale(1, 1, 0.14);
          add(shape, cord).position.z = z;
          if (!flat) for (const x of [-half, half]) add(new SphereGeometry(0.05, 14, 10), cord).position.set(x, h - low, z);
        }
      }
      footprint(false);
      break;
    }
    case "pouch": {
      const flat = doc.structure === "flat";
      const swell = (v: number) => (flat ? Math.max(0, Math.sin(Math.PI * Math.min(1, Math.max(0, (v - 0.07) / 0.86)))) ** 0.7 * 1.5 : ease(0.1, 0.72, v));
      const side = sheetOf(44, 60, (u, v) => {
        const across = Math.max(0, Math.sin(Math.PI * Math.min(1, Math.max(0, (u - 0.035) / 0.93)))) ** 0.62;
        const crumple = 0.016 * across * Math.sin(u * 8 + v * 13) * Math.sin(v * 9 + 1) * Math.min(1, swell(v) * 2);
        // The sides draw in where it is fullest, and the foot is rounded.
        const pull = 1 - 0.05 * swell(v);
        const foot = flat ? 0 : 0.09 * ease(0.86, 1, v) * Math.abs(2 * u - 1) ** 8;
        return [(u - 0.5) * l * pull, h * (1 - v) + foot, 0.006 + (w / 2) * swell(v) * across + crumple];
      });
      add(side, printed("front"));
      add(side, printed("back")).rotation.y = Math.PI;
      footprint(!flat, l * 0.95, flat ? 0.24 : w);
      break;
    }
    case "paper_cup": {
      const [top, low] = [l / 2, w / 2];
      const wall = sheetOf(72, 2, (u, v) => {
        const [a, r] = [(u - 0.5) * 2 * Math.PI, top + (low - top) * v];
        return [r * Math.sin(a), h * (1 - v), r * Math.cos(a)];
      });
      add(wall, printed("wrap"));
      if (doc.structure === "lid") {
        const lid = [[top + 0.012, h - 0.075], [top + 0.034, h - 0.06], [top + 0.036, h + 0.015], [top + 0.012, h + 0.035], [top - 0.02, h + 0.05], [top - 0.05, h + 0.17], [top - 0.075, h + 0.185], [top - 0.1, h + 0.17], [top - 0.115, h + 0.12], [0.001, h + 0.12]];
        add(new LatheGeometry(lid.map(([x = 0, y = 0]) => new Vector2(x, y)), 72), plain(({ base }) => (luminance(base) > 0.35 ? "#26211f" : WHITE), 0.38, { side: DoubleSide }));
      } else {
        add(wall, plain(WHITE, 0.6, { side: BackSide }));
        add(new TorusGeometry(top, 0.02, 12, 72), plain(WHITE, 0.5)).position.y = h;
        group.children.at(-1)?.rotateX(Math.PI / 2);
        const drink = add(new CircleGeometry(low + (top - low) * 0.8, 48), plain("#5a3217", 0.18));
        drink.position.y = h * 0.8;
        drink.rotation.x = -Math.PI / 2;
      }
      footprint(true, w * 1.05, w * 1.05);
      break;
    }
    case "food_wrap": {
      if (code === "sandwich") {
        const [r, long] = [0.62, 3.3];
        const mid = r * 0.86;
        const cover = 2.05;
        const crust = plain("#c98d4c", 0.78, { bumpMap: paperGrain(), bumpScale: 2 });
        for (const [y, tall] of [[mid + 0.13, 0.7], [mid - 0.15, 0.58]] as const) {
          const loaf = new CapsuleGeometry(r * 0.96, long - r * 2, 14, 32);
          loaf.rotateZ(Math.PI / 2);
          loaf.scale(1, tall, 1);
          add(loaf, crust).position.y = y;
        }
        // What is inside, frilled at its edge.
        for (const [color, y, out, waves] of [["#5f9b3a", mid + 0.045, 1.08, 34], ["#c2412d", mid - 0.03, 1.0, 9], ["#f2c14e", mid - 0.09, 1.04, 5]] as const) {
          const leaf = sheetOf(120, 6, (u, v) => {
            const a = u * 2 * Math.PI;
            const k = 1 - v;
            const frill = 1 + 0.035 * Math.sin(a * waves);
            const bend = Math.sign(Math.cos(a)) * (long / 2 - r);
            const x = k * (bend + r * out * frill * Math.cos(a));
            // Tucked in under the paper.
            return [x, y + 0.04 * k * Math.sin(a * waves * 0.5), -k * r * out * frill * Math.sin(a) * (Math.abs(x) < cover / 2 + 0.06 ? 0.78 : 1)];
          });
          add(leaf, plain(color, 0.55, { side: DoubleSide }));
        }
        const paper = sheetOf(40, 72, (u, v) => {
          const a = 0.5 - (v - 0.5) * 2 * Math.PI;
          const k = 1.035 + 0.012 * Math.sin(u * 17 + v * 25) + 0.03 * Math.abs(2 * u - 1) ** 6 + 0.012 * Math.sin(v * 44 + u * 5);
          return [(u - 0.5) * cover, Math.max(0.006, mid + r * k * Math.sin(a)), r * k * Math.cos(a)];
        }, (u, v) => [0.5 + (u - 0.5) * 0.92, 0.5 + (v - 0.5) * 1.95]);
        add(paper, printed("sheet"));
        add(paper, plain(WHITE, 0.95, { side: BackSide }));
        footprint(false, long, r * 1.7);
      } else {
        const shape = (lift: number) => sheetOf(48, 36, (u, v) => {
          const corner = Math.max(0, u + (1 - v) - 1.25);
          return [(u - 0.5) * l - corner * corner * 1.4, 0.012 + lift + 0.07 * Math.sin(u * 5 + v * 2) ** 2 + corner * corner * 3.2 + 0.03 * Math.sin(v * 7) ** 2, (v - 0.5) * w + corner * corner * 0.5];
        });
        const back = plain(WHITE, 0.95, { side: BackSide });
        [0, 1].forEach((i) => {
          const made = shape(i * 0.06);
          const skin = printed("sheet");
          add(made, skin).rotation.y = i ? 0 : 0.16;
          add(made, back).rotation.y = i ? 0 : 0.16;
        });
        footprint(false, l * 0.94, w * 0.9);
      }
      break;
    }
    default: {
      const round = Math.min(0.022, h * 0.06);
      const sides = sidesOf(doc);
      const soap = plain("#efe3cf", 0.45, { clearcoat: 0.3 });
      const all = (["right", "left", "top", "bottom", "front", "back"] as const).map((side) => (sides.includes(side) ? printed(side) : soap));
      /** Between two heights, wearing that part of each side. */
      const piece = (from: number, to: number, less: number) => {
        const shape = new RoundedBoxGeometry(l - less, (to - from) * h, w - less, 3, round);
        const uv = shape.getAttribute("uv");
        for (const { start, count, materialIndex } of shape.groups)
          if (materialIndex !== 2 && materialIndex !== 3) for (let i = start; i < start + count; i++) uv.setY(i, from + uv.getY(i) * (to - from));
        add(shape, all).position.y = ((from + to) / 2) * h;
      };
      const { lid } = PACKS[code];
      if (lid) {
        piece(0, 1 - lid, 0.045);
        piece(1 - lid, 1, 0);
      } else piece(0, 1, 0);
      if (code === "soap") add(new RoundedBoxGeometry(l * 0.93, h * 1.08, w * 0.9, 4, 0.06), soap).position.y = h * 0.54;
      footprint(false);
    }
  }
  const size = new Box3().setFromObject(group, true);
  // A bouquet's paper is far wider than the bouquet it is rolled round.
  const [wide, deep] = code === "bouquet" ? [2.4, 1.2] : [l, w];
  return { group, skins, tints, reach: Math.hypot(Math.max(wide, size.max.x * 1.6), deep) / 2, height: size.max.y, depth: size.max.z - size.min.z };
}

// ───────────── the studio ─────────────

interface Studio {
  gl: WebGLRenderer;
  scene: Scene;
  camera: PerspectiveCamera;
  key: DirectionalLight;
  floor: Mesh;
  plain: Texture;
  bodies: Map<string, Body>;
  /** Slow devices draw fewer pixels. */
  detail: number;
  slow: number;
}
let studio: Studio | null | undefined;
export function open(): Studio | null {
  if (studio !== undefined) return studio;
  try {
    const gl = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "high-performance" });
    gl.setClearColor(0, 0);
    gl.toneMapping = NeutralToneMapping;
    gl.shadowMap.enabled = true;
    const scene = new Scene();
    const room = new RoomEnvironment();
    const light = new PMREMGenerator(gl);
    scene.environment = light.fromScene(room, 0.05).texture;
    scene.environmentIntensity = 0.5;
    room.dispose();
    light.dispose();
    const key = new DirectionalLight("#fff1e0", 1.75);
    key.castShadow = true;
    key.shadow.mapSize.set(1024, 1024);
    key.shadow.radius = 8;
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.02;
    const rim = new DirectionalLight("#e6efff", 0.7);
    rim.position.set(6, 3, -2);
    const floor = new Mesh(new PlaneGeometry(60, 60), new ShadowMaterial({ color: "#2a1608", opacity: 0.26 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(key, key.target, rim, floor);
    const [dot, ctx] = canvasOf(2, 2);
    if (ctx) {
      ctx.fillStyle = "#00ff00";
      ctx.fillRect(0, 0, 2, 2);
    }
    studio = { gl, scene, camera: new PerspectiveCamera(22, 1, 0.5, 80), key, floor, plain: new CanvasTexture(dot), bodies: new Map(), detail: 1, slow: 0 };
  } catch {
    studio = null;
  }
  return studio;
}

interface Skin { print: Texture; shine: Texture | null }
/** Print and foil of every side, as light sees them. */
function skinsOf(doc: Doc, px: number, code: PackCode): Map<Side, Skin> {
  const { glass, feel } = PACKS[code];
  const made = new Map<Side, Skin>();
  // Film and cloth have a surface of their own.
  const paper = !glass && feel === undefined && !FILM.has(code);
  const texture = (canvas: HTMLCanvasElement) => {
    const t = new CanvasTexture(canvas);
    t.anisotropy = 8;
    if (doc.product === "food_wrap") t.wrapS = t.wrapT = RepeatWrapping;
    return t;
  };
  const faces = new Map(renderFaces(doc, NO_IMAGES, px));
  if (glass)
    // Only the ink: the wall under it is seen through.
    for (const [side, face] of faces) {
      const [ink, on] = canvasOf(face.width, face.height);
      if (on) for (const l of artOf(doc, side).layers) drawLayer(on, l, face.width, face.height, NO_IMAGES);
      faces.set(side, ink);
    }
  for (const [side, face] of faces) {
    const ctx = face.getContext("2d");
    const { width: w, height: h } = face;
    if (ctx && paper) {
      // A tile is fourteen centimetres of paper, whatever the size of the side.
      const k = (w / sideSize(doc, side).w) * (140 / 1024);
      const tile = ctx.createPattern(stockOf(isRaw(artOf(doc, side).background ?? "")), "repeat");
      tile?.setTransform(new DOMMatrix([k, 0, 0, k, 0, 0]));
      if (tile) {
        ctx.fillStyle = tile;
        ctx.fillRect(0, 0, w, h);
      }
    }
    let shine: Texture | null = null;
    if (ctx && artOf(doc, side).layers.some((l) => l.type !== "image" && l.finish === "foil_gold")) {
      drawFinish(ctx, doc, side, w, h, { finish: "foil_gold", color: GOLD });
      const [mask, on] = canvasOf(w, h);
      if (on) {
        // Green is roughness and blue is metal.
        on.fillStyle = "#00ff00";
        on.fillRect(0, 0, w, h);
        drawFinish(on, doc, side, w, h, { finish: "foil_gold", color: "#005c96" });
        shine = texture(mask);
      }
    }
    if (ctx && doc.product === "pouch") {
      // The heat seal and the tear line.
      for (const [y, a] of [[0.075, 0.16], [0.13, 0.1]] as const) {
        ctx.fillStyle = `rgba(0,0,0,${a})`;
        ctx.fillRect(0, y * h, w, Math.max(1, h * 0.0025));
        ctx.fillStyle = `rgba(255,255,255,${a * 1.4})`;
        ctx.fillRect(0, y * h + h * 0.0025, w, Math.max(1, h * 0.0025));
      }
    }
    if (ctx && doc.product === "shipping_box" && side === "top") {
      ctx.fillStyle = "rgba(0,0,0,.35)";
      ctx.fillRect(0, h / 2 - h * 0.003, w, h * 0.006);
    }
    const print = texture(face);
    print.colorSpace = SRGBColorSpace;
    made.set(side, { print, shine });
  }
  return made;
}

export function modelOf(doc: Doc, code: PackCode, px: number): Model {
  const s = open();
  if (!s) {
    const faces = renderFaces(doc, NO_IMAGES, px);
    return { draw: (ctx, w, h, yaw, pitch) => { drawModel(ctx, w, h, doc, faces, yaw, pitch); }, dispose: () => undefined, stand: () => null };
  }
  const skins = skinsOf(doc, px, code);
  const main = artOf(doc, sidesOf(doc)[0] ?? "front");
  const base = main.background ?? WHITE;
  // The letters say what the ink is; a print may start with another colour.
  const lettering = (main.layers.findLast((l) => l.type === "text") ?? main.layers.find((l) => l.type !== "image"))?.color ?? "#222222";
  const tones: Tones = { base, ink: lettering === base ? "#222222" : lettering };
  const stand = () => {
    let body = s.bodies.get(code);
    if (!body) {
      body = bodyFor(code, doc);
      s.bodies.set(code, body);
      s.scene.add(body.group);
    }
    for (const b of s.bodies.values()) b.group.visible = false;
    for (const [side, material] of body.skins) {
      const skin = skins.get(side);
      material.map = skin?.print ?? null;
      material.metalnessMap = material.roughnessMap = skin?.shine ?? s.plain;
    }
    const raw = isRaw(base) && PACKS[code].feel === undefined && !FILM.has(code);
    if (COATED.has(code)) for (const [, material] of body.skins) Object.assign(material, raw ? { clearcoat: 0, roughness: 0.9, bumpScale: 0.6 } : { clearcoat: 0.3, roughness: 0.55, bumpScale: 0.12 });
    for (const [material, pick] of body.tints) {
      material.color = new Color(pick(tones));
      const map = raw && material.roughness >= 0.6 ? rawPaper() : null;
      if (material.map !== map) Object.assign(material, { map, needsUpdate: true });
    }
    return body;
  };
  return {
    stand,
    draw: (ctx, w, h, yaw, pitch) => {
      const began = performance.now();
      const body = stand();
      body.group.visible = true;
      body.group.rotation.y = yaw;

      const { reach, height } = body;
      const [vw, vh] = [Math.max(2, Math.round(w * s.detail)), Math.max(2, Math.round(h * s.detail))];
      const { camera, key, gl } = s;
      const tall = height * Math.cos(pitch) + 2 * reach * Math.abs(Math.sin(pitch));
      const half = Math.tan((camera.fov * Math.PI) / 360);
      camera.aspect = vw / vh;
      const far = Math.max((tall * 0.53) / half, (reach * 0.97) / (half * camera.aspect)) + reach * 0.7;
      camera.position.set(0, height * 0.49 + far * Math.sin(pitch), far * Math.cos(pitch));
      camera.lookAt(0, height * 0.49, 0);
      camera.updateProjectionMatrix();
      const span = Math.max(reach, height) * 1.7;
      key.position.set(-span * 1.1, height * 0.5 + span * 1.6, span * 1.5);
      key.target.position.set(0, height * 0.3, 0);
      Object.assign(key.shadow.camera, { left: -span, right: span, top: span, bottom: -span, near: 0.1, far: span * 6 });
      key.shadow.camera.updateProjectionMatrix();

      const canvas = gl.domElement;
      if (canvas.width < vw || canvas.height < vh) gl.setSize(Math.max(canvas.width, vw), Math.max(canvas.height, vh), false);
      gl.setViewport(0, 0, vw, vh);
      gl.setScissor(0, 0, vw, vh);
      gl.setScissorTest(true);
      gl.render(s.scene, camera);
      ctx.drawImage(canvas, 0, canvas.height - vh, vw, vh, 0, 0, w, h);
      s.slow = performance.now() - began > 34 ? s.slow + 1 : Math.max(0, s.slow - 1);
      if (s.slow > 12 && s.detail > 0.5) {
        s.detail -= 0.25;
        s.slow = 0;
      }
    },
    dispose: () => {
      for (const { print, shine } of skins.values()) {
        print.dispose();
        shine?.dispose();
      }
    },
  };
}

/** The studio wall and floor: the ground colour under a soft light. */
export function drawGround(ctx: CanvasRenderingContext2D, w: number, h: number, color: string): void {
  ctx.fillStyle = color;
  ctx.fillRect(0, 0, w, h);
  const glow = ctx.createRadialGradient(w * 0.42, h * 0.3, 0, w * 0.42, h * 0.3, Math.max(w, h) * 0.75);
  glow.addColorStop(0, "rgba(255,255,255,.38)");
  glow.addColorStop(0.55, "rgba(255,255,255,0)");
  glow.addColorStop(1, "rgba(40,24,12,.16)");
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);
}
/** The same light for a page's own ground. */
export const STUDIO_LIGHT = "radial-gradient(circle at 42% 30%, rgba(255,255,255,.38), rgba(255,255,255,0) 55%, rgba(40,24,12,.16) 100%)";

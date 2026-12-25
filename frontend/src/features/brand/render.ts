import {
  BackSide, Box3, BufferGeometry, CanvasTexture, CapsuleGeometry, CatmullRomCurve3, CircleGeometry, Color, DirectionalLight, DoubleSide, Float32BufferAttribute, Group, LatheGeometry, Mesh,
  MeshBasicMaterial, MeshPhysicalMaterial, NeutralToneMapping, PMREMGenerator, PerspectiveCamera, PlaneGeometry, RepeatWrapping, SRGBColorSpace, Scene, ShadowMaterial, SphereGeometry, TorusGeometry, TubeGeometry, Vector2,
  Vector3, WebGLRenderer,
} from "three";
import type { Material, Texture } from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import type { Images } from "../designs/draw";
import { canvasOf, drawFinish, drawModel, renderFaces } from "../designs/draw";
import type { Doc, Side } from "../designs/model";
import { artOf, luminance, sidesOf } from "../designs/model";
import type { PackCode } from "./packs";
import { PACKS } from "./packs";

/**
 * The packaging as a photographed product: real shapes, paper that takes light,
 * foil that reflects, and a shadow under it. One renderer draws for every canvas
 * on the page. A device without WebGL gets the flat drawing Studio uses.
 */
export interface Model {
  draw: (ctx: CanvasRenderingContext2D, w: number, h: number, yaw: number, pitch: number) => void;
  dispose: () => void;
}

const NO_IMAGES: Images = new Map();
const GOLD = "#f0cd88";
/** One unit is ten centimetres. */
const MM = 0.01;
const WHITE = "#f7f4ee";

// ───────────── shapes ─────────────

type P3 = [number, number, number];
/** A sheet of paper bent by `at`: `u` runs right and `v` runs down, seen from its printed side. */
function sheetOf(cols: number, rows: number, at: (u: number, v: number) => P3, map: (u: number, v: number) => [number, number] = (u, v) => [u, v]): BufferGeometry {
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
const ease = (from: number, to: number, x: number) => {
  const k = Math.min(1, Math.max(0, (x - from) / (to - from)));
  return k * k * (3 - 2 * k);
};

/** A pack's shape: `skins` take the design, `tints` take a colour from it. */
interface Body {
  group: Group;
  skins: [Side, MeshPhysicalMaterial][];
  tints: [MeshPhysicalMaterial, (colors: Tones) => string][];
  /** Half its widest turn, and its height. */
  reach: number;
  height: number;
}
interface Tones { base: string; ink: string }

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

const FILM = new Set<PackCode>(["pouch", "coffee_pouch", "sachet"]);
const COATED = new Set<PackCode>(["serum", "perfume", "jewel", "gift", "box", "shoe", "soap", "cup", "cup_large", "cup_small"]);

function bodyFor(code: PackCode, doc: Doc): Body {
  const [l, w, h] = [doc.size.length_mm * MM, doc.size.width_mm * MM, doc.size.height_mm * MM];
  const group = new Group();
  const skins: Body["skins"] = [];
  const tints: Body["tints"] = [];
  const film = FILM.has(code);
  const printed = (side: Side) => {
    const made = new MeshPhysicalMaterial({
      roughness: film ? 0.42 : COATED.has(code) ? 0.55 : 0.85, metalness: 1, clearcoat: film ? 0.35 : COATED.has(code) ? 0.12 : 0, clearcoatRoughness: 0.45,
      ...(film ? {} : { bumpMap: paperGrain(), bumpScale: COATED.has(code) ? 0.12 : 0.5 }),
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

  switch (doc.product) {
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
        const cord = plain(({ base, ink }) => (flat ? base : ink), flat ? 0.85 : 0.7);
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
  return { group, skins, tints, reach: Math.hypot(Math.max(l, size.max.x * 1.6), w) / 2, height: size.max.y };
}

// ───────────── the studio ─────────────

interface Studio {
  gl: WebGLRenderer;
  scene: Scene;
  camera: PerspectiveCamera;
  key: DirectionalLight;
  plain: Texture;
  bodies: Map<string, Body>;
  /** Slow devices draw fewer pixels. */
  detail: number;
  slow: number;
}
let studio: Studio | null | undefined;
function open(): Studio | null {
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
    key.shadow.mapSize.set(512, 512);
    key.shadow.radius = 4;
    key.shadow.bias = -0.0004;
    key.shadow.normalBias = 0.02;
    const rim = new DirectionalLight("#e6efff", 0.7);
    rim.position.set(6, 3, -2);
    const floor = new Mesh(new PlaneGeometry(60, 60), new ShadowMaterial({ opacity: 0.24 }));
    floor.rotation.x = -Math.PI / 2;
    floor.receiveShadow = true;
    scene.add(key, key.target, rim, floor);
    const [dot, ctx] = canvasOf(2, 2);
    if (ctx) {
      ctx.fillStyle = "#00ff00";
      ctx.fillRect(0, 0, 2, 2);
    }
    studio = { gl, scene, camera: new PerspectiveCamera(22, 1, 0.5, 80), key, plain: new CanvasTexture(dot), bodies: new Map(), detail: 1, slow: 0 };
  } catch {
    studio = null;
  }
  return studio;
}

interface Skin { print: Texture; shine: Texture | null }
/** Print and foil of every side, as light sees them. */
function skinsOf(doc: Doc, px: number): Map<Side, Skin> {
  const made = new Map<Side, Skin>();
  const texture = (canvas: HTMLCanvasElement) => {
    const t = new CanvasTexture(canvas);
    t.anisotropy = 8;
    if (doc.product === "food_wrap") t.wrapS = t.wrapT = RepeatWrapping;
    return t;
  };
  for (const [side, face] of renderFaces(doc, NO_IMAGES, px)) {
    const ctx = face.getContext("2d");
    const { width: w, height: h } = face;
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
    return { draw: (ctx, w, h, yaw, pitch) => { drawModel(ctx, w, h, doc, faces, yaw, pitch); }, dispose: () => undefined };
  }
  const skins = skinsOf(doc, px);
  const main = artOf(doc, sidesOf(doc)[0] ?? "front");
  const base = main.background ?? WHITE;
  const lettering = main.layers.find((l) => l.type !== "image")?.color ?? "#222222";
  const tones: Tones = { base, ink: lettering === base ? "#222222" : lettering };
  return {
    draw: (ctx, w, h, yaw, pitch) => {
      const began = performance.now();
      let body = s.bodies.get(code);
      if (!body) {
        body = bodyFor(code, doc);
        s.bodies.set(code, body);
        s.scene.add(body.group);
      }
      for (const b of s.bodies.values()) b.group.visible = b === body;
      for (const [side, material] of body.skins) {
        const skin = skins.get(side);
        material.map = skin?.print ?? null;
        material.metalnessMap = material.roughnessMap = skin?.shine ?? s.plain;
      }
      for (const [material, pick] of body.tints) material.color = new Color(pick(tones));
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

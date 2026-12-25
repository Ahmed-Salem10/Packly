import { fontOf } from "./fonts";
import type { Doc, Finish, Gradient, Layer, Pattern, Side, SideArt, Stroke, TextLayer } from "./model";
import { MATERIALS, artOf, sideName, sideSize, sidesOf, structureOf } from "./model";
import { SHAPES } from "./shapes";

/**
 * Every picture of a design comes from here: the editor, the thumbnails, the
 * turning model, the flat view and the exported file, so they always agree.
 */
type Ctx = CanvasRenderingContext2D;
export type Images = ReadonlyMap<string, ImageBitmap>;
export type Faces = ReadonlyMap<Side, HTMLCanvasElement>;

const ARABIC = /[\u0590-\u08ff\ufb50-\ufefc]/;
const LINE = 1.35;

const isRtl = (layer: TextLayer, line: string) => (layer.direction ? layer.direction === "rtl" : ARABIC.test(line));
/** Letter spacing breaks joined Arabic letters apart, so only other scripts get it. */
const spacingOf = (layer: TextLayer, line: string, px: number) => (ARABIC.test(line) ? "0px" : `${(layer.spacing * px).toFixed(2)}px`);

/** The typed lines, wrapped between words when the text has a width. Needs `ctx.font`. */
export function textLines(ctx: Ctx, layer: TextLayer, unit: number): string[] {
  const typed = layer.text.split("\n");
  if (!layer.width) return typed;
  const most = layer.width * unit;
  return typed.flatMap((line) => {
    ctx.letterSpacing = spacingOf(layer, line, layer.size * unit);
    const lines: string[] = [];
    let now = "";
    for (const word of line.split(" ")) {
      const next = now === "" ? word : `${now} ${word}`;
      if (now !== "" && ctx.measureText(next).width > most) {
        lines.push(now);
        now = word;
      } else now = next;
    }
    return [...lines, now];
  });
}

/** The size of a text block, in the same unit as `unit` (the side's shorter edge). */
export function textBox(ctx: Ctx | null, layer: TextLayer, unit: number): { w: number; h: number } {
  const px = layer.size * unit;
  const each = px * (layer.line_height ?? LINE);
  if (!ctx) {
    const lines = layer.text.split("\n");
    return { w: layer.width ? layer.width * unit : Math.max(px * 0.5, ...lines.map((l) => l.length * px * 0.5)), h: lines.length * each };
  }
  ctx.save();
  ctx.font = fontOf(layer.font, layer.bold, px);
  const lines = textLines(ctx, layer, unit);
  let w = layer.width ? layer.width * unit : px * 0.5;
  if (!layer.width)
    for (const line of lines) {
      ctx.letterSpacing = spacingOf(layer, line, px);
      w = Math.max(w, ctx.measureText(line).width);
    }
  ctx.restore();
  return { w, h: lines.length * each };
}

export function layerBox(ctx: Ctx | null, layer: Layer, unit: number): { w: number; h: number } {
  return layer.type === "text" ? textBox(ctx, layer, unit) : { w: layer.w * unit, h: layer.h * unit };
}

const FOIL: Record<string, [string, string, string]> = {
  foil_gold: ["#a8791f", "#f7e199", "#c9992f"],
  foil_silver: ["#8d949c", "#f4f6f8", "#aab1b8"],
  foil_copper: ["#94502e", "#f3bd9b", "#b96c42"],
};

/** Colours across a box centred on the origin. */
function gradientOf(ctx: Ctx, g: Gradient, w: number, h: number): CanvasGradient {
  const a = (g.angle * Math.PI) / 180;
  const half = (Math.abs(w * Math.cos(a)) + Math.abs(h * Math.sin(a))) / 2;
  const [dx, dy] = [Math.cos(a) * half, Math.sin(a) * half];
  const paint = g.kind === "radial" ? ctx.createRadialGradient(0, 0, 0, 0, 0, Math.max(w, h) / 2) : ctx.createLinearGradient(-dx, -dy, dx, dy);
  for (const s of g.stops) paint.addColorStop(s.at, s.color);
  return paint;
}
/** A picture of the metal, so foil can be told from plain ink on the screen. */
function foilOf(ctx: Ctx, finish: Finish, w: number, h: number): CanvasGradient | null {
  const tones = FOIL[finish];
  if (!tones) return null;
  const [dark, light, mid] = tones;
  return gradientOf(ctx, { kind: "linear", angle: 35, stops: [{ at: 0, color: dark }, { at: 0.3, color: light }, { at: 0.5, color: mid }, { at: 0.72, color: light }, { at: 1, color: dark }] }, w, h);
}
type Paint = string | CanvasGradient;
/** The area a finish covers, in one flat colour, instead of the picture itself. */
export interface Only {
  finish: Finish;
  color: string;
}

function strokeOn(ctx: Ctx, stroke: Stroke, unit: number, paint: Paint) {
  ctx.strokeStyle = paint;
  ctx.lineWidth = stroke.width * unit;
  ctx.lineJoin = "round";
  ctx.lineCap = stroke.dashed ? "butt" : "round";
  ctx.setLineDash(stroke.dashed ? [ctx.lineWidth * 3, ctx.lineWidth * 2] : []);
}

function drawText(ctx: Ctx, layer: TextLayer, unit: number, fill: Paint, line: Paint | null) {
  const px = layer.size * unit;
  const each = px * (layer.line_height ?? LINE);
  const { w, h } = textBox(ctx, layer, unit);
  ctx.font = fontOf(layer.font, layer.bold, px);
  ctx.textBaseline = "middle";
  textLines(ctx, layer, unit).forEach((text, i) => {
    const rtl = isRtl(layer, text);
    ctx.direction = rtl ? "rtl" : "ltr";
    ctx.letterSpacing = spacingOf(layer, text, px);
    // "start" is the right edge for Arabic and the left edge for English.
    const edge = layer.align === "center" ? 0 : (layer.align === "start") === rtl ? 1 : -1;
    ctx.textAlign = edge === 0 ? "center" : edge === 1 ? "right" : "left";
    const y = -h / 2 + (i + 0.5) * each;
    if (layer.stroke && line) {
      // Under the fill, and twice as wide: letters keep their shape.
      strokeOn(ctx, { ...layer.stroke, width: layer.stroke.width * 2 }, unit, line);
      ctx.strokeText(text, (edge * w) / 2, y);
    }
    ctx.fillStyle = fill;
    ctx.fillText(text, (edge * w) / 2, y);
  });
}

/** The layer's own outline in a 100 by 100 box. */
export const outlineText = (layer: Layer) => (layer.type === "path" ? layer.d : layer.type === "shape" ? (SHAPES[layer.shape] ?? SHAPES.rect ?? "") : "");

export function drawLayer(ctx: Ctx, layer: Layer, w: number, h: number, images: Images, only?: Only) {
  if (layer.hidden || (only && layer.finish !== only.finish)) return;
  const unit = Math.min(w, h);
  ctx.save();
  ctx.translate(layer.x * w, layer.y * h);
  ctx.rotate((layer.rotation * Math.PI) / 180);
  if (layer.flip_x || layer.flip_y) ctx.scale(layer.flip_x ? -1 : 1, layer.flip_y ? -1 : 1);
  if (!only) ctx.globalAlpha *= layer.opacity;
  const box = layerBox(ctx, layer, unit);
  const foil = only ? only.color : layer.finish ? foilOf(ctx, layer.finish, box.w, box.h) : null;
  if (!only && (layer.finish === "emboss" || layer.finish === "deboss")) {
    const d = Math.max(unit * 0.006, 0.6) * (layer.finish === "emboss" ? 1 : -1);
    ctx.shadowColor = "rgb(0 0 0 / 0.45)";
    [ctx.shadowOffsetX, ctx.shadowOffsetY, ctx.shadowBlur] = [d, d, Math.abs(d) * 1.5];
  }
  if (layer.type === "text") {
    drawText(ctx, layer, unit, foil ?? (layer.gradient ? gradientOf(ctx, layer.gradient, box.w, box.h) : layer.color), foil ?? layer.stroke?.color ?? null);
  } else if (layer.type === "image") {
    if (layer.radius) {
      ctx.beginPath();
      ctx.roundRect(-box.w / 2, -box.h / 2, box.w, box.h, layer.radius * Math.min(box.w, box.h));
      ctx.clip();
    }
    const image = images.get(layer.file_id);
    if (only) {
      ctx.fillStyle = only.color;
      ctx.fillRect(-box.w / 2, -box.h / 2, box.w, box.h);
    } else if (image) {
      const { x, y, w: cw, h: ch } = layer.crop ?? { x: 0, y: 0, w: 1, h: 1 };
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(image, x * image.width, y * image.height, cw * image.width, ch * image.height, -box.w / 2, -box.h / 2, box.w, box.h);
    } else {
      ctx.fillStyle = "rgb(120 130 145 / 0.25)";
      ctx.fillRect(-box.w / 2, -box.h / 2, box.w, box.h);
    }
  } else {
    // Stretch the outline, not the pen: a line keeps one width all around.
    const path = new Path2D();
    path.addPath(new Path2D(outlineText(layer)), new DOMMatrix([box.w / 100, 0, 0, box.h / 100, -box.w / 2, -box.h / 2]));
    const color = layer.gradient ? gradientOf(ctx, layer.gradient, box.w, box.h) : layer.color;
    if (color !== null) {
      ctx.fillStyle = foil ?? color;
      ctx.fill(path, layer.type === "path" ? layer.rule : "evenodd");
    }
    if (layer.stroke) {
      strokeOn(ctx, layer.stroke, unit, foil ?? layer.stroke.color);
      ctx.stroke(path);
    }
  }
  ctx.restore();
}

/** One tile of the patterns that repeat a shape. */
const TILES: Record<string, { shape: string; size: number; shift: number } | undefined> = {
  stars: { shape: "star", size: 0.42, shift: 0.5 }, hearts: { shape: "heart", size: 0.36, shift: 0.5 }, leaves: { shape: "leaf", size: 0.5, shift: 0.5 },
  zellige: { shape: "star8", size: 0.94, shift: 0 }, plus: { shape: "plus", size: 0.3, shift: 0.5 },
};

export const patternStep = (pattern: Pattern, w: number, h: number) => Math.max(pattern.scale * Math.min(w, h), 3);
export function drawPattern(ctx: Ctx, pattern: Pattern, w: number, h: number, t = patternStep(pattern, w, h)) {
  ctx.save();
  ctx.fillStyle = pattern.color;
  ctx.strokeStyle = pattern.color;
  ctx.lineWidth = t * 0.16;
  const each = (fn: (x: number, y: number, i: number, j: number) => void) => {
    for (let j = 0; j * t < h + t; j++) for (let i = 0; i * t < w + t; i++) fn(i * t, j * t, i, j);
  };
  const line = (points: [number, number][]) => {
    ctx.beginPath();
    points.forEach(([x, y], i) => {
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.stroke();
  };
  const tile = TILES[pattern.kind];
  const outline = tile && SHAPES[tile.shape];
  if (tile && outline) {
    const path = new Path2D(outline);
    each((x, y, i, j) => {
      const k = (t * tile.size) / 100;
      ctx.save();
      ctx.translate(x + (j % 2) * tile.shift * t, y + t / 2);
      if (pattern.kind === "leaves") ctx.rotate(((i + j) % 2) * Math.PI);
      ctx.scale(k, k);
      ctx.translate(-50, -50);
      if (pattern.kind === "zellige") {
        ctx.lineWidth = 7;
        ctx.stroke(path);
      } else ctx.fill(path, "evenodd");
      ctx.restore();
    });
    ctx.restore();
    return;
  }
  switch (pattern.kind) {
    case "scales":
      ctx.lineWidth = t * 0.09;
      for (let j = Math.ceil(h / (t / 2)) + 1; j >= 0; j--)
        for (let x = (j % 2) * (t / 2); x < w + t; x += t) {
          ctx.beginPath();
          ctx.arc(x, (j * t) / 2, t / 2, Math.PI, 0);
          ctx.stroke();
        }
      break;
    case "chevrons":
      for (let y = 0; y < h + t; y += t) line(Array.from({ length: Math.ceil(w / (t / 2)) + 2 }, (_, i): [number, number] => [(i * t) / 2, y + (i % 2 ? t * 0.45 : 0)]));
      break;
    case "herringbone":
      ctx.lineWidth = t * 0.12;
      each((x, y) => {
        line([[x, y], [x + t / 2, y + t / 2]]);
        line([[x + t, y], [x + t / 2, y + t / 2]]);
      });
      break;
    case "stripes":
      ctx.lineWidth = t * 0.4;
      for (let x = -h - t; x < w + t; x += t) line([[x, h + t], [x + h + 2 * t, -t]]);
      break;
    case "lines":
      for (let y = t / 2; y < h; y += t) ctx.fillRect(0, y, w, t * 0.25);
      break;
    case "checks":
      each((x, y, i, j) => {
        if ((i + j) % 2 === 0) ctx.fillRect(x, y, t, t);
      });
      break;
    case "grid":
      ctx.lineWidth = t * 0.07;
      for (let x = t / 2; x < w; x += t) line([[x, 0], [x, h]]);
      for (let y = t / 2; y < h; y += t) line([[0, y], [w, y]]);
      break;
    case "waves":
      for (let y = t / 2; y < h + t; y += t) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        for (let x = 0; x < w; x += t) {
          ctx.quadraticCurveTo(x + t / 4, y - t / 2.5, x + t / 2, y);
          ctx.quadraticCurveTo(x + (3 * t) / 4, y + t / 2.5, x + t, y);
        }
        ctx.stroke();
      }
      break;
    case "triangles":
      each((x, y, _i, j) => {
        const o = (j % 2) * (t / 2);
        ctx.beginPath();
        ctx.moveTo(x + o, y + t * 0.2);
        ctx.lineTo(x + o + t * 0.28, y + t * 0.7);
        ctx.lineTo(x + o - t * 0.28, y + t * 0.7);
        ctx.fill();
      });
      break;
    case "confetti":
      each((x, y, i, j) => {
        // Scattered, but always the same scatter.
        const n = Math.abs(Math.sin(i * 12.9 + j * 78.2) * 43758.5) % 1;
        ctx.save();
        ctx.translate(x + n * t * 0.7, y + ((n * 7) % 1) * t * 0.7);
        ctx.rotate(n * Math.PI * 2);
        if (n < 0.4) ctx.fillRect(-t * 0.14, -t * 0.05, t * 0.28, t * 0.1);
        else {
          ctx.beginPath();
          ctx.arc(0, 0, t * 0.07, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      });
      break;
    default:
      each((x, y, _i, j) => {
        ctx.beginPath();
        ctx.arc(x + (j % 2) * (t / 2), y, t * 0.16, 0, Math.PI * 2);
        ctx.fill();
      });
  }
  ctx.restore();
}

/**
 * One side at the origin, `w` by `h`. `bleed` lets the artwork run past the
 * edges by that much; `bare` leaves out the background.
 */
export function drawSide(ctx: Ctx, doc: Doc, side: Side, w: number, h: number, images: Images, { bleed = 0, bare = false, skip }: { bleed?: number; bare?: boolean; skip?: string | null } = {}): void {
  const art = artOf(doc, side);
  ctx.save();
  ctx.beginPath();
  ctx.rect(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed);
  ctx.clip();
  if (!bare) drawGround(ctx, doc, art, w, h, bleed);
  for (const layer of art.layers) if (layer.id !== skip) drawLayer(ctx, layer, w, h, images);
  ctx.restore();
}

export function drawGround(ctx: Ctx, doc: Doc, art: SideArt, w: number, h: number, bleed = 0): void {
  ctx.fillStyle = art.background ?? MATERIALS[doc.material].color;
  ctx.fillRect(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed);
  if (art.gradient) {
    ctx.save();
    ctx.translate(w / 2, h / 2);
    ctx.fillStyle = gradientOf(ctx, art.gradient, w, h);
    ctx.fillRect(-w / 2 - bleed, -h / 2 - bleed, w + 2 * bleed, h + 2 * bleed);
    ctx.restore();
  }
  if (art.pattern) {
    // Whole tiles further out, so the pattern sits where it does without bleed.
    const t = patternStep(art.pattern, w, h);
    const out = Math.ceil(bleed / (2 * t)) * 2 * t;
    ctx.save();
    ctx.translate(-out, -out);
    drawPattern(ctx, art.pattern, w + 2 * out, h + 2 * out, t);
    ctx.restore();
  }
}

/** Only where one finish goes, for the factory's plate. */
export function drawFinish(ctx: Ctx, doc: Doc, side: Side, w: number, h: number, only: Only, bleed = 0): void {
  ctx.save();
  ctx.beginPath();
  ctx.rect(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed);
  ctx.clip();
  for (const layer of artOf(doc, side).layers) drawLayer(ctx, layer, w, h, NO_IMAGES, only);
  ctx.restore();
}
const NO_IMAGES: Images = new Map();

export function canvasOf(w: number, h: number): [HTMLCanvasElement, Ctx | null] {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(w));
  canvas.height = Math.max(1, Math.round(h));
  return [canvas, canvas.getContext("2d")];
}

/** Each side drawn once, at most `px` long, for the model and the flat view. */
export function renderFaces(doc: Doc, images: Images, px: number, before?: { doc: Doc; faces: Faces }): Faces {
  // A side that did not change keeps its picture: typing redraws one side, not six.
  const same = before && before.doc.product === doc.product && before.doc.material === doc.material && before.doc.size === doc.size;
  return new Map(
    sidesOf(doc).map((side) => {
      const old = same && before.doc.sides[side] === doc.sides[side] ? before.faces.get(side) : undefined;
      if (old) return [side, old];
      const { w, h } = sideSize(doc, side);
      const k = px / Math.max(w, h);
      const [canvas, ctx] = canvasOf(w * k, h * k);
      if (ctx) drawSide(ctx, doc, side, canvas.width, canvas.height, images);
      return [side, canvas];
    }),
  );
}

// ───────────── the model ─────────────

type V3 = [number, number, number];
interface Panel {
  side: Side;
  origin: V3;
  u: V3;
  v: V3;
  normal: V3;
}

/** The six panels seen from outside: origin at their top left, `u` right, `v` down. */
function panels(l: number, w: number, h: number): Panel[] {
  const [x, y, z] = [l / 2, h / 2, w / 2];
  return [
    { side: "front", origin: [-x, y, z], u: [l, 0, 0], v: [0, -h, 0], normal: [0, 0, 1] },
    { side: "right", origin: [x, y, z], u: [0, 0, -w], v: [0, -h, 0], normal: [1, 0, 0] },
    { side: "back", origin: [x, y, -z], u: [-l, 0, 0], v: [0, -h, 0], normal: [0, 0, -1] },
    { side: "left", origin: [-x, y, -z], u: [0, 0, w], v: [0, -h, 0], normal: [-1, 0, 0] },
    { side: "top", origin: [-x, y, -z], u: [l, 0, 0], v: [0, 0, w], normal: [0, 1, 0] },
    { side: "bottom", origin: [-x, -y, z], u: [l, 0, 0], v: [0, 0, -w], normal: [0, -1, 0] },
  ];
}

/** Turn by `yaw`, look down by `pitch`: screen x, screen y (down) and depth (towards the viewer). */
export function project([x, y, z]: V3, yaw: number, pitch: number): V3 {
  const px = x * Math.cos(yaw) + z * Math.sin(yaw);
  const pz = -x * Math.sin(yaw) + z * Math.cos(yaw);
  return [px, -(y * Math.cos(pitch) - pz * Math.sin(pitch)), y * Math.sin(pitch) + pz * Math.cos(pitch)];
}

const isBag = (doc: Doc) => doc.product === "paper_bag";
/** Panels that are an opening, not a side. */
const isOpen = (doc: Doc, side: Side) => (isBag(doc) && side === "top") || (structureOf(doc).without?.includes(side) ?? false);
/** The sheet of paper or of a cutting drawing. */
const isSheet = (doc: Doc) => doc.product === "food_wrap" || doc.product === "custom_dieline";

/** The finished packaging in the middle of a `W` by `H` area. */
export function drawModel(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, yaw: number, pitch: number): void {
  const { length_mm: l, width_mm: w, height_mm: h } = doc.size;
  ctx.save();
  if (doc.product === "paper_cup") drawCup(ctx, W, H, doc, faces, yaw);
  else if (doc.product === "pouch") drawPouch(ctx, W, H, doc, faces, yaw);
  else if (isSheet(doc)) drawSolid(ctx, W, H, doc, faces, [l, w, 2], yaw, Math.max(pitch, 0.7));
  else drawSolid(ctx, W, H, doc, faces, [l, w, h], yaw, pitch);
  ctx.restore();
}

function shadow(ctx: Ctx, x: number, y: number, rx: number, ry: number) {
  ctx.save();
  ctx.fillStyle = "rgb(0 8 24 / 0.22)";
  ctx.filter = "blur(6px)";
  ctx.beginPath();
  ctx.ellipse(x, y, rx, ry, 0, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();
}

function drawSolid(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, [l, w, h]: V3, yaw: number, pitch: number) {
  const grip = isBag(doc) ? structureOf(doc).code : "";
  const handle = grip === "rope" || grip === "flat_handle" ? h * 0.24 : 0;
  // One scale for every angle, so turning does not zoom.
  const across = Math.hypot(l, w);
  const down = (h + 2 * handle) * Math.cos(pitch) + across * Math.sin(Math.abs(pitch));
  const k = Math.min((W * 0.9) / across, (H * 0.86) / down);
  const at = (p: V3): V3 => {
    const [x, y, z] = project(p, yaw, pitch);
    return [W / 2 + x * k, H / 2 + (y + (handle / 2) * Math.cos(pitch)) * k, z];
  };
  const dir = (v: V3) => project(v, yaw, pitch);
  const base = MATERIALS[doc.material].color;
  if (pitch > 0) {
    // The base itself, a little larger and lower.
    const foot = ([[-1, -1], [1, -1], [1, 1], [-1, 1]] as const).map(([x, z]) => at([(x * l * 1.03) / 2, -h / 2, (z * w * 1.03) / 2]));
    ctx.save();
    ctx.fillStyle = "rgb(0 8 24 / 0.22)";
    ctx.filter = "blur(6px)";
    ctx.beginPath();
    for (const [x, y] of foot) ctx.lineTo(x, y + 7);
    ctx.fill();
    ctx.restore();
  }

  const quad = (p: Panel) => {
    const [ox, oy] = at(p.origin);
    const [ux, uy] = dir(p.u);
    const [vx, vy] = dir(p.v);
    ctx.beginPath();
    ctx.moveTo(ox, oy);
    ctx.lineTo(ox + ux * k, oy + uy * k);
    ctx.lineTo(ox + (ux + vx) * k, oy + (uy + vy) * k);
    ctx.lineTo(ox + vx * k, oy + vy * k);
    ctx.closePath();
    return { ox, oy, ux: ux * k, uy: uy * k, vx: vx * k, vy: vy * k };
  };
  const drawHandle = (z: number) => {
    const points = Array.from({ length: 21 }, (_, i): V3 => {
      const t = (i / 20) * 2 - 1;
      return [t * l * 0.2, h / 2 + handle * (1 - Math.abs(t) ** 3.2), z];
    }).map(at);
    ctx.beginPath();
    points.forEach(([x, y], i) => {
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    });
    ctx.lineWidth = Math.max(l * (grip === "rope" ? 0.022 : 0.07) * k, 1.5);
    ctx.lineCap = grip === "rope" ? "round" : "butt";
    ctx.strokeStyle = doc.material === "kraft" ? "#8d6236" : "#c9c5bb";
    ctx.stroke();
  };

  const near = Math.cos(yaw) >= 0 ? w / 2 : -w / 2;
  if (handle > 0) drawHandle(-near);
  for (const panel of panels(l, w, h)) {
    const facing = dir(panel.normal)[2];
    if (facing <= 0.001) continue;
    const q = quad(panel);
    const open = isOpen(doc, panel.side);
    const flat = isSheet(doc);
    const face = open ? undefined : faces.get(flat && panel.side === "top" ? "sheet" : panel.side);
    ctx.fillStyle = base;
    ctx.fill();
    if (face && face.width > 0) {
      ctx.save();
      ctx.clip();
      ctx.transform(q.ux / face.width, q.uy / face.width, q.vx / face.height, q.vy / face.height, q.ox, q.oy);
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(face, 0, 0);
      ctx.restore();
    }
    // The light follows the viewer: the more a panel turns away, the darker.
    quad(panel);
    const shade = panel.side === "top" ? 0 : Math.max(0, 0.3 - facing * 0.38);
    ctx.fillStyle = open ? "rgb(40 20 5 / 0.55)" : `rgb(0 8 24 / ${shade.toFixed(3)})`;
    ctx.fill();
    ctx.strokeStyle = "rgb(0 8 24 / 0.16)";
    ctx.lineWidth = 1;
    ctx.stroke();
    if (doc.product === "shipping_box" && panel.side === "top") {
      const middle = [q.ox + q.vx / 2, q.oy + q.vy / 2] as const;
      ctx.beginPath();
      ctx.moveTo(...middle);
      ctx.lineTo(middle[0] + q.ux, middle[1] + q.uy);
      ctx.strokeStyle = "rgb(0 8 24 / 0.35)";
      ctx.stroke();
    }
  }
  if (grip === "die_cut")
    for (const panel of panels(l, w, h)) {
      if ((panel.side !== "front" && panel.side !== "back") || dir(panel.normal)[2] <= 0.001) continue;
      ctx.save();
      const q = quad(panel);
      ctx.transform(q.ux, q.uy, q.vx, q.vy, q.ox, q.oy);
      ctx.beginPath();
      ctx.ellipse(0.5, 0.1, 0.16, 0.028, 0, 0, Math.PI * 2);
      ctx.fillStyle = "rgb(20 12 4 / 0.72)";
      ctx.fill();
      ctx.restore();
    }
  if (handle > 0) drawHandle(near);
}

function drawCup(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, yaw: number) {
  const { length_mm: top, width_mm: bottom, height_mm: h } = doc.size;
  const tilt = 0.2;
  const widest = Math.max(top, bottom);
  const k = Math.min((W * 0.8) / widest, (H * 0.86) / (h + widest * tilt));
  const [r1, r2, y1, y2] = [(top / 2) * k, (bottom / 2) * k, H / 2 - (h / 2) * k, H / 2 + (h / 2) * k];
  shadow(ctx, W / 2, y2 + r2 * tilt * 0.4, r2 * 1.15, r2 * tilt * 1.5);
  const body = () => {
    ctx.beginPath();
    ctx.ellipse(W / 2, y1, r1, r1 * tilt, 0, Math.PI, 0, true);
    ctx.lineTo(W / 2 + r2, y2);
    ctx.ellipse(W / 2, y2, r2, r2 * tilt, 0, 0, Math.PI);
    ctx.closePath();
  };
  body();
  ctx.fillStyle = MATERIALS[doc.material].color;
  ctx.fill();
  const face = faces.get("wrap");
  if (face && face.width > 1) {
    ctx.save();
    body();
    ctx.clip();
    // The wrap in narrow strips, each bent to its place around the cup.
    const strips = 160;
    const step = Math.PI / strips;
    for (let i = 0; i < strips; i++) {
      const a = -Math.PI / 2 + i * step;
      const u = ((((a - yaw) / (2 * Math.PI) + 0.5) % 1) + 1) % 1;
      const sw = (step / (2 * Math.PI)) * face.width;
      const sx = Math.min(u * face.width, face.width - sw);
      const [x1, x2] = [W / 2 + r1 * Math.sin(a), W / 2 + r1 * Math.sin(a + step)];
      const [c1, c2] = [y1 + r1 * tilt * Math.cos(a), y1 + r1 * tilt * Math.cos(a + step)];
      const [bx, by] = [W / 2 + r2 * Math.sin(a), y2 + r2 * tilt * Math.cos(a)];
      ctx.save();
      ctx.transform((x2 - x1 + 0.8) / sw, (c2 - c1) / sw, (bx - x1) / face.height, (by - c1) / face.height, x1, c1);
      ctx.drawImage(face, sx, 0, sw, face.height, 0, 0, sw, face.height);
      ctx.restore();
    }
    ctx.restore();
  }
  const light = ctx.createLinearGradient(W / 2 - r1, 0, W / 2 + r1, 0);
  light.addColorStop(0, "rgb(0 8 24 / 0.38)");
  light.addColorStop(0.3, "rgb(0 8 24 / 0.04)");
  light.addColorStop(0.62, "rgb(255 255 255 / 0.14)");
  light.addColorStop(1, "rgb(0 8 24 / 0.32)");
  body();
  ctx.fillStyle = light;
  ctx.fill();
  if (structureOf(doc).code === "lid") {
    const [rim, up] = [r1 * 1.05, Math.max(h * 0.07 * k, 4)];
    ctx.beginPath();
    ctx.ellipse(W / 2, y1 - up, rim * 0.92, rim * 0.92 * tilt, 0, Math.PI, 0);
    ctx.lineTo(W / 2 + rim, y1);
    ctx.ellipse(W / 2, y1, rim, rim * tilt, 0, 0, Math.PI);
    ctx.closePath();
    const plastic = ctx.createLinearGradient(W / 2 - rim, 0, W / 2 + rim, 0);
    plastic.addColorStop(0, "#c3c6ca");
    plastic.addColorStop(0.5, "#ffffff");
    plastic.addColorStop(1, "#b7bbc0");
    ctx.fillStyle = plastic;
    ctx.fill();
    ctx.beginPath();
    ctx.ellipse(W / 2, y1 - up, rim * 0.92, rim * 0.92 * tilt, 0, 0, Math.PI * 2);
    ctx.fillStyle = "#f3f4f5";
    ctx.fill();
    ctx.strokeStyle = "rgb(0 8 24 / 0.18)";
    ctx.lineWidth = 1;
    ctx.stroke();
    return;
  }
  ctx.beginPath();
  ctx.ellipse(W / 2, y1, r1, r1 * tilt, 0, 0, Math.PI * 2);
  ctx.fillStyle = "#cfcabf";
  ctx.fill();
  ctx.lineWidth = Math.max(r1 * 0.06, 2);
  ctx.strokeStyle = "#fbfaf7";
  ctx.stroke();
}

function drawPouch(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, yaw: number) {
  const { length_mm: l, height_mm: h } = doc.size;
  const k = Math.min((W * 0.84) / l, (H * 0.88) / h);
  const turn = Math.cos(yaw);
  const w = l * k * Math.max(Math.abs(turn), 0.1);
  const [x, y, hh] = [W / 2 - w / 2, H / 2 - (h * k) / 2, h * k];
  shadow(ctx, W / 2, y + hh, w * 0.52, 8);
  const outline = () => {
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + w, y);
    ctx.bezierCurveTo(x + w * 0.965, y + hh * 0.3, x + w * 0.965, y + hh * 0.7, x + w, y + hh * 0.95);
    ctx.quadraticCurveTo(x + w / 2, y + hh * 1.05, x, y + hh * 0.95);
    ctx.bezierCurveTo(x + w * 0.035, y + hh * 0.7, x + w * 0.035, y + hh * 0.3, x, y);
    ctx.closePath();
  };
  ctx.save();
  outline();
  ctx.clip();
  const face = faces.get(turn >= 0 ? "front" : "back");
  ctx.fillStyle = MATERIALS[doc.material].color;
  ctx.fillRect(x, y, w, hh * 1.05);
  if (face) ctx.drawImage(face, x, y, w, hh * 1.03);
  const shine = ctx.createLinearGradient(x, 0, x + w, 0);
  shine.addColorStop(0, "rgb(0 8 24 / 0.3)");
  shine.addColorStop(0.14, "rgb(255 255 255 / 0.22)");
  shine.addColorStop(0.3, "rgb(255 255 255 / 0)");
  shine.addColorStop(0.82, "rgb(0 8 24 / 0.04)");
  shine.addColorStop(1, "rgb(0 8 24 / 0.34)");
  ctx.fillStyle = shine;
  ctx.fillRect(x, y, w, hh * 1.05);
  ctx.strokeStyle = "rgb(0 8 24 / 0.22)";
  ctx.lineWidth = 1;
  const { code } = structureOf(doc);
  for (const at of code === "zip" ? [0.045, 0.12, 0.128, 0.136] : [0.045, 0.06]) {
    ctx.beginPath();
    ctx.moveTo(x, y + hh * at);
    ctx.lineTo(x + w, y + hh * at);
    ctx.stroke();
  }
  if (code !== "flat") {
    ctx.beginPath();
    ctx.moveTo(x, y + hh * 0.86);
    ctx.quadraticCurveTo(x + w / 2, y + hh * 0.96, x + w, y + hh * 0.86);
    ctx.stroke();
  }
  ctx.restore();
}

// ───────────── the flat view ─────────────

interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
/** The sides laid out as one sheet, in millimetres, with the unprinted flaps. */
export function flatLayout(doc: Doc): { w: number; h: number; sides: (Rect & { side: Side })[]; flaps: Rect[] } {
  const { length_mm: l, width_mm: w, height_mm: h } = doc.size;
  const has = sidesOf(doc);
  if (has.length === 1 && has[0]) {
    const s = sideSize(doc, has[0]);
    return { ...s, sides: [{ side: has[0], x: 0, y: 0, ...s }], flaps: [] };
  }
  if (doc.product === "pouch") {
    if (structureOf(doc).code === "flat")
      return { w: 2 * l, h, sides: [{ side: "front", x: 0, y: 0, w: l, h }, { side: "back", x: l, y: 0, w: l, h }], flaps: [] };
    return {
      w: 2 * l, h: h + w / 2,
      sides: [{ side: "front", x: 0, y: 0, w: l, h }, { side: "back", x: l, y: 0, w: l, h }],
      flaps: [{ x: 0, y: h, w: l, h: w / 2 }, { x: l, y: h, w: l, h: w / 2 }],
    };
  }
  const glue = Math.min(25, w / 2);
  const bag = isBag(doc);
  const above = bag ? Math.min(40, h / 4) : w;
  const below = bag ? w * 0.75 : w;
  const y = above;
  const strip: (Rect & { side: Side })[] = [
    { side: "left", x: 0, y, w, h },
    { side: "front", x: w, y, w: l, h },
    { side: "right", x: w + l, y, w, h },
    { side: "back", x: 2 * w + l, y, w: l, h },
  ];
  const flaps: Rect[] = [{ x: 2 * (w + l), y, w: glue, h }];
  const flap = bag ? 1 : 0.5;
  const without = structureOf(doc).without ?? [];
  if (without.includes("bottom"))
    return { w: 2 * (w + l) + glue, h, sides: strip.map((s) => ({ ...s, y: 0 })), flaps: flaps.map((f) => ({ ...f, y: 0 })) };
  const lidless = without.includes("top");
  for (const s of strip) {
    if (!bag && s.side === "front") continue; // the lid and the base are here
    if (lidless) {
      flaps.push({ x: s.x, y: y + h, w: s.w, h: below * flap });
      continue;
    }
    flaps.push({ x: s.x, y: y - above * flap, w: s.w, h: above * flap }, { x: s.x, y: y + h, w: s.w, h: below * flap });
  }
  if (!bag) {
    if (!lidless) strip.push({ side: "top", x: w, y: 0, w: l, h: w });
    strip.push({ side: "bottom", x: w, y: y + h, w: l, h: w });
  }
  const up = lidless ? above : 0;
  return {
    w: 2 * (w + l) + glue, h: h + above + below - up,
    sides: strip.map((s) => ({ ...s, y: s.y - up })), flaps: flaps.map((f) => ({ ...f, y: f.y - up })),
  };
}

export function drawFlat(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, ink: string): void {
  const flat = flatLayout(doc);
  const k = Math.min((W * 0.94) / flat.w, (H * 0.94) / flat.h);
  ctx.save();
  ctx.translate((W - flat.w * k) / 2, (H - flat.h * k) / 2);
  ctx.lineWidth = Math.max(W / 900, 1);
  ctx.strokeStyle = ink;
  ctx.setLineDash([6, 4]);
  for (const f of flat.flaps) {
    ctx.fillStyle = MATERIALS[doc.material].color;
    ctx.globalAlpha = 0.35;
    ctx.fillRect(f.x * k, f.y * k, f.w * k, f.h * k);
    ctx.globalAlpha = 0.7;
    ctx.strokeRect(f.x * k, f.y * k, f.w * k, f.h * k);
  }
  ctx.globalAlpha = 1;
  ctx.setLineDash([]);
  for (const s of flat.sides) {
    const face = faces.get(s.side);
    if (face) ctx.drawImage(face, s.x * k, s.y * k, s.w * k, s.h * k);
    if (doc.dieline) {
      ctx.save();
      ctx.translate(s.x * k, s.y * k);
      drawDieline(ctx, doc.dieline, k);
      ctx.restore();
      continue;
    }
    ctx.strokeRect(s.x * k, s.y * k, s.w * k, s.h * k);
    const px = Math.max(Math.min(W / 70, (s.w * k) / 7), 7);
    const label = sideName(doc, s.side);
    ctx.font = `600 ${px.toFixed(1)}px "Cairo", sans-serif`;
    ctx.direction = "rtl";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const lw = ctx.measureText(label).width + px;
    const cx = (s.x + s.w / 2) * k;
    const cy = (s.y + s.h) * k - px * 1.1;
    ctx.fillStyle = "rgb(4 13 32 / 0.72)";
    ctx.fillRect(cx - lw / 2, cy - px * 0.8, lw, px * 1.6);
    ctx.fillStyle = "#ffffff";
    ctx.fillText(label, cx, cy);
  }
  ctx.restore();
}

export const CUT_COLOR = "#e0247a";
export const CREASE_COLOR = "#0a8fd6";
/** The factory's lines: cuts solid, folds dashed. `k` is pixels for a millimetre. */
export function drawDieline(ctx: Ctx, dieline: NonNullable<Doc["dieline"]>, k: number): void {
  const pen = Math.max(1.25 / k, 0.35);
  ctx.save();
  ctx.scale(k, k);
  ctx.lineWidth = pen;
  ctx.setLineDash([]);
  ctx.strokeStyle = CUT_COLOR;
  if (dieline.cut) ctx.stroke(new Path2D(dieline.cut));
  ctx.strokeStyle = CREASE_COLOR;
  ctx.setLineDash([pen * 5, pen * 3]);
  if (dieline.crease) ctx.stroke(new Path2D(dieline.crease));
  ctx.restore();
}

import { fontOf } from "./fonts";
import type { Doc, Layer, Pattern, Side, TextLayer } from "./model";
import { MATERIALS, artOf, sideName, sideSize, sidesOf } from "./model";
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

/** The size of a text block, in the same unit as `unit` (the side's shorter edge). */
export function textBox(ctx: Ctx | null, layer: TextLayer, unit: number): { w: number; h: number } {
  const px = layer.size * unit;
  const lines = layer.text.split("\n");
  let w = px * 0.5;
  if (ctx) {
    ctx.save();
    ctx.font = fontOf(layer.font, layer.bold, px);
    for (const line of lines) {
      ctx.letterSpacing = ARABIC.test(line) ? "0px" : `${(layer.spacing * px).toFixed(2)}px`;
      w = Math.max(w, ctx.measureText(line).width);
    }
    ctx.restore();
  } else w = Math.max(w, ...lines.map((l) => l.length * px * 0.5));
  return { w, h: lines.length * px * LINE };
}

export function layerBox(ctx: Ctx | null, layer: Layer, unit: number): { w: number; h: number } {
  return layer.type === "text" ? textBox(ctx, layer, unit) : { w: layer.w * unit, h: layer.h * unit };
}

function drawText(ctx: Ctx, layer: TextLayer, unit: number) {
  const px = layer.size * unit;
  const { w, h } = textBox(ctx, layer, unit);
  ctx.font = fontOf(layer.font, layer.bold, px);
  ctx.fillStyle = layer.color;
  ctx.textBaseline = "middle";
  layer.text.split("\n").forEach((line, i) => {
    const rtl = ARABIC.test(line);
    ctx.direction = rtl ? "rtl" : "ltr";
    ctx.letterSpacing = rtl ? "0px" : `${(layer.spacing * px).toFixed(2)}px`;
    // "start" is the right edge for Arabic and the left edge for English.
    const edge = layer.align === "center" ? 0 : (layer.align === "start") === rtl ? 1 : -1;
    ctx.textAlign = edge === 0 ? "center" : edge === 1 ? "right" : "left";
    ctx.fillText(line, (edge * w) / 2, -h / 2 + (i + 0.5) * px * LINE);
  });
}

function drawLayer(ctx: Ctx, layer: Layer, w: number, h: number, images: Images) {
  const unit = Math.min(w, h);
  ctx.save();
  ctx.translate(layer.x * w, layer.y * h);
  ctx.rotate((layer.rotation * Math.PI) / 180);
  ctx.globalAlpha *= layer.opacity;
  if (layer.type === "text") drawText(ctx, layer, unit);
  else {
    const box = layerBox(ctx, layer, unit);
    if (layer.type === "shape") {
      ctx.translate(-box.w / 2, -box.h / 2);
      ctx.scale(box.w / 100, box.h / 100);
      ctx.fillStyle = layer.color;
      ctx.fill(new Path2D(SHAPES[layer.shape] ?? SHAPES.rect), "evenodd");
    } else {
      const image = images.get(layer.file_id);
      if (image) {
        ctx.imageSmoothingQuality = "high";
        ctx.drawImage(image, -box.w / 2, -box.h / 2, box.w, box.h);
      } else {
        ctx.fillStyle = "rgb(120 130 145 / 0.25)";
        ctx.fillRect(-box.w / 2, -box.h / 2, box.w, box.h);
      }
    }
  }
  ctx.restore();
}

function drawPattern(ctx: Ctx, pattern: Pattern, w: number, h: number) {
  const t = Math.max(pattern.scale * Math.min(w, h), 3);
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
  switch (pattern.kind) {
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

/** One side at the origin, `w` by `h`. */
export function drawSide(ctx: Ctx, doc: Doc, side: Side, w: number, h: number, images: Images): void {
  const art = artOf(doc, side);
  ctx.save();
  ctx.beginPath();
  ctx.rect(0, 0, w, h);
  ctx.clip();
  ctx.fillStyle = art.background ?? MATERIALS[doc.material].color;
  ctx.fillRect(0, 0, w, h);
  if (art.pattern) drawPattern(ctx, art.pattern, w, h);
  for (const layer of art.layers) drawLayer(ctx, layer, w, h, images);
  ctx.restore();
}

export function canvasOf(w: number, h: number): [HTMLCanvasElement, Ctx | null] {
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(w));
  canvas.height = Math.max(1, Math.round(h));
  return [canvas, canvas.getContext("2d")];
}

/** Each side drawn once, at most `px` long, for the model and the flat view. */
export function renderFaces(doc: Doc, images: Images, px: number): Faces {
  return new Map(
    sidesOf(doc).map((side) => {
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

/** The finished packaging in the middle of a `W` by `H` area. */
export function drawModel(ctx: Ctx, W: number, H: number, doc: Doc, faces: Faces, yaw: number, pitch: number): void {
  const { length_mm: l, width_mm: w, height_mm: h } = doc.size;
  ctx.save();
  if (doc.product === "paper_cup") drawCup(ctx, W, H, doc, faces, yaw);
  else if (doc.product === "pouch") drawPouch(ctx, W, H, doc, faces, yaw);
  else if (doc.product === "food_wrap") drawSolid(ctx, W, H, doc, faces, [l, w, 2], yaw, Math.max(pitch, 0.7));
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
  const handle = isBag(doc) ? h * 0.24 : 0;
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
  const [bx, by] = at([0, -h / 2, 0]);
  if (pitch > 0) shadow(ctx, bx, by, (across / 2) * k * 0.98, Math.max((across / 2) * k * Math.sin(pitch), 6));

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
    ctx.lineWidth = Math.max(l * 0.022 * k, 1.5);
    ctx.lineCap = "round";
    ctx.strokeStyle = doc.material === "kraft" ? "#8d6236" : "#c9c5bb";
    ctx.stroke();
  };

  const near = Math.cos(yaw) >= 0 ? w / 2 : -w / 2;
  if (isBag(doc)) drawHandle(-near);
  for (const panel of panels(l, w, h)) {
    const facing = dir(panel.normal)[2];
    if (facing <= 0.001) continue;
    const q = quad(panel);
    const open = isBag(doc) && panel.side === "top";
    const flat = doc.product === "food_wrap";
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
  if (isBag(doc)) drawHandle(near);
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
  for (const at of [0.045, 0.06, 0.12]) {
    ctx.beginPath();
    ctx.moveTo(x, y + hh * at);
    ctx.lineTo(x + w, y + hh * at);
    ctx.stroke();
  }
  ctx.beginPath();
  ctx.moveTo(x, y + hh * 0.86);
  ctx.quadraticCurveTo(x + w / 2, y + hh * 0.96, x + w, y + hh * 0.86);
  ctx.stroke();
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
  for (const s of strip) {
    if (!bag && s.side === "front") continue; // the lid and the base are here
    flaps.push({ x: s.x, y: y - above * flap, w: s.w, h: above * flap }, { x: s.x, y: y + h, w: s.w, h: below * flap });
  }
  if (!bag)
    strip.push({ side: "top", x: w, y: 0, w: l, h: w }, { side: "bottom", x: w, y: y + h, w: l, h: w });
  return { w: 2 * (w + l) + glue, h: h + above + below, sides: strip, flaps };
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

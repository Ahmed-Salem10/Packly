import { CanvasTexture, CircleGeometry, CylinderGeometry, DoubleSide, RepeatWrapping, SRGBColorSpace, TorusGeometry } from "three";
import type { Texture } from "three";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";
import { canvasOf } from "../designs/draw";
import type { Kit, Shape } from "./kit";
import { ease, lathe, over, plastic, scatter, wall } from "./kit";

/** Clear cans with a metal lid, as cafés sell iced drinks in: the drink is what is seen. */
interface Pour {
  /** Colours from the lid down to the foot. */
  stops: [at: number, color: string][];
  /** How far the layers run into each other. */
  swirl: number;
  /** Milk drawn out in threads. */
  milk: number;
  ice: number;
  slice?: [rind: string, flesh: string];
}
const LATTE: Pour = { stops: [[0, "#f3e7d6"], [0.17, "#ecd9c0"], [0.23, "#c4905a"], [0.5, "#a8683a"], [0.75, "#74411f"], [1, "#3a1b0c"]], swirl: 0.3, milk: 0.6, ice: 9 };
const MATCHA: Pour = { stops: [[0, "#9dbb58"], [0.36, "#6f9a35"], [0.45, "#e9e8cf"], [0.56, "#f6d6d2"], [0.66, "#e2617a"], [1, "#c22e50"]], swirl: 0.1, milk: 0.35, ice: 6 };
const ORANGE: Pour = { stops: [[0, "#ffc23d"], [0.4, "#fb9c1c"], [1, "#ee6a10"]], swirl: 0.12, milk: 0, ice: 5, slice: ["#f07a12", "#ffb340"] };
const BERRY: Pour = { stops: [[0, "#f58aa0"], [0.4, "#e2395f"], [1, "#9c1239"]], swirl: 0.16, milk: 0.1, ice: 7, slice: ["#5d9a2c", "#cfe08a"] };

const rgbOf = (hex: string): [number, number, number] => [parseInt(hex.slice(1, 3), 16), parseInt(hex.slice(3, 5), 16), parseInt(hex.slice(5, 7), 16)];
/** Smooth noise between 0 and 1. */
function clouds(seed: number): (x: number, y: number) => number {
  const next = scatter(seed);
  const grid = Array.from({ length: 4096 }, () => next());
  const spot = (x: number, y: number) => grid[((y & 63) << 6) | (x & 63)] ?? 0;
  const one = (x: number, y: number) => {
    const [i, j] = [Math.floor(x), Math.floor(y)];
    const [a, b] = [ease(0, 1, x - i), ease(0, 1, y - j)];
    return (spot(i, j) * (1 - a) + spot(i + 1, j) * a) * (1 - b) + (spot(i, j + 1) * (1 - a) + spot(i + 1, j + 1) * a) * b;
  };
  return (x, y) => one(x, y) * 0.6 + one(x * 2.1 + 9, y * 2.1) * 0.27 + one(x * 4.3, y * 4.3 + 5) * 0.13;
}

/** The drink as it shows through the wall. */
function poured({ stops, swirl, milk, ice, slice }: Pour): Texture {
  const [W, H] = [768, 512];
  const [small, on] = canvasOf(W, H);
  const [canvas, ctx] = canvasOf(W * 2, H * 2);
  if (on && ctx) {
    const [run, thread] = [clouds(11), clouds(29)];
    const ramp = stops.map(([at, color]): [number, [number, number, number]] => [at, rgbOf(color)]);
    const data = on.createImageData(W, H);
    for (let y = 0; y < H; y++)
      for (let x = 0; x < W; x++) {
        const [u, v] = [(x / W) * 9, (y / H) * 6];
        const bend = run(u, v);
        const deep = Math.min(1, Math.max(0, y / H + (run(u * 0.8 + bend * 3, v * 0.7 + bend * 2) - 0.5) * 2 * swirl * ease(0.1, 0.3, y / H)));
        const upper = Math.max(1, ramp.findIndex(([at]) => at >= deep));
        const [[from, a], [to, b]] = [ramp[upper - 1] ?? [0, [0, 0, 0]], ramp[upper] ?? [1, [0, 0, 0]]];
        const k = to > from ? (deep - from) / (to - from) : 0;
        // Threads are thin where the noise crosses its middle.
        const line = Math.abs(thread(u * 0.7 + bend * 4, v * 0.8 + bend * 3) - 0.5);
        const white = milk * (1 - ease(0, 0.12, line)) * ease(0.18, 0.3, y / H) * (1 - 0.6 * ease(0.6, 1, y / H));
        for (let c = 0; c < 3; c++) data.data[(y * W + x) * 4 + c] = ((a[c] ?? 0) * (1 - k) + (b[c] ?? 0) * k) * (1 - white) + ([246, 228, 204][c] ?? 0) * white;
        data.data[(y * W + x) * 4 + 3] = 255;
      }
    on.putImageData(data, 0, 0);
    ctx.drawImage(small, 0, 0, W * 2, H * 2);
    const next = scatter(17);
    // Around the can in turn, so none hides another. The can is about as tall as half its way round.
    const tall = 1.23;
    for (let i = 0; slice && i < 6; i++) {
      const r = 112 + next() * 22;
      ctx.save();
      ctx.translate(((i + 0.5) / 6) * W * 2, H * 2 * (0.3 + 0.52 * ((i * 0.62) % 1)));
      ctx.scale(1, 1 / tall);
      ctx.rotate(next() * 3);
      ctx.globalAlpha = 0.86;
      for (const [k, color] of [[1, slice[0]], [0.9, "#fff1cf"], [0.83, slice[1]]] as const) {
        ctx.fillStyle = color;
        ctx.beginPath();
        ctx.arc(0, 0, r * k, 0, 7);
        ctx.fill();
      }
      ctx.strokeStyle = "rgba(255,246,220,.85)";
      ctx.lineWidth = 7;
      for (let n = 0; n < 9; n++) {
        ctx.rotate((Math.PI * 2) / 9);
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.lineTo(0, r * 0.83);
        ctx.stroke();
      }
      ctx.restore();
    }
    for (let i = 0; i < ice; i++) {
      const s = 92 + next() * 40;
      ctx.save();
      ctx.translate((((i * 0.618) % 1) + next() * 0.04) * W * 2, H * 2 * (0.27 + 0.6 * ((i + 0.4) / ice)));
      ctx.scale(1, 1 / tall);
      ctx.rotate(next() * 1.5);
      const face = ctx.createLinearGradient(-s / 2, -s / 2, s / 2, s / 2);
      face.addColorStop(0, "rgba(255,255,255,.6)");
      face.addColorStop(0.45, "rgba(255,255,255,.12)");
      face.addColorStop(1, "rgba(255,255,255,.36)");
      ctx.fillStyle = face;
      ctx.strokeStyle = "rgba(255,255,255,.5)";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.roundRect(-s / 2, -s / 2, s, s, 20);
      ctx.fill();
      ctx.stroke();
      ctx.strokeStyle = "rgba(255,255,255,.28)";
      ctx.beginPath();
      ctx.moveTo(-s * 0.46, -s * 0.12);
      ctx.lineTo(s * 0.1, s * 0.04);
      ctx.lineTo(s * 0.2, s * 0.46);
      ctx.moveTo(s * 0.1, s * 0.04);
      ctx.lineTo(s * 0.45, -s * 0.36);
      ctx.stroke();
      ctx.restore();
    }
  }
  const made = new CanvasTexture(canvas);
  made.colorSpace = SRGBColorSpace;
  made.anisotropy = 8;
  return made;
}

let drops: Texture | undefined;
/** Cold: the wall is covered in small drops. */
function dew(): Texture {
  if (drops) return drops;
  const [canvas, ctx] = canvasOf(1024, 1024);
  if (ctx) {
    ctx.fillStyle = "#000000";
    ctx.fillRect(0, 0, 1024, 1024);
    const next = scatter(43);
    for (let i = 0; i < 1500; i++) {
      const [x, y, r] = [next() * 1024, next() * 1024, 1 + next() ** 5 * 5];
      const drop = ctx.createRadialGradient(x, y, 0, x, y, r);
      drop.addColorStop(0, "#ffffff");
      drop.addColorStop(0.6, "#bbbbbb");
      drop.addColorStop(1, "rgba(0,0,0,0)");
      ctx.fillStyle = drop;
      ctx.fillRect(x - r, y - r, r * 2, r * 2);
    }
  }
  drops = new CanvasTexture(canvas);
  drops.wrapS = drops.wrapT = RepeatWrapping;
  return drops;
}

function can(pour: Pour): Shape {
  return (kit: Kit, l, _w, h) => {
    const R = l / 2;
    // In at the shoulder and at the foot.
    const radius = (v: number) => R * (1 - 0.19 * ease(0.115, 0.03, v) - 0.24 * Math.max(0, (v - 0.955) / 0.045) ** 2);
    kit.add(wall(h * 0.985, (v) => radius(v) - 0.006, 96, 60), kit.plain("#ffffff", 0.4, { map: poured(pour), clearcoat: 1, clearcoatRoughness: 0.04, bumpMap: dew(), bumpScale: 0.8 }));
    over(kit.add(wall(h * 0.985, radius, 96, 60), plastic(kit, 0.05, 0.03)), 2);
    over(kit.add(wall(h, (v) => radius(v) + 0.004, 96, 60), kit.printed("wrap")), 3);
    const steel = kit.plain("#d3d6da", 0.24, { metalness: 1, side: DoubleSide });
    const top = R * 0.81;
    kit.add(lathe([[top, h - 0.045], [top + 0.012, h - 0.035], [top + 0.02, h - 0.005], [top + 0.012, h + 0.012], [top - 0.004, h + 0.01], [top - 0.014, h - 0.03], [top - 0.03, h - 0.036], [top - 0.045, h - 0.022], [0.001, h - 0.022]]), steel);
    // The mouth pressed into the lid, and the tab over it.
    const mouth = kit.add(new TorusGeometry(top * 0.42, 0.006, 8, 40), steel);
    mouth.rotation.x = Math.PI / 2;
    mouth.scale.set(0.8, 1, 1);
    mouth.position.set(0, h - 0.02, top * 0.36);
    const tab = kit.add(new TorusGeometry(0.048, 0.013, 10, 32), steel);
    tab.rotation.x = Math.PI / 2 - 0.08;
    tab.scale.set(0.85, 1.1, 0.7);
    tab.position.set(0, h - 0.004, -0.085);
    kit.add(new RoundedBoxGeometry(0.075, 0.012, 0.09, 2, 0.005), steel).position.set(0, h - 0.008, 0.005);
    kit.add(new CylinderGeometry(0.014, 0.017, 0.012, 20), steel).position.set(0, h + 0.002, 0);
    const foot = kit.add(new CircleGeometry(R * 0.76, 40), kit.plain("#2a1a12", 0.6));
    foot.rotation.x = -Math.PI / 2;
    foot.position.y = 0.012;
    kit.footprint(true, l * 0.92, l * 0.92);
  };
}
export const CANS = { can_latte: can(LATTE), can_matcha: can(MATCHA), can_orange: can(ORANGE), can_berry: can(BERRY) };

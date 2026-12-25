import type { Doc } from "../designs/model";
import type { PackCode } from "./packs";
import { PACKS } from "./packs";
import type { Model } from "./render";
import { modelOf } from "./render";

export const SPRING = "cubic-bezier(.34,1.56,.64,1)";
export const calm = () => typeof matchMedia !== "function" || matchMedia("(prefers-reduced-motion: reduce)").matches;
/** A one-off movement; nothing at all for people who asked for less of it. */
export function play(el: Element, frames: Keyframe[], options: KeyframeAnimationOptions): Animation | null {
  return calm() || typeof el.animate !== "function" ? null : el.animate(frames, { fill: "backwards", ...options });
}

type Kind = "spin" | "swap" | "pulse";
const MS: Record<Kind, number> = { spin: 850, swap: 620, pulse: 260 };
const smooth = (p: number) => (p < 0.5 ? 4 * p ** 3 : 1 - (2 - 2 * p) ** 3 / 2);
const overshoot = (p: number) => 1 + 2.7 * (p - 1) ** 3 + 1.7 * (p - 1) ** 2;
const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

export function fitCanvas(canvas: HTMLCanvasElement): [CanvasRenderingContext2D, number, number] | null {
  const ratio = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.round(canvas.clientWidth * ratio);
  const h = Math.round(canvas.clientHeight * ratio);
  if (w < 1 || h < 1) return null;
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  const ctx = canvas.getContext("2d");
  return ctx && [ctx, w, h];
}

/**
 * The packaging on its stage. A new look spins in, another product hops in,
 * typing gives a small pulse; it can be dragged and thrown, and swings gently
 * when left alone. Drawing stops while it is out of view.
 */
export class Stage {
  private shown: { code: PackCode; model: Model } | null = null;
  private next: { code: PackCode; model: Model } | null = null;
  private move: { kind: Kind; at: number; adopted: boolean } | null = null;
  private yaw = 0;
  private pitch = 0;
  private speed = 0;
  private restUntil = 0;
  private drawn = 0;
  private frame = 0;
  private seen = true;
  private readonly began = performance.now();
  private readonly canvas: HTMLCanvasElement;
  private readonly stop = new AbortController();
  private readonly watchers: { disconnect: () => void }[] = [];
  private grip: { x: number; y: number; yaw: number; pitch: number; lastX: number; lastAt: number } | null = null;
  /** The gentle swing, which people can switch off. */
  swinging = true;

  constructor(canvas: HTMLCanvasElement) {
    this.canvas = canvas;
    const on = { signal: this.stop.signal };
    canvas.addEventListener("pointerdown", this.hold, on);
    canvas.addEventListener("pointermove", this.drag, on);
    canvas.addEventListener("pointerup", this.release, on);
    canvas.addEventListener("pointercancel", this.release, on);
    if (typeof ResizeObserver !== "undefined") {
      const sizes = new ResizeObserver(() => { if (!this.move) this.paint(); });
      sizes.observe(canvas);
      this.watchers.push(sizes);
    }
    if (typeof IntersectionObserver !== "undefined") {
      const view = new IntersectionObserver((entries) => {
        this.seen = entries.at(-1)?.isIntersecting ?? true;
        if (this.seen) this.run();
      });
      view.observe(canvas);
      this.watchers.push(view);
    }
    this.run();
  }

  destroy(): void {
    this.stop.abort();
    this.watchers.forEach((w) => { w.disconnect(); });
    cancelAnimationFrame(this.frame);
    this.frame = 0;
    this.seen = false;
    this.shown?.model.dispose();
    this.next?.model.dispose();
    this.shown = this.next = null;
  }

  /** `soft` changes keep the packaging where it is. */
  present(doc: Doc, code: PackCode, soft: boolean): void {
    this.next?.model.dispose();
    this.next = { code, model: modelOf(doc, code, 1024) };
    const now = performance.now();
    if (calm() || !this.shown || !this.seen) {
      this.move = null;
      this.adopt();
      this.paint();
      return;
    }
    const kind = soft ? "pulse" : this.shown.code === code ? "spin" : "swap";
    if (soft) {
      // Letters appear at once, unless a move is about to bring them in.
      if (!this.move || this.move.adopted) this.adopt();
      this.move ??= { kind, at: now, adopted: true };
      return;
    }
    // A second tap mid-spin carries on from where the packaging is.
    if (this.move?.kind === "spin" && this.move.adopted) this.yaw += smooth(clamp((now - this.move.at) / MS.spin, 0, 1)) * Math.PI * 2;
    if (this.move?.kind !== kind || this.move.adopted) this.move = { kind, at: now, adopted: false };
  }

  private adopt(): void {
    if (!this.next) return;
    if (this.shown?.code !== this.next.code) {
      [this.yaw, this.pitch] = PACKS[this.next.code].angle;
      this.speed = 0;
    }
    this.shown?.model.dispose();
    this.shown = this.next;
    this.next = null;
  }

  private paint(turn = 0, wide = 1, high = 1, lift = 0): void {
    const fit = this.shown && fitCanvas(this.canvas);
    if (!fit || !this.shown) return;
    const [ctx, w, h] = fit;
    ctx.clearRect(0, 0, w, h);
    if (wide <= 0.02 || high <= 0.02) return;
    ctx.save();
    // Squash and stretch from the base, as if it stands on the ground.
    ctx.translate(w / 2, h * (0.94 + lift));
    ctx.scale(wide, high);
    ctx.translate(-w / 2, -h * 0.94);
    this.shown.model.draw(ctx, w, h, this.yaw + turn, this.pitch);
    ctx.restore();
  }

  private run(): void {
    if (this.frame === 0 && !this.stop.signal.aborted) this.frame = requestAnimationFrame(this.tick);
  }

  private readonly tick = (t: number): void => {
    this.frame = this.seen ? requestAnimationFrame(this.tick) : 0;
    if (this.move) {
      this.act(this.move, t);
      return;
    }
    if (this.grip || !this.shown || calm()) return;
    if (Math.abs(this.speed) > 0.002) {
      this.yaw += this.speed;
      this.speed *= 0.95;
      this.restUntil = t + 1400;
      this.paint();
    } else if (this.swinging && t > this.restUntil && t - this.drawn > 24) {
      // A gentle swing keeps the named side in view.
      this.drawn = t;
      const [yaw, pitch] = PACKS[this.shown.code].angle;
      this.yaw = yaw + Math.atan2(Math.sin(this.yaw - yaw), Math.cos(this.yaw - yaw));
      this.yaw += (yaw + Math.sin((t - this.began) / 1900) * 0.38 - this.yaw) * 0.06;
      this.pitch += (pitch - this.pitch) * 0.06;
      this.paint();
    }
  };

  private act(move: NonNullable<Stage["move"]>, t: number): void {
    const p = clamp((t - move.at) / MS[move.kind], 0, 1);
    const arrive = () => {
      if (!move.adopted) this.adopt();
      move.adopted = true;
    };
    if (move.kind === "spin") {
      if (p > 0.42) arrive();
      this.paint(smooth(p) * Math.PI * 2, 1, 1, -0.05 * Math.sin(p * Math.PI));
    } else if (move.kind === "swap") {
      if (p < 0.28) {
        const q = 1 - (p / 0.28) ** 2;
        this.paint(0, 1 + 0.15 * (1 - q), q);
      } else {
        arrive();
        const k = overshoot((p - 0.28) / 0.72);
        this.paint(0, Math.max(0, 1 + (1 - k) * 0.6), Math.max(0, k));
      }
    } else {
      const k = 0.035 * Math.sin(p * Math.PI);
      this.paint(0, 1 + k, 1 - k);
    }
    if (p === 1) this.move = null;
  }

  private readonly hold = (e: PointerEvent): void => {
    this.grip = { x: e.clientX, y: e.clientY, yaw: this.yaw, pitch: this.pitch, lastX: e.clientX, lastAt: e.timeStamp };
    this.speed = 0;
    this.canvas.setPointerCapture(e.pointerId);
  };
  private readonly drag = (e: PointerEvent): void => {
    const g = this.grip;
    if (!g) return;
    this.speed = 0.6 * this.speed + 0.4 * (((e.clientX - g.lastX) * 0.011) / Math.max(1, e.timeStamp - g.lastAt)) * 16;
    g.lastX = e.clientX;
    g.lastAt = e.timeStamp;
    this.yaw = g.yaw + (e.clientX - g.x) * 0.011;
    this.pitch = clamp(g.pitch + (e.clientY - g.y) * 0.009, 0.04, 1.3);
    if (!this.move) this.paint();
  };
  private readonly release = (e: PointerEvent): void => {
    if (!this.grip) return;
    this.speed = e.timeStamp - this.grip.lastAt > 90 || calm() ? 0 : clamp(this.speed, -0.35, 0.35);
    this.grip = null;
    this.restUntil = performance.now() + 2500;
  };
}

/** The new colour floods the ground from where the finger was. */
export function flood(ground: HTMLElement, color: string, from: { x: number; y: number }): void {
  const r = ground.getBoundingClientRect();
  const x = clamp(from.x - r.left, 0, r.width);
  const y = clamp(from.y - r.top, 0, r.height);
  const far = Math.hypot(Math.max(x, r.width - x), Math.max(y, r.height - y));
  const wave = document.createElement("div");
  wave.className = "absolute inset-0 -z-10";
  wave.style.backgroundColor = color;
  const spread = play(wave, [{ clipPath: `circle(0px at ${x}px ${y}px)` }, { clipPath: `circle(${far}px at ${x}px ${y}px)` }], { duration: 700, easing: "cubic-bezier(.3,0,.1,1)", fill: "forwards" });
  if (!spread) {
    ground.style.backgroundColor = color;
    return;
  }
  ground.prepend(wave);
  const settle = () => {
    // A later wave may already be on top; it settles after this one.
    ground.style.backgroundColor = color;
    wave.remove();
  };
  spread.finished.then(settle, settle);
}

/** Paper in the brand's colours, once, over the page. */
export function confetti(colors: string[]): void {
  const canvas = document.createElement("canvas");
  const ctx = calm() ? null : canvas.getContext("2d");
  if (!ctx) return;
  canvas.className = "pointer-events-none fixed inset-0 z-50 size-full";
  canvas.setAttribute("aria-hidden", "true");
  document.body.append(canvas);
  const w = (canvas.width = window.innerWidth);
  const h = (canvas.height = window.innerHeight);
  const bits = Array.from({ length: 110 }, (_, i) => ({
    vx: (Math.random() - 0.5) * w * 1.3, vy: -h * (0.5 + Math.random() * 0.9), size: 6 + Math.random() * 9, angle: Math.random() * 6, color: colors[i % colors.length] ?? "", round: i % 3 === 0,
  }));
  const start = performance.now();
  const draw = (t: number) => {
    const d = Math.max(0, (t - start) / 1000);
    if (d > 2.2) {
      canvas.remove();
      return;
    }
    ctx.clearRect(0, 0, w, h);
    ctx.globalAlpha = Math.min(1, (2.2 - d) * 2);
    for (const b of bits) {
      ctx.save();
      ctx.translate(w / 2 + b.vx * d * (1 - d * 0.18), h * 0.55 + b.vy * d + h * 0.85 * d * d);
      ctx.rotate(b.angle + d * 7);
      ctx.scale(1, Math.cos(b.angle + d * 9));
      ctx.fillStyle = b.color;
      ctx.beginPath();
      if (b.round) ctx.arc(0, 0, b.size / 2, 0, 7);
      else ctx.rect(-b.size / 2, -b.size / 4, b.size, b.size / 2);
      ctx.fill();
      ctx.restore();
    }
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
}

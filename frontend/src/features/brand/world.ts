import type { CSSProperties } from "react";
import { contrast, luminance } from "../designs/model";

/** The colour a page takes from a brand: its wall, and the panel beside it. */
export interface World {
  wall: string;
  /** The giant name on the wall. */
  name: string;
  /** Words that must be read on the wall. */
  onWall: string;
  panel: string;
  text: string;
  act: string;
  onAct: string;
}
/** Paper left as it was made, its fibres in plain sight. */
const RAW = new Set(["#bd9c77", "#a58260", "#ebe2d2", "#c6bfb2", "#d2be9a", "#c5c7b5", "#7a7b64", "#ae806b", "#c8aca0", "#5b493e"]);
export const isRaw = (base: string) => RAW.has(base);
export type Mood = "light" | "deep" | "night";

/** Between two colours. */
export function mix(a: string, b: string, k: number): string {
  return `#${[1, 3, 5].map((i) => Math.round(parseInt(a.slice(i, i + 2), 16) * (1 - k) + parseInt(b.slice(i, i + 2), 16) * k).toString(16).padStart(2, "0")).join("")}`;
}
/** `color`, moved towards black or white only as far as `on` needs. */
export function readable(color: string, on: string, ratio: number): string {
  const end = contrast("#ffffff", on) > contrast("#000000", on) ? "#ffffff" : "#000000";
  let made = color;
  for (let k = 0.1; contrast(made, on) < ratio && k <= 1.01; k += 0.1) made = mix(color, end, Math.min(1, k));
  return made;
}

export function worldOf({ base, ink, accent, stage: wall, mood }: { base: string; ink: string; accent: string; stage: string; mood: Mood }): World {
  const all = [base, ink, accent].sort((a, b) => luminance(a) - luminance(b)) as [string, string, string];
  const [dark, , light] = all;
  const name = contrast(light, wall) > contrast(dark, wall) ? light : dark;
  const panel = mood === "light" ? mix(light, "#ffffff", 0.35) : mood === "deep" ? dark : mix(dark, "#000000", 0.45);
  const text = readable(mood === "light" ? dark : light, panel, 9);
  const act = mood === "deep" && contrast(wall, panel) > 3 ? wall : mood === "night" ? light : text;
  return { wall, name, onWall: readable(name, wall, 4.6), panel, text, act, onAct: readable(contrast(dark, act) > contrast(light, act) ? dark : light, act, 5) };
}

/** The app's own colour names, worn in this brand's colours. */
export function dressed({ onWall, panel, text, act, onAct }: World): CSSProperties {
  const tone = (k: number) => mix(panel, text, k);
  return {
    "--on-wall": onWall,
    "--color-surface-lowest": panel,
    "--color-surface-low": tone(0.07),
    "--color-surface-container": tone(0.13),
    "--color-on-surface": text,
    "--color-on-surface-variant": readable(tone(0.78), tone(0.13), 4.8),
    "--color-navy": text,
    "--color-outline": tone(0.6),
    "--color-outline-variant": tone(0.24),
    "--color-primary": act,
    "--color-primary-hover": act,
    "--color-on-primary": onAct,
    "--color-error": readable("#d92626", panel, 4.8),
  } as CSSProperties;
}

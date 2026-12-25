import { beforeEach, describe, expect, it, vi } from "vitest";
import { contrast, sidesOf } from "../designs/model";
import type { Brand } from "./draft";
import { brandSchema, dropBrand, keepBrand, readBrand } from "./draft";
import { iconOf } from "./icons";
import { mergeKit } from "./save";
import { GROUPS, PACKS, SELLS } from "./packs";
import type { PackCode } from "./packs";
import { placesOf, setOf } from "./set";
import { dressed, worldOf } from "./world";
import { START, STYLES, choiceOf, lookOf, packaging, surprise } from "./starter";
import { dropAllDrafts } from "../designs/recovery";

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

describe("the looks", () => {
  it("are designs the server accepts, for every style, mark, layout and pack", () => {
    for (const style of Object.keys(STYLES) as Brand["style"][])
      for (const round of [0, 1, 2])
        for (const i of [0, 1, 2, 3])
          for (const pack of Object.keys(PACKS) as PackCode[]) {
            const doc = packaging(lookOf({ ...START, name: "وهج", style, sells: (Object.keys(SELLS) as Brand["sells"][])[i] ?? "coffee" }, choiceOf(i, round, { style, first: 0 })), pack);
            expect(Object.keys(doc.sides).sort()).toEqual(sidesOf(doc).sort());
            for (const art of Object.values(doc.sides)) {
              expect(art.background).toMatch(/^#[0-9a-f]{6}$/);
              for (const l of art.layers) {
                expect(l.x).toBeGreaterThanOrEqual(-1);
                expect(l.y).toBeLessThanOrEqual(2);
                if (l.type === "path") expect(l.d).toMatch(/^M[MLCQZ0-9 .,-]*$/);
                if (l.type === "text") expect(l.text).not.toBe("");
              }
            }
          }
  });
  it("write the name in letters of its own script", () => {
    expect(STYLES.retro.arabic).toContain(lookOf({ ...START, name: "وهج" }).face);
    expect(STYLES.retro.latin).toContain(lookOf({ ...START, name: "Glow" }).face);
    expect(lookOf({ ...START, name: "  " }).name).toBe("براندك");
  });
  it("have a drawing for everything people sell", () => {
    const codes = Object.keys(SELLS) as Brand["sells"][];
    for (const sells of codes) expect(iconOf(sells)).toMatch(/^M[MLCQZ0-9 .,-]{20,}$/);
    // Each can be found in exactly one group.
    expect(GROUPS.flatMap(([, all]) => all).sort()).toEqual(codes.sort());
  });
});

describe("the colours", () => {
  const styles = Object.keys(STYLES) as Brand["style"][];
  it("are ten different, named, readable sets in every style", () => {
    for (const style of styles) {
      const { colors } = STYLES[style];
      expect(colors).toHaveLength(10);
      expect(new Set(colors.map((c) => c[4])).size).toBe(10);
      expect(new Set(colors.map((c) => c.slice(0, 3).join())).size).toBe(10);
      for (const [base, ink, , , name] of colors) expect(contrast(base, ink), `${style}: ${name}`).toBeGreaterThanOrEqual(3);
    }
  });
  it("start from the picked one, and another round brings others", () => {
    const from = (round: number) => [0, 1, 2, 3].map((i) => choiceOf(i, round, { style: "cute", first: 7 }).color);
    expect(from(0)).toEqual([7, 8, 9, 0]);
    expect(from(1)).toEqual([1, 2, 3, 4]);
  });
  it("surprise with another style the device can keep", () => {
    for (const random of [() => 0, () => 0.5, () => 0.999]) {
      const made = { ...START, ...surprise(START, random) };
      expect(made.style).not.toBe(START.style);
      expect(brandSchema.safeParse(made).success).toBe(true);
    }
  });
});

describe("the brand kept on the device", () => {
  it("comes back, and goes with the design drafts on sign-out", () => {
    const brand: Brand = { ...START, name: "وهج", quantity: 300 };
    keepBrand(brand);
    expect(readBrand()).toEqual(brand);
    dropAllDrafts();
    expect(readBrand()).toBeNull();
  });
  it("is ignored when it is broken or two weeks old", () => {
    keepBrand(START);
    vi.spyOn(Date, "now").mockReturnValue(Date.now() + 15 * 86_400_000);
    expect(readBrand()).toBeNull();
    vi.restoreAllMocks();
    localStorage.setItem("packly:design-draft:brand-starter", '{"at":9e15,"brand":{"style":"x"}}');
    expect(readBrand()).toBeNull();
    dropBrand();
    expect(brandSchema.safeParse(START).success).toBe(true);
  });
});

describe("the brand kit", () => {
  const look = lookOf({ ...START, name: "وهج" });
  it("gets the colours, the font and the logo", () => {
    const kit = mergeKit({ colors: [], logos: [] }, look, "f1");
    expect(kit.colors.map((c) => c.color)).toEqual([look.base, look.accent, look.ink]);
    expect(kit).toMatchObject({ heading_font: look.face, logos: [{ name: "وهج", file_id: "f1" }] });
    expect(mergeKit(kit, look, "f1")).toEqual(kit);
  });
  it("keeps what the team chose, within its limits", () => {
    const colors = Array.from({ length: 24 }, (_, i) => ({ name: "", color: `#0000${String(i + 10)}` }));
    const logos = Array.from({ length: 12 }, (_, i) => ({ name: "l", file_id: String(i) }));
    expect(mergeKit({ colors, logos, heading_font: "amiri" }, look, "f1")).toEqual({ colors, logos, heading_font: "amiri" });
  });
});

describe("the page in a brand's colours", () => {
  it("stays readable in every colour set", () => {
    for (const style of Object.keys(STYLES) as Brand["style"][]) {
      STYLES[style].colors.forEach((_, color) => {
        const world = worldOf(lookOf({ ...START, name: "وهج", style, color }));
        const css = dressed(world) as Record<string, string>;
        const pairs: [string, string, number][] = [
          [world.text, world.panel, 7], [world.onAct, world.act, 4.5], [world.onWall, world.wall, 4.5],
          [world.text, css["--color-surface-container"] ?? "", 4.5], [css["--color-on-surface-variant"] ?? "", world.panel, 4.5], [css["--color-error"] ?? "", world.panel, 4.5],
        ];
        for (const [a, b, least] of pairs) expect(contrast(a, b), `${style} ${color}: ${a} on ${b}`).toBeGreaterThanOrEqual(least);
      });
    }
  });

  it("stands a full set on the stage for every trade", () => {
    for (const sells of Object.keys(SELLS) as Brand["sells"][]) {
      const set = setOf(sells);
      expect(new Set(set).size).toBe(set.length);
      expect(set.length).toBeGreaterThan(1);
      for (const [w, h] of [[1000, 900], [390, 340]] as const) {
        for (const p of placesOf(set, w, h)) {
          expect(p.y + p.h).toBeLessThanOrEqual(h * 1.03);
          expect(p.x + p.w / 2).toBeGreaterThan(0);
          expect(p.x + p.w / 2).toBeLessThan(w);
        }
      }
    }
  });
});

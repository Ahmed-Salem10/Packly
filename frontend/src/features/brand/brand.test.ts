import { beforeEach, describe, expect, it, vi } from "vitest";
import { contrast, sidesOf } from "../designs/model";
import { ARTS, WAYS } from "./arts";
import type { Brand } from "./draft";
import { brandSchema, dropBrand, keepBrand, readBrand } from "./draft";
import { iconOf } from "./icons";
import { mergeKit } from "./save";
import { GROUPS, PACKS, SELLS } from "./packs";
import type { PackCode } from "./packs";
import { arrange } from "./photo";
import { SCENES, castOf, placesFor, sceneOf } from "./scenes";
import { placesOf, setOf } from "./set";
import { isRaw, dressed, worldOf } from "./world";
import { MARKS, START, STYLES, choiceOf, lookOf, packaging, surprise } from "./starter";
import { dropAllDrafts } from "../designs/recovery";

beforeEach(() => {
  localStorage.clear();
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
});

describe("the looks", () => {
  it("shows the fibres of every natural paper, and of no other", () => {
    for (const [style, { colors }] of Object.entries(STYLES)) for (const [base, , , , name] of colors) expect(isRaw(base), name).toBe(style === "natural");
  });
  it("are designs the server accepts, for every style, mark, layout and pack", () => {
    for (const style of Object.keys(STYLES) as Brand["style"][])
      for (const round of [0, 1, 2])
        for (const i of [0, 1, 2, 3])
          for (const pack of Object.keys(PACKS) as PackCode[]) {
            // The printed art has a test of its own.
            const doc = packaging(lookOf({ ...START, name: "وهج", style, sells: (Object.keys(SELLS) as Brand["sells"][])[i] ?? "coffee" }, { ...choiceOf(i, round, { style, first: 0 }), art: "plain" }), pack);
            expect(Object.keys(doc.sides).sort()).toEqual(sidesOf(doc).sort());
            for (const art of Object.values(doc.sides)) {
              expect(art.background).toMatch(/^#[0-9a-f]{6}$/);
              // One look at all layers: there are tens of thousands of them.
              expect(art.layers.filter((l) => l.x < -1 || l.y > 2 || (l.type === "path" && !/^M[MLCQZ0-9 .,-]*$/.test(l.d)) || (l.type === "text" && l.text === ""))).toEqual([]);
            }
          }
  }, 20_000);
  it("write the name in letters of its own script", () => {
    expect(STYLES[START.style].arabic).toContain(lookOf({ ...START, name: "وهج" }).face);
    expect(STYLES[START.style].latin).toContain(lookOf({ ...START, name: "Glow" }).face);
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
  it("comes back from before there were places to put it", () => {
    const { scene, ...old } = { ...START, name: "وهج" };
    expect(scene).toBeNull();
    localStorage.setItem("packly:design-draft:brand-starter", JSON.stringify({ at: Date.now(), brand: old }));
    expect(readBrand()).toEqual({ ...START, name: "وهج" });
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

describe("the places", () => {
  const trades = Object.keys(SELLS) as Brand["sells"][];
  it("give every trade its own ones first, and leave none out", () => {
    for (const sells of trades) {
      const all = placesFor(sells);
      expect(["studio", "wall", ...all].sort()).toEqual(Object.keys(SCENES).sort());
      expect(sceneOf({ scene: null })).toBe("studio");
    }
  });
  it("stand every trade's packs apart from each other", () => {
    for (const sells of trades) {
      const cast = castOf(sells);
      expect(cast.length).toBeGreaterThan(2);
      const spots = arrange(cast.map((code, i) => ({ code, w: 1 + i * 0.2, d: 1, h: 1 + (i % 3) })));
      expect(spots.map((s) => s.code).sort()).toEqual([...cast].sort());
      for (const a of spots) for (const b of spots) if (a !== b) expect(Math.abs(a.x - b.x) + Math.abs(a.z - b.z)).toBeGreaterThan(0.5);
    }
  });
});

describe("the printed art", () => {
  const all = ARTS.flatMap((art) => [0, 1, 2, 3].map((twist) => ({ art, twist })));
  it.each([0, 1, 2, 3])("is within what the server stores, on every pack (version %i)", (version) => {
    const heavy: string[] = [];
    for (const pack of Object.keys(PACKS) as PackCode[])
      for (const [i, way] of all.entries()) {
        if (way.twist !== version) continue;
        const style = (Object.keys(STYLES) as Brand["style"][])[i % 6] ?? "bold";
        const doc = packaging({ ...lookOf({ ...START, name: "وهج", style, sells: "coffee", mark: MARKS[i % MARKS.length]?.[0] ?? "word" }), ...way }, pack);
        expect(Object.keys(doc.sides).sort()).toEqual(sidesOf(doc).sort());
        let outlines = 0;
        for (const { layers } of Object.values(doc.sides)) {
          if (layers.length > 200) heavy.push(`${pack} ${way.art} ${way.twist}: ${layers.length} layers`);
          for (const l of layers) {
            if (l.type === "image" || l.x < -1 || l.x > 2 || l.y < -1 || l.y > 2) throw new Error(`${pack} ${way.art} ${way.twist}: misplaced`);
            if (l.type === "path") {
              outlines += l.d.length;
              if (!/^M[MLCQZ0-9 .,-]*$/.test(l.d) || l.d.length > 60_000) throw new Error(`${pack} ${way.art} ${way.twist}: outline`);
              if (l.stroke && l.stroke.width > 0.3) throw new Error("line");
            }
            if (l.type !== "text" && (l.w <= 0 || l.w > 6 || l.h <= 0 || l.h > 6)) throw new Error(`${pack} ${way.art} ${way.twist}: ${l.w} by ${l.h}`);
          }
        }
        if (outlines > 400_000) heavy.push(`${pack} ${way.art} ${way.twist}: ${outlines}`);
      }
    // Two thirds of what the server takes, so there is room to go on drawing in Studio.
    expect(heavy).toEqual([]);
  }, 60_000);
  it("comes first, in four different kinds, and plain stays a choice", () => {
    for (const style of Object.keys(STYLES) as Brand["style"][]) {
      const arts = [0, 1, 2, 3].map((i) => choiceOf(i, 0, { style, first: 0 }).art);
      expect(new Set(arts).size).toBe(4);
      expect(arts).not.toContain("plain");
      for (const way of Object.keys(WAYS) as Brand["way"][])
        for (const i of [0, 1, 2, 3]) if (way !== "mix") expect(WAYS[way][1]).toContain(choiceOf(i, 0, { style, first: 0, way }).art);
    }
    expect(Object.values(WAYS).flatMap(([, arts]) => arts).sort()).toEqual([...ARTS, "plain"].sort());
  });
  it("leaves a brand kept before it as it was", () => {
    const { art, twist, way, ...old } = { ...START, name: "وهج" };
    expect([art, twist, way]).toEqual(["sprig", 0, "mix"]);
    localStorage.setItem("packly:design-draft:brand-starter", JSON.stringify({ at: Date.now(), brand: old }));
    expect(readBrand()).toMatchObject({ art: "plain", twist: 0, way: "mix" });
  });
});
describe("clear cans", () => {
  it("wear the name in white, within what is seen of them at once", () => {
    for (const code of ["can_latte", "can_matcha", "can_orange", "can_berry"] as const) {
      const { size, sides } = packaging(lookOf({ ...START, name: "رشفة" }), code);
      const words = sides.wrap?.layers.filter((l) => l.type === "text") ?? [];
      expect(words.length).toBeGreaterThan(0);
      for (const l of words) expect(l.color).toBe("#ffffff");
      expect(size.length_mm).toBeLessThan(70);
    }
    expect(SELLS.coffee.packs).toContain("can_latte");
    expect(SELLS.juice.packs).toContain("can_orange");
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

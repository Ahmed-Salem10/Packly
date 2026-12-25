import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Autosaver } from "./autosave";
import type { Sheet } from "./layers";
import { align, distribute, flip, frameOf, group, pasted, reorder, scaleAround, snap, turnAround, withGroups } from "./layers";
import type { Layer } from "./model";
import { applySaved, artOf, finishesOf, inkOn, newDoc, shapeLayer, sidesOf, sourceIds, imageLayer, textLayer, withSide } from "./model";
import { boundsOf, parsePath, pathText } from "./paths";
import { namesScript } from "./pdf";
import { preflight } from "./preflight";
import { dropAllDrafts, keepDraft, readDraft } from "./recovery";
import { SvgError, dielineOf, lineKinds, readSvg, svgLayers } from "./svgImport";

beforeEach(() => { vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null); });
afterEach(() => { vi.useRealTimers(); });

const svg = (body: string, attrs = 'viewBox="0 0 100 100"') => `<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" ${attrs}>${body}</svg>`;

describe("SVG import", () => {
  it("reads shapes, inherited colours and transforms as plain numbers", () => {
    const { parts } = readSvg(svg('<g fill="#f00" transform="translate(10 20)"><rect width="10" height="5"/><circle cx="5" cy="5" r="5" style="fill:rgb(0,0,255)"/></g>'));
    expect(parts.map((p) => p.fill)).toEqual(["#ff0000", "#0000ff"]);
    expect(boundsOf(parts[0]?.segs ?? [])).toMatchObject({ l: 10, t: 20, r: 20, b: 25 });
  });

  it("lets no script, link, handler or outside file through", () => {
    const drawing = readSvg(svg(`
      <script>alert(1)</script><style>@import url(https://evil.example/x.css);</style>
      <a xlink:href="javascript:alert(1)"><rect width="10" height="10" onclick="alert(1)" fill="url(https://evil.example/#a)"/></a>
      <foreignObject><iframe xmlns="http://www.w3.org/1999/xhtml" src="https://evil.example"/></foreignObject>
      <image href="https://evil.example/x.png" width="10" height="10"/><use href="https://evil.example/x.svg#a"/>`));
    const layers = svgLayers(drawing, { w: 100, h: 100 }, '"><script>', 50);
    const text = JSON.stringify(layers.map((l) => ({ ...l, name: "" })));
    expect(text).not.toMatch(/evil|script|alert|http|url\(/i);
    expect(drawing.skipped.length).toBeGreaterThan(0);
    for (const l of layers) if (l.type === "path") expect(l.d).toMatch(/^[MLCZ\d\s.,-]+$/);
  });

  it("refuses endless references and files that are not SVG", () => {
    expect(() => readSvg("<html></html>")).toThrow(SvgError);
    const loop = svg('<g id="a"><use href="#a"/><rect width="5" height="5"/></g>');
    expect(readSvg(loop).parts.length).toBeLessThan(50);
  });

  it("measures a factory's drawing in millimetres and keeps cuts and folds apart", () => {
    const drawing = readSvg(svg('<path d="M10 10H90V60H10Z" stroke="#f00" fill="none"/><path d="M50 10V60" stroke="#00f" stroke-dasharray="3" fill="none"/>', 'viewBox="0 0 100 100" width="300mm" height="300mm"'));
    expect(drawing.mm?.w).toBeCloseTo(300);
    const kinds = lineKinds(drawing);
    expect(kinds.map((k) => k.guess)).toEqual(["cut", "crease"]);
    const made = dielineOf(kinds, {}, drawing, 300);
    expect([made.w, made.h]).toEqual([240, 150]);
    expect(boundsOf(parsePath(made.crease)).l).toBeCloseTo(120);
    expect(() => dielineOf(kinds, Object.fromEntries(kinds.map((k) => [k.key, "ignore" as const])), drawing, 300)).toThrow(SvgError);
  });

  it("writes a path that reads back the same", () => {
    const d = "M10 10h20v20a10 10 0 0 1-10 10q-5 0-10-5z";
    const once = pathText(parsePath(d));
    expect(pathText(parsePath(once))).toBe(once);
  });
});

describe("arranging layers", () => {
  const sheet: Sheet = { w: 200, h: 100, ctx: null };
  const box = (x: number, y: number, w = 0.2, id = `${String(x)}-${String(y)}`): Layer => ({ ...shapeLayer("rect"), id, x, y, w, h: w });
  const all = (layers: Layer[]) => new Set(layers.map((l) => l.id));

  it("aligns edges and spreads evenly", () => {
    const layers = [box(0.2, 0.2), box(0.5, 0.5, 0.4), box(0.9, 0.8)];
    expect(align(sheet, layers, all(layers), "left").map((l) => Math.round(frameOf(sheet, l).l))).toEqual([30, 30, 30]);
    const spread = distribute(sheet, layers, all(layers), "x").map((l) => frameOf(sheet, l));
    expect((spread[1]?.l ?? 0) - (spread[0]?.r ?? 0)).toBeCloseTo((spread[2]?.l ?? 0) - (spread[1]?.r ?? 0));
  });

  it("scales, turns and flips a group around its middle", () => {
    const layers = [box(0.25, 0.5), box(0.75, 0.5)];
    const big = scaleAround(sheet, layers, all(layers), 1.5, { x: 100, y: 50 });
    expect(big.map((l) => l.x)).toEqual([0.125, 0.875]);
    const turned = turnAround(sheet, layers, all(layers), 90, { x: 100, y: 50 });
    expect(turned[0]?.x).toBeCloseTo(0.5);
    expect(turned[0]?.y).toBeCloseTo(0);
    expect(turned[0]?.rotation).toBe(90);
    expect(flip(sheet, layers, all(layers), "x").map((l) => l.x)).toEqual([0.75, 0.25]);
  });

  it("leaves locked layers alone, and groups act and copy together", () => {
    const [a, b, c]: [Layer, Layer, Layer] = [box(0.1, 0.1), { ...box(0.5, 0.5), locked: true }, box(0.9, 0.9)];
    const layers = [a, b, c];
    expect(align(sheet, layers, all(layers), "top")[1]).toEqual(b);
    const grouped = group(layers, new Set([a.id, c.id]));
    expect(withGroups(grouped, [a.id])).toHaveLength(2);
    const copies = pasted(grouped.filter((l) => l.group));
    expect(copies[0]?.group).toBe(copies[1]?.group);
    expect(copies[0]?.group).not.toBe(grouped[0]?.group);
    expect(reorder(layers, new Set([a.id]), "front").at(-1)?.id).toBe(a.id);
  });

  it("snaps to the nearest line only", () => {
    const to = snap({ l: 48, t: 10, r: 68, b: 30 }, { x: [50, 100], y: [100] }, 4);
    expect(to.dx).toBe(2);
    expect(to.dy).toBe(0);
    expect(to.guides.x).toContain(50);
  });
});

describe("design rules", () => {
  it("finds what blocks sending and what needs a look", () => {
    expect(preflight(newDoc("product_box"), new Map()).find((f) => f.code === "blank")?.level).toBe("stop");
    const doc = withSide(newDoc("product_box"), "front", {
      background: "#ffffff",
      layers: [textLayer("باهت", { color: "#fefefe", y: 0.2 }), textLayer("صغير", { size: 0.005 }), imageLayer("gone", 10, 10), { ...shapeLayer("rect"), hidden: true }],
    });
    const found = preflight(doc, new Map(), new Set(["gone"]));
    for (const code of ["small_text", "contrast", "missing_image", "hidden", "no_margins", "schematic"]) expect(found.map((f) => f.code)).toContain(code);
    expect(found[0]?.level).toBe("stop");
    expect(found.map((f) => f.text).join()).not.toMatch(/جاهز للطباعة/);
  });

  it("writes new text in a colour that can be read", () => {
    expect(inkOn(withSide(newDoc("pouch"), "front", { background: "#0b2545" }), "front")).toBe("#ffffff");
    expect(inkOn(withSide(newDoc("pouch"), "front", { background: "#ffffff" }), "front")).toBe("#10253f");
  });

  it("drops the sides a structure does not have, and carries a template to another product", () => {
    expect(sidesOf({ ...newDoc("product_box"), structure: "sleeve" })).not.toContain("top");
    const template = withSide(newDoc("product_box"), "front", { background: "#112233", layers: [{ ...textLayer("أ"), finish: "foil_gold" }] });
    const pouch = applySaved(newDoc("pouch"), template);
    expect(pouch.product).toBe("pouch");
    expect(artOf(pouch, "front").background).toBe("#112233");
    expect(finishesOf(pouch)).toEqual(["foil_gold"]);
    expect(artOf(pouch, "front").layers[0]?.id).not.toBe(artOf(template, "front").layers[0]?.id);
  });

  it("lists the original PDFs once", () => {
    const image = { ...imageLayer("f", 10, 10), source_file_id: "pdf", source_page: 1 };
    expect(sourceIds(withSide(newDoc("pouch"), "front", { layers: [image, { ...image, id: "2" }] }))).toEqual(["pdf"]);
  });

  it("sees the names the server refuses inside picture data", () => {
    const bytes = (s: string) => new TextEncoder().encode(s);
    expect([namesScript(bytes("ab/JSx")), namesScript(bytes("ab/XFAx")), namesScript(bytes("ab/XObject"))]).toEqual([true, true, false]);
  });
});

describe("saving and recovery", () => {
  it("tries again by itself, less often each time, and stops when told", async () => {
    vi.useFakeTimers();
    let fail = true;
    const save = vi.fn((_v: string, version: number) => (fail ? Promise.reject(new Error("offline")) : Promise.resolve(version + 1)));
    const saver = new Autosaver<string>("a", 1, save, () => false, () => undefined, 10);
    saver.change("b");
    await vi.advanceTimersByTimeAsync(20);
    expect(save).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(4_100);
    expect(save).toHaveBeenCalledTimes(2);
    await vi.advanceTimersByTimeAsync(4_100);
    expect(save).toHaveBeenCalledTimes(2);
    fail = false;
    await vi.advanceTimersByTimeAsync(4_100);
    expect(save).toHaveBeenCalledTimes(3);
    expect([saver.dirty, saver.base]).toEqual([false, 2]);
    saver.stop();
    saver.change("c");
    await vi.advanceTimersByTimeAsync(1_000);
    expect(save).toHaveBeenCalledTimes(3);
  });

  it("keeps a draft on this device for two weeks, until sign-out", () => {
    const draft = { version: 1, at: Date.now(), name: "أ", document: newDoc("pouch") };
    keepDraft("x", draft);
    expect(readDraft("x")).toEqual(draft);
    keepDraft("old", { ...draft, at: Date.now() - 15 * 86_400_000 });
    expect(readDraft("old")).toBeNull();
    localStorage.setItem("packly:design-draft:bad", "{");
    expect(readDraft("bad")).toBeNull();
    localStorage.setItem("other", "1");
    dropAllDrafts();
    expect(readDraft("x")).toBeNull();
    expect(localStorage.getItem("other")).toBe("1");
  });
});

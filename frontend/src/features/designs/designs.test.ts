import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Autosaver } from "./autosave";
import { flatLayout, project } from "./draw";
import { readAsk, readHandoff } from "./handoff";
import {
  PALETTES, PRODUCTS, PRODUCT_CODES, SHAPE_NAMES, TEMPLATES, applyTemplate, artOf, colorsOf, copyToAll, imageIds, imageLayer,
  moveLayer, newDoc, shapeLayer, sideSize, sidesOf, starter, textLayer, withLayer, withSide,
} from "./model";
import { buildPdf, namesScript } from "./pdf";
import { SHAPES } from "./shapes";

const HEX = /^#[0-9a-f]{6}$/;

describe("design documents", () => {
  it("starts every product within what the server accepts", () => {
    for (const product of PRODUCT_CODES)
      for (const template of TEMPLATES)
        for (const palette of PALETTES) {
          const doc = applyTemplate(newDoc(product), template, palette, "متجر الورد");
          for (const mm of Object.values(doc.size)) expect(Number.isInteger(mm) && mm >= 10 && mm <= 2000).toBe(true);
          expect(Object.keys(doc.sides)).toEqual(sidesOf(doc));
          for (const color of colorsOf(doc)) expect(color).toMatch(HEX);
          for (const art of Object.values(doc.sides)) {
            if (art.pattern) expect(art.pattern.kind).toMatch(/^[a-z0-9_]{1,30}$/);
            for (const l of art.layers) if (l.type === "shape") expect(SHAPES[l.shape]).toBeDefined();
          }
        }
  });

  it("names and draws the same shapes", () => {
    expect(Object.keys(SHAPE_NAMES).sort()).toEqual(Object.keys(SHAPES).sort());
  });

  it("measures the sides, and unrolls the cup", () => {
    const box = newDoc("shipping_box");
    expect(sideSize(box, "front")).toEqual({ w: 300, h: 180 });
    expect(sideSize(box, "left")).toEqual({ w: 220, h: 180 });
    expect(sideSize(box, "top")).toEqual({ w: 300, h: 220 });
    expect(sideSize(newDoc("paper_cup"), "wrap")).toEqual({ w: 236, h: 110 });
  });

  it("copies a side to the others with new layer ids", () => {
    const doc = withSide(newDoc("product_box"), "front", { background: "#112233", layers: [textLayer("أهلاً")] });
    const copied = copyToAll(doc, "front");
    const ids = sidesOf(doc).flatMap((s) => artOf(copied, s).layers.map((l) => l.id));
    expect(new Set(ids).size).toBe(6);
    expect(artOf(copied, "top").background).toBe("#112233");
  });

  it("reorders and changes one layer, and stops at the ends", () => {
    const [a, b] = [shapeLayer("circle"), shapeLayer("star")];
    const doc = withSide(newDoc("pouch"), "front", { layers: [a, b] });
    expect(artOf(moveLayer(doc, "front", a.id, 1), "front").layers.map((l) => l.id)).toEqual([b.id, a.id]);
    expect(moveLayer(doc, "front", b.id, 1)).toBe(doc);
    expect(artOf(withLayer(doc, "front", a.id, { x: 0.2 }), "front").layers.map((l) => l.x)).toEqual([0.2, 0.5]);
  });

  it("lists pictures once and keeps their proportions", () => {
    const image = imageLayer("f1", 800, 200);
    expect(image.w / image.h).toBeCloseTo(4);
    const doc = withSide(newDoc("paper_bag"), "front", { layers: [image, { ...image, id: "2" }] });
    expect(imageIds(doc)).toEqual(["f1"]);
  });
});

describe("the drawing", () => {
  it("shows the front to someone facing it, and its right side after a turn", () => {
    expect(project([0, 0, 1], 0, 0)[2]).toBeCloseTo(1);
    expect(project([1, 0, 0], -Math.PI / 2, 0)[2]).toBeCloseTo(1);
    // Looking down shows the top.
    expect(project([0, 1, 0], 0, 0.5)[2]).toBeGreaterThan(0);
  });

  it("lays every side out flat, inside the sheet and without overlap", () => {
    for (const product of PRODUCT_CODES) {
      const doc = starter(product, "x");
      const flat = flatLayout(doc);
      expect(flat.sides.map((s) => s.side).sort()).toEqual([...sidesOf(doc)].sort());
      for (const s of flat.sides) expect({ w: s.w, h: s.h }).toEqual(sideSize(doc, s.side));
      const all = [...flat.sides, ...flat.flaps];
      all.forEach((a, i) => {
        expect(a.x >= 0 && a.y >= -1e-6 && a.x + a.w <= flat.w + 1e-6 && a.y + a.h <= flat.h + 1e-6).toBe(true);
        for (const b of all.slice(i + 1))
          expect(a.x + a.w > b.x + 1e-6 && b.x + b.w > a.x + 1e-6 && a.y + a.h > b.y + 1e-6 && b.y + b.h > a.y + 1e-6).toBe(false);
      });
    }
  });
});

describe("the PDF", () => {
  it("points its table at each object", async () => {
    const page = { jpeg: new Uint8Array([255, 216, 255, 217]), width: 10, height: 5 };
    // jsdom's Blob has no arrayBuffer().
    const text = await new Promise<string>((resolve) => {
      const reader = new FileReader();
      reader.onload = () => { resolve(reader.result as string); };
      reader.readAsText(buildPdf([page, page]), "latin1");
    });
    expect(text.startsWith("%PDF-1.4")).toBe(true);
    const offsets = [...text.matchAll(/(\d{10}) 00000 n/g)].map((m) => Number(m[1]));
    expect(offsets).toHaveLength(8);
    offsets.forEach((at, i) => {
      expect(text.slice(at).startsWith(`${String(i + 1)} 0 obj`)).toBe(true);
    });
    expect(text.slice(Number(/startxref\n(\d+)/.exec(text)?.[1])).startsWith("xref")).toBe(true);
  });

  it("notices bytes the server would refuse", () => {
    expect(namesScript(new Uint8Array([1, 0x2f, 0x2f, 0x4a, 0x53]))).toBe(true);
    expect(namesScript(new Uint8Array([0x2f, 0x4a, 0x54, 0x2f]))).toBe(false);
  });
});

describe("autosave", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("saves once after the last change, then again for changes made meanwhile", async () => {
    let finish: (version: number) => void = () => undefined;
    const save = vi.fn<(value: string, version: number) => Promise<number>>(() => new Promise((resolve) => { finish = resolve; }));
    const status = vi.fn();
    const saver = new Autosaver<string>("a", 1, save, () => false, status, 100);
    saver.change("b");
    saver.change("c");
    await vi.advanceTimersByTimeAsync(100);
    expect(save.mock.calls).toEqual([["c", 1]]);
    saver.change("d");
    finish(2);
    await vi.advanceTimersByTimeAsync(100);
    expect(save.mock.calls).toEqual([["c", 1], ["d", 2]]);
    finish(3);
    await vi.advanceTimersByTimeAsync(0);
    expect(saver.dirty).toBe(false);
    expect(status).toHaveBeenLastCalledWith("saved");
  });

  it("keeps a failed change to try again, and stops for good on a conflict", async () => {
    const save = vi.fn().mockRejectedValueOnce("offline").mockRejectedValueOnce("conflict");
    const status = vi.fn();
    const saver = new Autosaver<string>("a", 1, save, (e) => e === "conflict", status, 100);
    saver.change("b");
    expect(await saver.flush()).toBe(false);
    expect(saver.dirty).toBe(true);
    expect(await saver.flush()).toBe(false);
    expect(status).toHaveBeenLastCalledWith("conflict", "conflict");
    saver.change("c");
    await vi.advanceTimersByTimeAsync(500);
    expect(await saver.flush()).toBe(false);
    expect(save).toHaveBeenCalledTimes(2);
  });

  it("does not save when nothing changed", async () => {
    const save = vi.fn();
    expect(await new Autosaver<string>("a", 1, save, () => false, vi.fn()).flush()).toBe(true);
    expect(save).not.toHaveBeenCalled();
  });
});

describe("the hand-off to a request", () => {
  it("reads only what the design tool sent", () => {
    const design = { name: "علبة", packaging: PRODUCTS.product_box.packaging, length_mm: 1, width_mm: 2, height_mm: null, colors: 3, notes: "", files: [{ id: "f", filename: "a.pdf", size: 9 }], version: { id: "v", number: 2 } };
    expect(readHandoff({ design })).toEqual({ ...design, quantity: null, shape: "" });
    expect(readHandoff({ design: { ...design, quantity: 300 } })?.quantity).toBe(300);
    expect(readAsk({ ask: { quantity: 300 } })).toEqual({ quantity: 300 });
    expect(readAsk({ created: true })).toBeNull();
    expect(readHandoff(null)).toBeNull();
    expect(readHandoff({ design: { name: "x" } })).toBeNull();
  });
});

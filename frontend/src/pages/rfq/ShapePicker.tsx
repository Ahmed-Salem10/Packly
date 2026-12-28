import { useEffect, useRef, useState } from "react";
import { cx } from "../../components/ui";
import type { PackCode } from "../../features/brand/packs";
import { KINDS, PACKS } from "../../features/brand/packs";
import { modelOf } from "../../features/brand/render";
import { fitCanvas } from "../../features/brand/stage";
import { START, choiceOf, lookOf, packaging } from "../../features/brand/starter";
import { loadFonts } from "../../features/designs/fonts";
import { PRODUCTS } from "../../features/designs/model";

/** What a picked shape says about the product. */
export interface Shape {
  name: string;
  /** Vocabulary codes; the kind is for the few shapes that have one. */
  packaging: string;
  kind: string | null;
  /** A usual size to start from; empty where length and width mean something else. */
  size: [length: string, width: string, height: string];
}

/** The best known shapes of each packaging type, and of none chosen yet. */
const KNOWN: Partial<Record<string, PackCode[]>> = {
  box: ["box", "shipping", "pizza", "burger", "cake", "gift", "mailer", "shoe"],
  bag: ["bag", "bag_small", "takeaway", "twist_bag", "bakery", "sos_bag", "tote", "diecut_bag"],
  cup: ["cup", "cup_double", "cup_cold", "cup_clear", "cup_small", "ice_cream", "soup", "bowl"],
  food_wrap: ["sandwich", "wrap", "bouquet"],
  flexible_packaging: ["pouch", "coffee_pouch", "sachet", "chips", "poly", "spout_pouch", "stick_packs", "padded_mailer"],
};
const ANY: PackCode[] = ["box", "shipping", "pizza", "bag", "takeaway", "cup", "sandwich", "pouch"];
/** Where the whole list opens for a packaging type. */
const FAMILY: Partial<Record<string, number>> = { box: 1, bag: 0, cup: 3, food_wrap: 2, flexible_packaging: 4 };

const PLAIN = { ...START, ...choiceOf(0, 0) };
const LOOK = { ...lookOf(PLAIN), art: "plain" as const, layout: "classic" as const };
const ALL = Object.keys(PACKS).length;

function kindOf(code: PackCode): string | null {
  const { product, structure, feel, glass } = PACKS[code];
  if (code === "pizza") return "pizza_box";
  if (code === "burger") return "burger_box";
  if (code === "cup_double") return "double_wall_cup";
  return product === "paper_bag" && !feel && !glass && (structure === "rope" || structure === "flat_handle") && code !== "bag_film" ? "paper_bag_handle" : null;
}

function shapeOf(code: PackCode): Shape {
  const { name, product, size: [l, w, h] } = PACKS[code];
  // A cup's first two measures are its mouth and its foot, and a pouch's are
  // not a box's either: those are left for the buyer.
  const boxy = product !== "paper_cup" && product !== "pouch";
  return {
    name,
    packaging: PRODUCTS[product].packaging,
    kind: kindOf(code),
    size: boxy ? [String(l), String(w), product === "food_wrap" ? "" : String(h)] : ["", "", ""],
  };
}

/** The shapes of «شكّل براندك», to point at instead of describing. */
export function ShapePicker({ packaging: type, value, onPick }: { packaging: string | undefined; value: string; onPick: (shape: Shape) => void }) {
  /** Which family is on show; none is the short list. */
  const [family, setFamily] = useState<number | null>(null);
  const codes = family === null ? ((type && KNOWN[type]) || ANY) : (KINDS[family]?.[1] ?? []);
  const canvases = useRef(new Map<PackCode, HTMLCanvasElement>());
  const key = codes.join();
  // One picture a frame, so the form stays quick to type in.
  useEffect(() => {
    let live = true;
    let frame = 0;
    const waiting = key.split(",") as PackCode[];
    const next = () => {
      const code = waiting.shift();
      if (!live || !code) return;
      const canvas = canvases.current.get(code);
      const fit = canvas && fitCanvas(canvas);
      if (fit) {
        const [ctx, w, h] = fit;
        ctx.clearRect(0, 0, w, h);
        const model = modelOf(packaging(LOOK, code), code, 256);
        model.draw(ctx, w, h, ...PACKS[code].angle);
        model.dispose();
      }
      frame = requestAnimationFrame(next);
    };
    void loadFonts([packaging(LOOK, "box")]).then(next, next);
    return () => {
      live = false;
      cancelAnimationFrame(frame);
    };
  }, [key]);
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-label font-semibold">اختار الشكل</legend>
      <p className="mb-3 text-body-sm text-on-surface-variant">الصور للتوضيح. المصنع هيأكد في عرضه إذا كان بيعمل الشكل ده.</p>
      {family !== null && (
        <div role="group" aria-label="أنواع الأشكال" className="mb-3 flex flex-wrap gap-2">
          {KINDS.map(([name], i) => (
            <button
              key={name}
              type="button"
              aria-pressed={i === family}
              onClick={() => { setFamily(i); }}
              className={cx("min-h-11 rounded-full border px-4 text-label font-semibold", i === family ? "border-primary bg-primary text-on-primary" : "border-outline bg-surface-lowest hover:border-outline-strong")}
            >
              {name}
            </button>
          ))}
        </div>
      )}
      <div className="grid grid-cols-[repeat(auto-fill,minmax(6rem,1fr))] gap-2">
        {codes.map((code) => (
          <button
            key={code}
            type="button"
            aria-pressed={PACKS[code].name === value}
            onClick={() => { onPick(shapeOf(code)); }}
            className={cx(
              "flex flex-col items-center gap-1 rounded-card border p-2 text-center text-label-sm font-semibold",
              PACKS[code].name === value ? "border-primary bg-primary-container text-on-primary-container" : "border-outline-variant bg-surface-low hover:border-outline-strong",
            )}
          >
            <canvas ref={(el) => { if (el) canvases.current.set(code, el); else canvases.current.delete(code); }} aria-hidden="true" className="block h-16 w-full" />
            {PACKS[code].name}
          </button>
        ))}
      </div>
      <button
        type="button"
        onClick={() => { setFamily(family === null ? (FAMILY[type ?? ""] ?? 0) : null); }}
        className="mt-2 min-h-11 text-label font-semibold text-primary hover:underline"
      >
        {family === null ? `كل الأشكال (${String(ALL)})` : "أشهر الأشكال بس"}
      </button>
    </fieldset>
  );
}

import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import type { Faces, Images } from "../../features/designs/draw";
import { drawModel, renderFaces } from "../../features/designs/draw";
import { useFonts } from "../../features/designs/fonts";
import type { Doc } from "../../features/designs/model";
import { PRODUCTS } from "../../features/designs/model";
import { Canvas, Picture, useArea } from "./Picture";

export interface Angle {
  yaw: number;
  pitch: number;
}
export function startAngle(doc: Doc): Angle {
  if (doc.product === "paper_cup" || doc.product === "pouch") return { yaw: 0, pitch: 0.2 };
  if (doc.product === "food_wrap") return { yaw: -0.35, pitch: 0.95 };
  return { yaw: -0.6, pitch: doc.product === "pizza_box" ? 0.85 : 0.4 };
}

/** Keeps the last pictures, so a change redraws only the side it touched. */
class FaceCache {
  private last: { doc: Doc; faces: Faces; key: unknown[] } | undefined;

  faces(doc: Doc, images: Images, px: number, fonts: unknown): Faces {
    const key = [images, px, fonts];
    const faces = renderFaces(doc, images, px, this.last?.key.every((k, i) => k === key[i]) ? this.last : undefined);
    this.last = { doc, faces, key };
    return faces;
  }
}

function useFaces(doc: Doc, images: Images, px: number) {
  const fonts = useFonts(doc);
  const [cache] = useState(() => new FaceCache());
  return useMemo(() => cache.faces(doc, images, px, fonts), [cache, doc, images, px, fonts]);
}

/** A still picture of the finished packaging. */
export function ModelPicture({ doc, images, label, className }: { doc: Doc; images: Images; label: string; className?: string }) {
  const faces = useFaces(doc, images, 420);
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number) => {
      const { yaw, pitch } = startAngle(doc);
      drawModel(ctx, w, h, doc, faces, yaw, pitch);
    },
    [doc, faces],
  );
  return <Picture label={label} draw={draw} {...(className ? { className } : {})} />;
}

const VIEWS: [string, Angle][] = [
  ["زاوية", { yaw: -0.6, pitch: 0.4 }], ["أمام", { yaw: 0, pitch: 0 }], ["يمين", { yaw: -Math.PI / 2, pitch: 0 }],
  ["خلف", { yaw: Math.PI, pitch: 0 }], ["يسار", { yaw: Math.PI / 2, pitch: 0 }], ["أعلى", { yaw: 0, pitch: 1.45 }],
];

/** The packaging, turned by dragging or with the sliders. */
export function TurningModel({ doc, images, angle, onAngle, className, small = false }: { doc: Doc; images: Images; angle: Angle; onAngle: (a: Angle) => void; className?: string; small?: boolean }) {
  const late = useDeferredValue(doc);
  const faces = useFaces(late, images, 900);
  const [ref, area] = useArea<HTMLDivElement>();
  const [turning, setTurning] = useState(false);
  const now = useRef({ angle, onAngle });
  useEffect(() => {
    now.current = { angle, onAngle };
  });
  // Dragging is a pointer convenience; the slider below does the same.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    let from: { x: number; y: number; angle: Angle } | null = null;
    const down = (e: PointerEvent) => {
      from = { x: e.clientX, y: e.clientY, angle: now.current.angle };
      el.setPointerCapture(e.pointerId);
      setTurning(true);
    };
    const move = (e: PointerEvent) => {
      if (!from) return;
      now.current.onAngle({
        yaw: wrap(from.angle.yaw + (e.clientX - from.x) * 0.011),
        pitch: Math.min(1.45, Math.max(-0.5, from.angle.pitch + (e.clientY - from.y) * 0.009)),
      });
    };
    const up = () => {
      from = null;
      setTurning(false);
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointermove", move);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointercancel", up);
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("pointermove", move);
      el.removeEventListener("pointerup", up);
      el.removeEventListener("pointercancel", up);
    };
  }, [ref]);
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number) => {
      drawModel(ctx, w, h, late, faces, angle.yaw, angle.pitch);
    },
    [late, faces, angle],
  );
  return (
    <div className={small ? "" : "flex h-full flex-col gap-2 p-4"}>
      <div
        ref={ref}
        role="img"
        aria-label={`معاينة مجسمة: ${PRODUCTS[doc.product].name}`}
        className={`overflow-hidden touch-pan-y ${turning ? "cursor-grabbing" : "cursor-grab"} ${className ?? ""}`}
      >
        <Canvas {...area} draw={draw} />
      </div>
      {!small && (
        <div className="mx-auto flex w-full max-w-2xl flex-col gap-2">
          <div role="group" aria-label="زوايا جاهزة" className="flex flex-wrap justify-center gap-1.5">
            {VIEWS.map(([name, to]) => (
              <button key={name} type="button" onClick={() => { onAngle(to); }} className="h-9 rounded-control border border-outline-variant bg-surface-lowest px-3 text-body-sm font-semibold hover:border-primary">{name}</button>
            ))}
          </div>
          <div className="flex flex-wrap gap-x-6">
            {([["تدوير", "yaw", -180, 180], ["إمالة", "pitch", -29, 83]] as const).map(([name, key, min, max]) => (
              <label key={key} className="flex flex-1 basis-48 items-center gap-3 text-body-sm font-semibold">
                {name}
                <input
                  type="range"
                  dir="ltr"
                  min={min}
                  max={max}
                  value={Math.round((angle[key] * 180) / Math.PI)}
                  onChange={(e) => { onAngle({ ...angle, [key]: (Number(e.target.value) * Math.PI) / 180 }); }}
                  className="h-6 min-w-0 flex-1 accent-primary"
                />
              </label>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

const wrap = (a: number) => Math.atan2(Math.sin(a), Math.cos(a));

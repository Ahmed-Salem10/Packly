import type { KeyboardEvent, PointerEvent } from "react";
import { useCallback, useMemo, useRef, useState } from "react";
import { cx } from "../../components/ui";
import type { Images } from "../../features/designs/draw";
import { canvasOf, drawSide, layerBox } from "../../features/designs/draw";
import { useFonts } from "../../features/designs/fonts";
import type { Doc, Layer, Side } from "../../features/designs/model";
import { artOf, describeLayer, sideName, sideSize, withLayer } from "../../features/designs/model";
import { Canvas, useArea } from "./Picture";

type Gesture = { kind: "move" | "size" | "turn"; layer: Layer; x: number; y: number; key: string };
const clamp = (v: number, min: number, max: number) => Math.min(max, Math.max(min, v));

/** Scale text or a picture around its middle, within what the server accepts. */
export function scaled(layer: Layer, by: number): Partial<Layer> {
  if (layer.type === "text") return { size: clamp(layer.size * by, 0.02, 2) };
  const k = clamp(by, 0.02 / Math.min(layer.w, layer.h), 6 / Math.max(layer.w, layer.h));
  return { w: clamp(layer.w * k, 0.005, 6), h: clamp(layer.h * k, 0.005, 6) };
}

/** One side of the packaging, where its layers are moved, sized and turned. */
export function Stage({
  doc,
  side,
  images,
  selected,
  readOnly,
  onSelect,
  onChange,
  onRemove,
}: {
  doc: Doc;
  side: Side;
  images: Images;
  selected: string | null;
  readOnly: boolean;
  onSelect: (id: string | null) => void;
  onChange: (doc: Doc, key?: string) => void;
  onRemove: (id: string) => void;
}) {
  const [ref, area] = useArea<HTMLDivElement>();
  const [guides, setGuides] = useState<{ x: boolean; y: boolean }>({ x: false, y: false });
  const gesture = useRef<Gesture | null>(null);
  const sheet = useRef<HTMLDivElement>(null);
  const fonts = useFonts(doc);
  const mm = sideSize(doc, side);
  const k = Math.min(area.w / mm.w, area.h / mm.h);
  const [w, h] = [Math.floor(mm.w * k), Math.floor(mm.h * k)];
  const unit = Math.min(w, h);
  const layers = artOf(doc, side).layers;
  const measure = useMemo(() => canvasOf(1, 1)[1], []);
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, cw: number, ch: number) => {
      drawSide(ctx, doc, side, cw, ch, images);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `fonts` redraws once they arrive
    [doc, side, images, fonts],
  );

  const point = (e: PointerEvent) => {
    const box = sheet.current?.getBoundingClientRect();
    return { x: e.clientX - (box?.left ?? 0), y: e.clientY - (box?.top ?? 0) };
  };
  const start = (kind: Gesture["kind"], layer: Layer, e: PointerEvent<HTMLElement>) => {
    if (e.button !== 0) return;
    onSelect(layer.id);
    if (readOnly) return;
    e.currentTarget.setPointerCapture(e.pointerId);
    gesture.current = { kind, layer, ...point(e), key: `${kind}-${layer.id}-${String(e.timeStamp)}` };
  };
  const move = (e: PointerEvent<HTMLElement>) => {
    const g = gesture.current;
    if (!g) return;
    const at = point(e);
    const { layer } = g;
    const [cx0, cy0] = [layer.x * w, layer.y * h];
    if (g.kind === "move") {
      if (Math.hypot(at.x - g.x, at.y - g.y) < 2) return;
      let x = clamp(layer.x + (at.x - g.x) / w, -0.3, 1.3);
      let y = clamp(layer.y + (at.y - g.y) / h, -0.3, 1.3);
      const near = { x: Math.abs(x - 0.5) * w < 6, y: Math.abs(y - 0.5) * h < 6 };
      if (near.x) x = 0.5;
      if (near.y) y = 0.5;
      setGuides(near);
      onChange(withLayer(doc, side, layer.id, { x, y }), g.key);
    } else if (g.kind === "size") {
      const by = Math.hypot(at.x - cx0, at.y - cy0) / Math.max(Math.hypot(g.x - cx0, g.y - cy0), 1);
      onChange(withLayer(doc, side, layer.id, scaled(layer, by)), g.key);
    } else {
      let turn = (Math.atan2(at.y - cy0, at.x - cx0) * 180) / Math.PI + 90;
      const step = Math.round(turn / 15) * 15;
      if (Math.abs(turn - step) < 4) turn = step;
      onChange(withLayer(doc, side, layer.id, { rotation: Math.round(((turn + 540) % 360) - 180) }), g.key);
    }
  };
  const end = () => {
    gesture.current = null;
    setGuides({ x: false, y: false });
  };
  const keys = (layer: Layer) => (e: KeyboardEvent) => {
    if (readOnly) return;
    const step = e.shiftKey ? 0.05 : 0.01;
    const by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key];
    if (by) {
      e.preventDefault();
      onChange(
        withLayer(doc, side, layer.id, { x: clamp(layer.x + (by[0] ?? 0), -0.3, 1.3), y: clamp(layer.y + (by[1] ?? 0), -0.3, 1.3) }),
        `keys-${layer.id}`,
      );
    } else if (e.key === "Delete" || e.key === "Backspace") {
      e.preventDefault();
      onRemove(layer.id);
    } else if (e.key === "Escape") onSelect(null);
  };

  const active = layers.find((l) => l.id === selected);
  const handlers = { onPointerMove: move, onPointerUp: end, onPointerCancel: end };
  return (
    <div ref={ref} className="relative h-[min(34rem,62vh)] w-full overflow-hidden px-3 py-6">
      <div className="absolute inset-0 grid place-items-center">
        <div
          ref={sheet}
          dir="ltr"
          role="group"
          aria-label={`مساحة التصميم: ${sideName(doc, side)}`}
          className="relative shadow-[var(--shadow-raised)]"
          style={{ width: w, height: h }}
        >
          <button
            type="button"
            tabIndex={-1}
            aria-hidden="true"
            onClick={() => {
              onSelect(null);
            }}
            className="absolute inset-0 cursor-default"
          >
            <Canvas w={w} h={h} draw={draw} />
          </button>
          {layers.map((layer) => {
            const box = layerBox(measure, layer, unit);
            return (
              <button
                key={layer.id}
                type="button"
                aria-label={describeLayer(layer)}
                aria-pressed={layer.id === selected}
                onPointerDown={(e) => {
                  start("move", layer, e);
                }}
                {...handlers}
                onClick={() => {
                  onSelect(layer.id);
                }}
                onKeyDown={keys(layer)}
                className={cx(
                  "absolute touch-none border border-dashed border-transparent hover:border-[#1577e0]",
                  readOnly ? "cursor-default" : "cursor-move",
                )}
                style={{
                  width: Math.max(box.w, 14),
                  height: Math.max(box.h, 14),
                  left: layer.x * w,
                  top: layer.y * h,
                  transform: `translate(-50%, -50%) rotate(${String(layer.rotation)}deg)`,
                }}
              />
            );
          })}
          {active && !readOnly && (
            <Handles
              layer={active}
              box={layerBox(measure, active, unit)}
              left={active.x * w}
              top={active.y * h}
              onSize={(e) => {
                start("size", active, e);
              }}
              onTurn={(e) => {
                start("turn", active, e);
              }}
              handlers={handlers}
            />
          )}
          {guides.x && <span className="pointer-events-none absolute inset-y-0 left-1/2 w-px bg-[#ff3d81]" />}
          {guides.y && <span className="pointer-events-none absolute inset-x-0 top-1/2 h-px bg-[#ff3d81]" />}
        </div>
      </div>
    </div>
  );
}

/** For the pointer only; the panel has the same controls as fields. */
function Handles({
  layer,
  box,
  left,
  top,
  onSize,
  onTurn,
  handlers,
}: {
  layer: Layer;
  box: { w: number; h: number };
  left: number;
  top: number;
  onSize: (e: PointerEvent<HTMLElement>) => void;
  onTurn: (e: PointerEvent<HTMLElement>) => void;
  handlers: Record<"onPointerMove" | "onPointerUp" | "onPointerCancel", (e: PointerEvent<HTMLElement>) => void>;
}) {
  const dot = "pointer-events-auto absolute size-5 touch-none rounded-full border-2 border-[#1577e0] bg-white shadow";
  return (
    <div
      aria-hidden="true"
      className="pointer-events-none absolute border-2 border-[#1577e0]"
      style={{
        width: Math.max(box.w, 14),
        height: Math.max(box.h, 14),
        left,
        top,
        transform: `translate(-50%, -50%) rotate(${String(layer.rotation)}deg)`,
      }}
    >
      <button type="button" tabIndex={-1} onPointerDown={onSize} {...handlers} className={cx(dot, "-bottom-2.5 -right-2.5 cursor-nwse-resize")} />
      <button type="button" tabIndex={-1} onPointerDown={onSize} {...handlers} className={cx(dot, "-left-2.5 -top-2.5 cursor-nwse-resize")} />
      <button type="button" tabIndex={-1} onPointerDown={onTurn} {...handlers} className={cx(dot, "-top-9 left-1/2 -ml-2.5 cursor-grab bg-[#d9ebff]")} />
    </div>
  );
}

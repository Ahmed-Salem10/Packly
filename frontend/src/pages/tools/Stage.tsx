import type { PointerEvent as Pointer, ReactNode } from "react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { PlusIcon } from "../../components/icons";
import { cx } from "../../components/ui";
import { canvasOf, drawDieline, drawSide, layerBox } from "../../features/designs/draw";
import { FONTS, useFonts } from "../../features/designs/fonts";
import type { Guides, Sheet } from "../../features/designs/layers";
import { around, clamp, editable, frameOf, linesOf, moveBy, pasted, scaleAround, snap, turnAround, withGroups } from "../../features/designs/layers";
import type { Layer, TextLayer } from "../../features/designs/model";
import { MAX_LAYERS, describeLayer, sideName, sideSize } from "../../features/designs/model";
import type { Bounds } from "../../features/designs/paths";
import { IconButton } from "./controls";
import { FitIcon, MinusIcon } from "./icons";
import { Canvas, useArea } from "./Picture";
import type { Studio } from "./studio";

interface View {
  zoom: number;
  x: number;
  y: number;
}
const FIT: View = { zoom: 1, x: 0, y: 0 };
const RULER = 20;
const NO_GUIDES: Guides = { x: [], y: [] };
const BLUE = "#1577e0";

type Grip = "n" | "s" | "e" | "w" | "nw" | "ne" | "sw" | "se" | "turn";
interface Drag {
  kind: "move" | "grip" | "marquee" | "pan";
  grip?: Grip;
  key: string;
  /** Where it began, on the sheet. */
  x: number;
  y: number;
  screen: { x: number; y: number };
  view: View;
  layers: Layer[];
  ids: ReadonlySet<string>;
  box: Bounds;
  moved: boolean;
  /** Chosen already when pressed: a click without a drag picks it alone. */
  pick?: string[];
}

/** One side of the packaging: choosing, moving, sizing, turning, zooming. */
export function Stage({ s, editing, onEdit, extra }: { s: Studio; editing: string | null; onEdit: (id: string | null) => void; extra?: ReactNode }) {
  const { doc, side, images, layers, ids, readOnly } = s;
  const [ref, area] = useArea<HTMLDivElement>();
  const [view, setView] = useState<View>(FIT);
  const [guides, setGuides] = useState<Guides>(NO_GUIDES);
  const [marquee, setMarquee] = useState<Bounds | null>(null);
  const [badge, setBadge] = useState<string | null>(null);
  const [space, setSpace] = useState(false);
  const drag = useRef<Drag | null>(null);
  const fingers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ gap: number; view: View } | null>(null);
  const fonts = useFonts(doc);

  const mm = sideSize(doc, side);
  const fit = Math.max(Math.min((area.w - RULER - 56) / mm.w, (area.h - RULER - 88) / mm.h), 0.01);
  const k = fit * view.zoom;
  const [w, h] = [mm.w * k, mm.h * k];
  const unit = Math.min(w, h);
  const [left, top] = [(area.w + RULER - w) / 2 + view.x, (area.h + RULER - 32 - h) / 2 + view.y];
  const ctx = useMemo(() => canvasOf(1, 1)[1], []);
  const sheet = useMemo<Sheet>(() => ({ w, h, ctx }), [w, h, ctx]);
  const safe = (doc.print?.safe_mm ?? 0) * k;

  const zoomTo = useCallback((zoom: number, at?: { x: number; y: number }) => {
    setView((v) => {
      const next = clamp(zoom, 0.25, 12);
      // Keep the point under the pointer where it is.
      const [px, py] = at ? [at.x - (area.w + RULER) / 2, at.y - (area.h + RULER - 32) / 2] : [0, 0];
      const by = next / v.zoom;
      return { zoom: next, x: px - (px - v.x) * by, y: py - (py - v.y) * by };
    });
  }, [area.w, area.h]);

  // The wheel must be stopped from scrolling the page, which React's own handler cannot do.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      e.preventDefault();
      if (e.ctrlKey || e.metaKey) {
        const box = el.getBoundingClientRect();
        setView((v) => {
          const next = clamp(v.zoom * Math.exp(-clamp(e.deltaY, -60, 60) * 0.01), 0.25, 12);
          const [px, py] = [e.clientX - box.left - (area.w + RULER) / 2, e.clientY - box.top - (area.h + RULER - 32) / 2];
          return { zoom: next, x: px - ((px - v.x) * next) / v.zoom, y: py - ((py - v.y) * next) / v.zoom };
        });
      } else setView((v) => ({ ...v, x: v.x - (e.shiftKey ? e.deltaY : e.deltaX), y: v.y - (e.shiftKey ? 0 : e.deltaY) }));
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => { el.removeEventListener("wheel", wheel); };
  }, [ref, area.w, area.h]);

  useEffect(() => {
    const typing = (e: KeyboardEvent) => e.target instanceof HTMLElement && e.target.matches("textarea, select, input");
    const down = (e: KeyboardEvent) => {
      if (typing(e)) return;
      if (e.code === "Space" && !(e.target instanceof HTMLButtonElement)) {
        e.preventDefault();
        setSpace(true);
      }
      if (!(e.ctrlKey || e.metaKey)) return;
      const by = { "=": 1.25, "+": 1.25, "-": 0.8 }[e.key];
      if (by) setView((v) => ({ zoom: clamp(v.zoom * by, 0.25, 12), x: v.x * by, y: v.y * by }));
      else if (e.key === "0") setView(FIT);
      else return;
      e.preventDefault();
    };
    const up = (e: KeyboardEvent) => { if (e.code === "Space") setSpace(false); };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, []);

  const draw = useCallback(
    (c: CanvasRenderingContext2D, cw: number, ch: number) => {
      const ink = getComputedStyle(c.canvas).color;
      const bleed = (doc.print?.bleed_mm ?? 0) * k;
      c.save();
      c.translate(left, top);
      c.shadowColor = "rgb(0 8 24 / 0.28)";
      c.shadowBlur = 24;
      c.shadowOffsetY = 6;
      c.fillStyle = "#ffffff";
      c.fillRect(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed);
      c.shadowColor = "transparent";
      drawSide(c, doc, side, w, h, images, { bleed, skip: editing });
      c.lineWidth = 1;
      if (bleed > 0) {
        c.fillStyle = "rgb(224 36 122 / 0.14)";
        c.beginPath();
        c.rect(-bleed, -bleed, w + 2 * bleed, h + 2 * bleed);
        c.rect(0, 0, w, h);
        c.fill("evenodd");
        c.strokeStyle = "#e0247a";
        c.strokeRect(0, 0, w, h);
      }
      if (safe > 0 && 2 * safe < unit) {
        c.strokeStyle = "#0a8f5b";
        c.setLineDash([5, 4]);
        c.strokeRect(safe, safe, w - 2 * safe, h - 2 * safe);
        c.setLineDash([]);
      }
      if (doc.dieline) drawDieline(c, doc.dieline, k);
      c.restore();
      drawRulers(c, cw, ch, left, top, k, ink);
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `fonts` redraws once they arrive
    [doc, side, images, fonts, left, top, w, h, k, unit, safe, editing],
  );

  const point = (e: { clientX: number; clientY: number }) => {
    const box = ref.current?.getBoundingClientRect();
    return { x: e.clientX - (box?.left ?? 0) - left, y: e.clientY - (box?.top ?? 0) - top };
  };
  const begin = (e: Pointer<HTMLElement>, rest: Pick<Drag, "kind"> & Partial<Drag>) => {
    e.currentTarget.setPointerCapture(e.pointerId);
    drag.current = { key: `${rest.kind}-${String(e.timeStamp)}`, ...point(e), screen: { x: e.clientX, y: e.clientY }, view, layers, ids, box: { l: 0, t: 0, r: 0, b: 0 }, moved: false, ...rest };
  };
  const panning = (e: Pointer<HTMLElement>) => space || e.button === 1 || view.zoom < 0;

  const onLayer = (layer: Layer, e: Pointer<HTMLElement>) => {
    if (e.button > 1 || fingers.current.size > 1) return;
    e.stopPropagation();
    if (panning(e)) {
      begin(e, { kind: "pan" });
      return;
    }
    const own = withGroups(layers, [layer.id]);
    if (e.shiftKey || e.ctrlKey || e.metaKey) {
      s.select(ids.has(layer.id) ? [...ids].filter((id) => !own.includes(id)) : [...ids, ...own]);
      return;
    }
    const already = ids.has(layer.id);
    const next = new Set(already ? ids : own);
    if (!already) s.select(next);
    if (readOnly) return;
    let from = layers;
    if (e.altKey && layers.length + next.size <= MAX_LAYERS) {
      // Alt leaves the original and moves a copy.
      const copies = pasted(layers.filter((l) => next.has(l.id)), 0);
      from = [...layers, ...copies];
      next.clear();
      for (const c of copies) next.add(c.id);
      s.select(next);
    }
    begin(e, { kind: "move", layers: from, ids: next, box: around(from.filter((l) => next.has(l.id)).map((l) => frameOf(sheet, l))), ...(already ? { pick: own } : {}) });
  };
  const onGround = (e: Pointer<HTMLElement>) => {
    if (e.button > 1 || fingers.current.size > 1) return;
    onEdit(null);
    if (panning(e) || e.pointerType === "touch") {
      if (!space && e.button === 0) s.select([]);
      begin(e, { kind: "pan" });
    } else begin(e, { kind: "marquee", ids: new Set(e.shiftKey ? ids : []) });
  };

  const onMove = (e: Pointer<HTMLElement>) => {
    const d = drag.current;
    if (!d) return;
    const at = point(e);
    const [dx, dy] = [e.clientX - d.screen.x, e.clientY - d.screen.y];
    if (!d.moved && Math.hypot(dx, dy) < 3) return;
    d.moved = true;
    if (d.kind === "pan") setView({ zoom: d.view.zoom, x: d.view.x + dx, y: d.view.y + dy });
    else if (d.kind === "marquee") {
      const box = { l: Math.min(d.x, at.x), t: Math.min(d.y, at.y), r: Math.max(d.x, at.x), b: Math.max(d.y, at.y) };
      setMarquee(box);
      const hit = layers.filter((l) => editable(l) && touches(frameOf(sheet, l), box)).map((l) => l.id);
      s.select(withGroups(layers, [...d.ids, ...hit]));
    } else if (d.kind === "move") {
      const [mx, my] = e.shiftKey ? (Math.abs(dx) > Math.abs(dy) ? [dx, 0] : [0, dy]) : [dx, dy];
      const box = { l: d.box.l + mx, t: d.box.t + my, r: d.box.r + mx, b: d.box.b + my };
      const others = d.layers.filter((l) => !d.ids.has(l.id) && !l.hidden);
      const to = e.ctrlKey || e.metaKey ? { dx: 0, dy: 0, guides: NO_GUIDES } : snap(box, linesOf(sheet, others, safe), 6);
      setGuides(to.guides);
      setBadge(`${String(Math.round((box.l + to.dx) / k))} ، ${String(Math.round((box.t + to.dy) / k))} مم`);
      s.setLayers(moveBy(d.layers, d.ids, (mx + to.dx) / w, (my + to.dy) / h), d.key);
    } else if (d.grip) onGrip(d, d.grip, at, e);
  };

  const onGrip = (d: Drag, grip: Grip, at: { x: number; y: number }, e: Pointer<HTMLElement>) => {
    const only = d.ids.size === 1 ? d.layers.find((l) => d.ids.has(l.id)) : undefined;
    const middle = only ? { x: only.x * w, y: only.y * h } : { x: (d.box.l + d.box.r) / 2, y: (d.box.t + d.box.b) / 2 };
    if (grip === "turn") {
      const angle = (p: { x: number; y: number }) => (Math.atan2(p.y - middle.y, p.x - middle.x) * 180) / Math.PI;
      const start = only?.rotation ?? 0;
      let to = start + angle(at) - angle(d);
      const step = Math.round(to / 15) * 15;
      if (e.shiftKey || Math.abs(to - step) < 3) to = step;
      setBadge(`${String(Math.round((((to % 360) + 540) % 360) - 180))}°`);
      s.setLayers(turnAround(sheet, d.layers, d.ids, to - start, middle), d.key);
      return;
    }
    const box = only ? layerBox(ctx, only, unit) : { w: d.box.r - d.box.l, h: d.box.b - d.box.t };
    const a = only ? (only.rotation * Math.PI) / 180 : 0;
    const spot = (gx: number, gy: number) => ({ x: middle.x + (gx * box.w * Math.cos(a) - gy * box.h * Math.sin(a)) / 2, y: middle.y + (gx * box.w * Math.sin(a) + gy * box.h * Math.cos(a)) / 2 });
    const gx = grip.includes("e") ? 1 : grip.includes("w") ? -1 : 0;
    const gy = grip.includes("s") ? 1 : grip.includes("n") ? -1 : 0;
    if (gx !== 0 && gy !== 0) {
      // From the opposite corner, or from the middle with Alt.
      const fixed = e.altKey ? middle : spot(-gx, -gy);
      const corner = spot(gx, gy);
      const [cx0, cy0] = [corner.x - fixed.x, corner.y - fixed.y];
      // The corner follows the hand by as much as the hand moved.
      const by = ((corner.x + at.x - d.x - fixed.x) * cx0 + (corner.y + at.y - d.y - fixed.y) * cy0) / Math.max(cx0 * cx0 + cy0 * cy0, 1);
      const next = scaleAround(sheet, d.layers, d.ids, clamp(by, 0.02, 50), fixed);
      setBadge(sizeOf(next.filter((l) => d.ids.has(l.id))));
      s.setLayers(next, d.key);
    } else if (only) {
      const along = gx !== 0 ? (at.x - d.x) * Math.cos(a) + (at.y - d.y) * Math.sin(a) : -(at.x - d.x) * Math.sin(a) + (at.y - d.y) * Math.cos(a);
      const old = gx !== 0 ? box.w : box.h;
      const size = clamp(old + along * (gx || gy), Math.max(2, unit * 0.01), unit * 6);
      const shift = ((size - old) / 2) * (gx || gy);
      const next = {
        ...only,
        x: only.x + (gx !== 0 ? shift * Math.cos(a) : -shift * Math.sin(a)) / w,
        y: only.y + (gx !== 0 ? shift * Math.sin(a) : shift * Math.cos(a)) / h,
        ...(only.type === "text" ? { width: size / unit } : gx !== 0 ? { w: size / unit } : { h: size / unit }),
      } as Layer;
      setBadge(sizeOf([next]));
      s.setLayers(d.layers.map((l) => (l.id === only.id ? next : l)), d.key);
    }
  };
  const sizeOf = (some: Layer[]) => {
    const first = some[0];
    if (!first) return null;
    const box = some.length === 1 ? layerBox(ctx, first, unit) : (({ l, t, r, b }) => ({ w: r - l, h: b - t }))(around(some.map((l) => frameOf(sheet, l))));
    return `${String(Math.round(box.w / k))} × ${String(Math.round(box.h / k))} مم`;
  };

  const onEnd = () => {
    const d = drag.current;
    drag.current = null;
    setGuides(NO_GUIDES);
    setMarquee(null);
    setBadge(null);
    if (!d || d.moved) return;
    if (d.kind === "marquee") s.select(d.ids);
    else if (d.pick) s.select(d.pick);
  };

  // Two fingers zoom and move, wherever they land.
  const track = {
    onPointerDownCapture: (e: Pointer<HTMLElement>) => {
      if (e.pointerType !== "touch") return;
      fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
      if (fingers.current.size === 2) {
        const [a, b] = [...fingers.current.values()];
        if (a && b) pinch.current = { gap: Math.hypot(a.x - b.x, a.y - b.y), view };
        const d = drag.current;
        if (d?.moved && (d.kind === "move" || d.kind === "grip")) s.setLayers(d.layers, d.key);
        drag.current = null;
        setGuides(NO_GUIDES);
        setBadge(null);
      }
    },
    onPointerMoveCapture: (e: Pointer<HTMLElement>) => {
      const old = fingers.current.get(e.pointerId);
      if (!old) return;
      fingers.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
      const [a, b] = [...fingers.current.values()];
      if (!pinch.current || !a || !b) return;
      const zoom = clamp((pinch.current.view.zoom * Math.hypot(a.x - b.x, a.y - b.y)) / Math.max(pinch.current.gap, 1), 0.25, 12);
      setView((v) => ({ zoom, x: (v.x * zoom) / v.zoom + (e.clientX - old.x) / 2, y: (v.y * zoom) / v.zoom + (e.clientY - old.y) / 2 }));
    },
    onPointerUpCapture: (e: Pointer<HTMLElement>) => { fingers.current.delete(e.pointerId); if (fingers.current.size < 2) pinch.current = null; },
    onPointerCancelCapture: (e: Pointer<HTMLElement>) => { fingers.current.delete(e.pointerId); if (fingers.current.size < 2) pinch.current = null; },
  };

  const handlers = { onPointerMove: onMove, onPointerUp: onEnd, onPointerCancel: onEnd };
  const chosen = s.chosen.filter((l) => !l.hidden);
  const only = chosen.length === 1 ? chosen[0] : undefined;
  const frame = chosen.length > 1 ? around(chosen.map((l) => frameOf(sheet, l))) : null;
  const typed = layers.find((l): l is TextLayer => l.id === editing && l.type === "text");
  return (
    <div className="flex h-full min-h-0 min-w-0 flex-1 flex-col">
      <div
        ref={ref}
        dir="ltr"
        {...track}
        onPointerDown={onGround}
        {...handlers}
        className={cx("relative min-h-0 flex-1 touch-none select-none overflow-hidden bg-surface-container text-on-surface-variant", space && "cursor-grab active:cursor-grabbing")}
      >
        <Canvas {...area} draw={draw} className="absolute inset-0" />
        <div role="group" aria-label={`مساحة التصميم: ${sideName(doc, side)}`} className={cx("absolute", space && "pointer-events-none")} style={{ left, top, width: w, height: h }}>
          {layers.map((layer) => {
            if (layer.hidden || layer.id === editing) return null;
            const box = layerBox(ctx, layer, unit);
            return (
              <button
                key={layer.id}
                type="button"
                aria-label={describeLayer(layer)}
                aria-pressed={ids.has(layer.id)}
                onPointerDown={(e) => { onLayer(layer, e); }}
                {...handlers}
                onClick={(e) => {
                  // A press by keyboard or a screen reader; the pointer chose it already.
                  if (e.detail === 0) s.select(withGroups(layers, [layer.id]));
                }}
                onDoubleClick={() => { if (layer.type === "text" && !readOnly) onEdit(layer.id); }}
                className={cx(
                  "absolute touch-none border border-dashed border-transparent",
                  layer.locked && !readOnly ? "pointer-events-none" : "hover:border-[#1577e0]",
                  readOnly ? "cursor-default" : "cursor-move",
                )}
                style={{
                  width: Math.max(box.w, 14), height: Math.max(box.h, 14), left: layer.x * w, top: layer.y * h,
                  transform: `translate(-50%, -50%) rotate(${String(layer.rotation)}deg)`,
                }}
              />
            );
          })}
          {chosen.length > 1 && chosen.map((l) => {
            const f = frameOf(sheet, l);
            return <span key={l.id} className="pointer-events-none absolute border border-[#1577e0]/60" style={{ left: f.l, top: f.t, width: f.r - f.l, height: f.b - f.t }} />;
          })}
          {!readOnly && !editing && (only ?? frame) && (
            <Grips
              box={only ? layerBox(ctx, only, unit) : { w: (frame?.r ?? 0) - (frame?.l ?? 0), h: (frame?.b ?? 0) - (frame?.t ?? 0) }}
              x={only ? only.x * w : ((frame?.l ?? 0) + (frame?.r ?? 0)) / 2}
              y={only ? only.y * h : ((frame?.t ?? 0) + (frame?.b ?? 0)) / 2}
              turn={only?.rotation ?? 0}
              edges={only ? (only.type === "text" ? "sides" : "all") : "none"}
              locked={chosen.some((l) => l.locked)}
              onGrip={(grip, e) => {
                e.stopPropagation();
                if (e.button === 0) begin(e, { kind: "grip", grip, box: frame ?? { l: 0, t: 0, r: 0, b: 0 } });
              }}
              handlers={handlers}
            />
          )}
          {typed && <Typing layer={typed} unit={unit} w={w} h={h} box={layerBox(ctx, typed, unit)} onText={(text) => { s.setLayers(layers.map((l) => (l.id === typed.id ? { ...typed, text } : l)), `text-${typed.id}`); }} onDone={() => { onEdit(null); }} />}
          {guides.x.map((x) => <span key={x} className="pointer-events-none absolute -inset-y-6 w-px bg-[#ff3d81]" style={{ left: x }} />)}
          {guides.y.map((y) => <span key={y} className="pointer-events-none absolute -inset-x-6 h-px bg-[#ff3d81]" style={{ top: y }} />)}
          {marquee && <span className="pointer-events-none absolute border border-[#1577e0] bg-[#1577e0]/10" style={{ left: marquee.l, top: marquee.t, width: marquee.r - marquee.l, height: marquee.b - marquee.t }} />}
        </div>
        {badge && <span dir="rtl" className="pointer-events-none absolute left-1/2 top-7 -translate-x-1/2 rounded-full bg-[#102544] px-3 py-1 text-label-sm font-semibold text-white tabular-nums">{badge}</span>}
      </div>
      <div className="flex h-11 shrink-0 items-center gap-1 border-t border-outline-variant bg-surface-lowest px-2">
        <div className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">{extra}</div>
        <IconButton label="تصغير العرض" onClick={() => { zoomTo(view.zoom / 1.25); }}><MinusIcon size={18} /></IconButton>
        <button type="button" onClick={() => { zoomTo(1 / fit / (25.4 / 96)); }} title="المقاس الحقيقي على الشاشة تقريباً" className="h-9 w-14 rounded-control text-body-sm font-semibold tabular-nums hover:bg-surface-low">
          <span className="sr-only">نسبة التكبير، اضغط للمقاس الحقيقي: </span>
          <bdi dir="ltr">{Math.round(view.zoom * 100)}%</bdi>
        </button>
        <IconButton label="تكبير العرض" onClick={() => { zoomTo(view.zoom * 1.25); }}><PlusIcon size={18} /></IconButton>
        <IconButton label="عرض الوجه كاملاً" onClick={() => { setView(FIT); }}><FitIcon size={18} /></IconButton>
      </div>
    </div>
  );
}
const touches = (a: Bounds, b: Bounds) => a.l < b.r && b.l < a.r && a.t < b.b && b.t < a.b;

/** For the pointer only; the properties panel has the same controls as fields. */
function Grips({ box, x, y, turn, edges, locked, onGrip, handlers }: {
  box: { w: number; h: number }; x: number; y: number; turn: number; edges: "all" | "sides" | "none"; locked: boolean;
  onGrip: (grip: Grip, e: Pointer<HTMLElement>) => void;
  handlers: Record<"onPointerMove" | "onPointerUp" | "onPointerCancel", (e: Pointer<HTMLElement>) => void>;
}) {
  const [bw, bh] = [Math.max(box.w, 14), Math.max(box.h, 14)];
  const grip = (at: Grip, className: string, shape = "size-3.5 rounded-full") => (
    // The square around the dot is what a finger needs.
    <button key={at} type="button" tabIndex={-1} data-grip={at} onPointerDown={(e) => { onGrip(at, e); }} {...handlers} className={cx("pointer-events-auto absolute grid size-7 touch-none place-items-center", className)}>
      <span className={cx("border-2 border-[#1577e0] bg-white shadow", shape)} />
    </button>
  );
  return (
    <div aria-hidden="true" className="pointer-events-none absolute border-2" style={{ borderColor: BLUE, borderStyle: locked ? "dashed" : "solid", width: bw, height: bh, left: x, top: y, transform: `translate(-50%, -50%) rotate(${String(turn)}deg)` }}>
      {!locked && (
        <>
          {edges === "all" && bw > 44 && [grip("n", "-top-3.5 left-1/2 -ml-3.5 cursor-ns-resize", "h-1.5 w-4 rounded-full"), grip("s", "-bottom-3.5 left-1/2 -ml-3.5 cursor-ns-resize", "h-1.5 w-4 rounded-full")]}
          {edges !== "none" && bh > 20 && [grip("e", "-right-3.5 top-1/2 -mt-3.5 cursor-ew-resize", "h-4 w-1.5 rounded-full"), grip("w", "-left-3.5 top-1/2 -mt-3.5 cursor-ew-resize", "h-4 w-1.5 rounded-full")]}
          {grip("nw", "-left-3.5 -top-3.5 cursor-nwse-resize")}
          {grip("se", "-bottom-3.5 -right-3.5 cursor-nwse-resize")}
          {grip("ne", "-right-3.5 -top-3.5 cursor-nesw-resize")}
          {grip("sw", "-bottom-3.5 -left-3.5 cursor-nesw-resize")}
          {grip("turn", "-bottom-11 left-1/2 -ml-3.5 cursor-grab", "size-4 rounded-full bg-[#d9ebff]!")}
        </>
      )}
    </div>
  );
}

/** Typing straight on the design. The canvas leaves this text out meanwhile. */
function Typing({ layer, unit, w, h, box, onText, onDone }: { layer: TextLayer; unit: number; w: number; h: number; box: { w: number; h: number }; onText: (text: string) => void; onDone: () => void }) {
  const ref = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    ref.current?.focus();
    ref.current?.select();
  }, []);
  const px = layer.size * unit;
  const rtl = layer.direction ? layer.direction === "rtl" : /[\u0590-\u08ff]/.test(layer.text);
  const width = Math.max(box.w, px * 2) + (layer.width ? 0 : px);
  return (
    <textarea
      ref={ref}
      aria-label="اكتب النص على التصميم"
      dir={rtl ? "rtl" : "ltr"}
      maxLength={300}
      value={layer.text}
      onChange={(e) => { onText(e.target.value); }}
      onBlur={onDone}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === "Escape") onDone();
      }}
      onPointerDown={(e) => { e.stopPropagation(); }}
      className="absolute resize-none overflow-hidden rounded-sm border-0 bg-white/10 p-0 outline-2 outline-offset-2 outline-[#1577e0]"
      style={{
        left: layer.x * w, top: layer.y * h, width, height: box.h + px * 0.2,
        transform: `translate(-50%, -50%) rotate(${String(layer.rotation)}deg)`,
        fontFamily: `"${FONTS[layer.font]?.family ?? "Cairo"}", "Cairo", sans-serif`, fontSize: px, lineHeight: layer.line_height ?? 1.35,
        fontWeight: layer.bold && FONTS[layer.font]?.bold ? 700 : 400, color: layer.color, caretColor: layer.color,
        textAlign: layer.align, letterSpacing: rtl ? 0 : layer.spacing * px, whiteSpace: layer.width ? "pre-wrap" : "pre",
      }}
    />
  );
}

/** Millimetres along the top and the left. */
function drawRulers(c: CanvasRenderingContext2D, cw: number, ch: number, left: number, top: number, k: number, ink: string) {
  const step = [1, 2, 5, 10, 20, 50, 100, 200, 500].find((s) => s * k >= 44) ?? 1000;
  c.save();
  c.fillStyle = "rgb(128 145 170 / 0.16)";
  c.fillRect(0, 0, cw, RULER);
  c.fillRect(0, RULER, RULER, ch - RULER);
  c.strokeStyle = ink;
  c.fillStyle = ink;
  c.globalAlpha = 0.75;
  c.lineWidth = 1;
  c.font = '10px "Cairo", sans-serif';
  c.textBaseline = "top";
  c.textAlign = "left";
  c.direction = "ltr";
  c.beginPath();
  for (let v = Math.ceil((RULER - left) / k / step) * step; left + v * k < cw; v += step) {
    const x = Math.round(left + v * k) + 0.5;
    c.moveTo(x, 6);
    c.lineTo(x, RULER);
    c.fillText(String(v), x + 3, 3);
  }
  for (let v = Math.ceil((RULER - top) / k / step) * step; top + v * k < ch; v += step) {
    const y = Math.round(top + v * k) + 0.5;
    c.moveTo(6, y);
    c.lineTo(RULER, y);
    c.save();
    c.translate(3, y - 3);
    c.rotate(-Math.PI / 2);
    c.fillText(String(v), 0, 0);
    c.restore();
  }
  c.stroke();
  c.restore();
}

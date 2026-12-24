import { useEffect, useRef, useState } from "react";
import { cx } from "../../components/ui";

export interface Area {
  w: number;
  h: number;
}

/** An element's size, kept current. */
export function useArea<E extends HTMLElement>(): [React.RefObject<E | null>, Area] {
  const ref = useRef<E>(null);
  const [area, setArea] = useState<Area>({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setArea({ w: Math.floor(entry.contentRect.width), h: Math.floor(entry.contentRect.height) });
    });
    observer.observe(el);
    return () => {
      observer.disconnect();
    };
  }, []);
  return [ref, area];
}

/** A canvas that is as sharp as the screen. `draw` works in CSS pixels. */
export function Canvas({ w, h, draw, className }: Area & { draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void; className?: string }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || w < 1 || h < 1) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.scale(ratio, ratio);
    draw(ctx, w, h);
  }, [w, h, draw]);
  return <canvas ref={ref} aria-hidden="true" style={{ width: w, height: h }} className={cx("block", className)} />;
}

/** A picture that fills its box. An empty label marks it as decoration. */
export function Picture({ label, draw, className }: { label: string; draw: (ctx: CanvasRenderingContext2D, w: number, h: number) => void; className?: string }) {
  const [ref, area] = useArea<HTMLDivElement>();
  return (
    <div ref={ref} {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })} className={cx("overflow-hidden", className)}>
      <Canvas {...area} draw={draw} />
    </div>
  );
}

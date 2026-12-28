import type { ReactNode } from "react";
import { useEffect, useMemo, useRef, useState } from "react";
import { cx } from "../../components/ui";
import { fontOf, loadFonts } from "../../features/designs/fonts";
import type { SceneCode } from "../../features/brand/scenes";
import { photograph } from "../../features/brand/photo";
import type { PackCode } from "../../features/brand/packs";
import { PACKS } from "../../features/brand/packs";
import { STUDIO_LIGHT } from "../../features/brand/render";
import type { Place } from "../../features/brand/set";
import { drawPlace, placesOf, wallName } from "../../features/brand/set";
import { SPRING, Stage, calm, fitCanvas, flood, play } from "../../features/brand/stage";
import type { Look } from "../../features/brand/starter";
import { drawPack, isArabic, packaging } from "../../features/brand/starter";
import { worldOf } from "../../features/brand/world";
import { useArea } from "../tools/Picture";

/**
 * The brand's own wall: its name as large as it goes, and the packaging in
 * front. Either a group (`set`), or one pack that turns and can be dragged.
 */
export function BrandStage({ look, pack, set, scene = "wall", onPick, className, children, paused, onPause, head = 0 }: {
  look: Look;
  pack: PackCode;
  set: PackCode[] | null;
  /** Any other place than its own wall shows the packaging as a photograph. */
  scene?: SceneCode;
  onPick?: (pack: PackCode) => void;
  className?: string;
  children?: ReactNode;
  paused: boolean;
  /** Without it there is nothing to pause. */
  onPause?: ((paused: boolean) => void) | undefined;
  /** Room kept free above the name, in pixels. */
  head?: number;
}) {
  const ground = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const title = useRef<SVGSVGElement>(null);
  const stage = useRef<Stage | null>(null);
  const tap = useRef({ x: 0, y: 0 });
  const shown = useRef({ color: "", kind: "", alone: false });
  const [box, { w, h }] = useArea<HTMLDivElement>();
  const [fonts, setFonts] = useState(0);
  const key = JSON.stringify(look);
  const doc = useMemo(() => packaging(JSON.parse(key) as Look, pack), [key, pack]);
  const alone = set === null;
  const world = worldOf(look);

  useEffect(() => {
    if (!canvas.current) return;
    const made = new Stage(canvas.current);
    stage.current = made;
    const at = (e: PointerEvent) => { tap.current = { x: e.clientX, y: e.clientY }; };
    window.addEventListener("pointerdown", at, true);
    return () => {
      window.removeEventListener("pointerdown", at, true);
      made.destroy();
      stage.current = null;
      shown.current = { color: "", kind: "", alone: false };
    };
  }, []);
  useEffect(() => {
    // The letters and late fonts change softly; everything else is a new look.
    const kind = JSON.stringify([{ ...look, name: "" }, pack]);
    if (alone) stage.current?.present(doc, pack, shown.current.kind === kind);
    if (alone && !shown.current.alone && canvas.current) play(canvas.current, [{ transform: "scale(.55)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 520, easing: SPRING });
    shown.current.kind = kind;
    shown.current.alone = alone;
    // eslint-disable-next-line react-hooks/exhaustive-deps -- `doc` changes with the look and the pack
  }, [doc, fonts, alone]);
  useEffect(() => {
    let live = true;
    void loadFonts([doc]).then(() => { if (live) setFonts((n) => n + 1); });
    return () => { live = false; };
    // Letters matter less than the font: both scripts are asked for.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [look.face]);
  useEffect(() => {
    if (stage.current) stage.current.swinging = !paused && alone;
  }, [paused, alone]);
  useEffect(() => {
    const el = ground.current;
    if (!el || shown.current.color === world.wall) return;
    if (shown.current.color) flood(el, world.wall, tap.current);
    else el.style.backgroundColor = world.wall;
    shown.current.color = world.wall;
  }, [world.wall]);
  useEffect(() => {
    if (title.current) play(title.current, [{ transform: "scale(.94)" }, { transform: "none" }], { duration: 480, easing: SPRING });
  }, [look.name, look.face]);

  // `fonts`: measured again once the letters have arrived.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const { lines, size } = useMemo(() => wallName({ name: look.name, face: look.face }, w * 0.93, (h - head) * 0.6), [look.name, look.face, w, h, head, fonts]);
  const places = useMemo(() => (set && w > 0 && h > 0 ? placesOf(set, w, h) : []), [set, w, h]);

  return (
    <div ref={ground} className={cx("relative isolate flex flex-col overflow-hidden", className)}>
      <div ref={box} className="relative min-h-0 flex-1">
        <div aria-hidden="true" className="absolute inset-x-0 top-0 -z-[5] h-[70rem]" style={{ backgroundImage: STUDIO_LIGHT, backgroundSize: "100% 60rem", backgroundRepeat: "no-repeat" }} />
        <svg
          ref={title}
          aria-hidden="true"
          width={w}
          height={Math.max(0, (h - head) * 0.6)}
          className="pointer-events-none absolute start-0 origin-center select-none overflow-visible transition-[fill] duration-500"
          style={{ top: head, fill: world.name, font: fontOf(look.face, true, size), textAnchor: "middle", direction: isArabic(look.name) ? "rtl" : "ltr" }}
        >
          {lines.map(({ text, y }, i) => <text key={i} x={w / 2} y={y}>{text}</text>)}
        </svg>
        {scene !== "wall" && <Photo look={look} packs={set ?? [pack]} scene={scene} fonts={fonts} width={w} height={h} />}
        <div hidden={scene !== "wall"} role="img" aria-label={`معاينة مجسمة: ${alone ? PACKS[pack].name : "طقم تغليف"} باسم ${look.name}`} className="absolute inset-0">
          <canvas ref={canvas} aria-hidden="true" className={cx("absolute inset-x-0 bottom-0 block h-[78%] w-full cursor-grab touch-pan-y active:cursor-grabbing", !alone && "invisible")} />
          {places.map((place, i) => (
            <Standing key={place.code} place={place} look={look} fonts={fonts} index={i} onPick={onPick} />
          ))}
        </div>
        {onPause && !calm() && (
          <button
            type="button"
            aria-pressed={paused}
            aria-label="وقّف الحركة"
            onClick={() => { onPause(!paused); }}
            className="absolute bottom-3 start-3 z-10 grid size-11 place-items-center rounded-full bg-white text-[#102544] transition-transform duration-200 hover:scale-105 active:scale-95"
          >
            <svg viewBox="0 0 24 24" width="18" height="18" fill="currentColor" aria-hidden="true">
              <path d={paused ? "M8 5v14l11-7z" : "M7 5h4v14H7zM13 5h4v14h-4z"} />
            </svg>
          </button>
        )}
      </div>
      {children}
    </div>
  );
}

/** The packaging in its place, drawn once for every change. */
function Photo({ look, packs, scene, fonts, width, height }: { look: Look; packs: PackCode[]; scene: Exclude<SceneCode, "wall">; fonts: number; width: number; height: number }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const key = JSON.stringify([look, packs]);
  useEffect(() => {
    // The step itself comes first; the picture follows it.
    const stop = new AbortController();
    const timer = setTimeout(() => {
      const el = canvas.current;
      const fit = el && fitCanvas(el);
      if (!fit) return;
      const [ctx, w, h] = fit;
      const [seen, codes] = JSON.parse(key) as [Look, PackCode[]];
      const show = () => { el.style.opacity = "1"; };
      void photograph(ctx, w, h, seen, codes, scene, { signal: stop.signal, onFirst: show }).then((made) => {
        if (made || stop.signal.aborted) return;
        drawPack(ctx, w, h, seen, codes[0] ?? "box");
        show();
      });
    }, 60);
    return () => {
      clearTimeout(timer);
      stop.abort();
    };
  }, [key, scene, fonts, width, height]);
  return (
    <div role="img" aria-label={`براند ${look.name} ${scene === "studio" ? "في الاستوديو" : "في مكانه"}: ${packs.map((p) => PACKS[p].name).join("، ")}`} className="absolute inset-x-0 -bottom-6 top-0 wide:bottom-0">
      <canvas ref={canvas} aria-hidden="true" className="block size-full opacity-0 transition-opacity duration-500" />
    </div>
  );
}

/** One of the group. A tap brings it forward; the panel offers the same to a keyboard. */
function Standing({ place, look, fonts, index, onPick }: { place: Place; look: Look; fonts: number; index: number; onPick: ((pack: PackCode) => void) | undefined }) {
  const holder = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const key = JSON.stringify(look);
  const kind = JSON.stringify({ ...look, name: "" });
  const { x, y, w, h, code } = place;
  useEffect(() => {
    // Each in its own moment, and not for letters typed over at once: typing stays smooth on a slow phone.
    const timer = setTimeout(() => {
      const fit = canvas.current && fitCanvas(canvas.current);
      if (!fit) return;
      const [ctx, cw, ch] = fit;
      ctx.clearRect(0, 0, cw, ch);
      drawPlace(ctx, JSON.parse(key) as Look, place, cw, ch);
    }, 50 + index * 24);
    return () => { clearTimeout(timer); };
  }, [key, fonts, place, index]);
  useEffect(() => {
    if (holder.current) play(holder.current, [{ transform: "translateY(-46px) scale(.8,1.12)", opacity: 0 }, { transform: "translateY(0) scale(1.06,.93)", opacity: 1, offset: 0.6 }, { transform: "none" }], { duration: 560, delay: index * 85, easing: "cubic-bezier(.3,.7,.3,1)" });
  }, [kind, index]);
  return (
    <div ref={holder} className="pointer-events-none absolute origin-bottom" style={{ left: x, top: y, width: w, height: h }}>
      <canvas ref={canvas} aria-hidden="true" className="block size-full" />
      {onPick && <span aria-hidden="true" onClick={() => { onPick(code); }} className="pointer-events-auto absolute inset-y-[6%] start-1/2 w-[42%] translate-x-1/2 cursor-pointer" />}
    </div>
  );
}

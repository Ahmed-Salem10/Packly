import { useLayoutEffect, useRef, useState } from "react";
import { StudioMark, StudioWord } from "../../components/StudioLogo";
import { STUDIO_BOARD, STUDIO_MARK_AT, STUDIO_NAME_AT, STUDIO_PACKLY, STUDIO_TAG, STUDIO_TAG_AT } from "../../components/studioLetters";
import { calm, play } from "../../features/brand/stage";
import type { Pour } from "./introLiquid";
import { liquid } from "./introLiquid";
import { LEAVES, NAMED, POURS, QUIET, playScore } from "./introSound";

const SEEN = "packly:studio-intro";
/** Once for every visit, and never for people who asked for less movement. */
function due(): boolean {
  if (calm()) return false;
  try {
    if (sessionStorage.getItem(SEEN)) return false;
    sessionStorage.setItem(SEEN, "1");
    return true;
  } catch {
    return false;
  }
}

const NAVY = "#102544";
const FIRST = "#2fc98a";
/** The colours on the way in, each running into the one before it. The last wells up in the middle, with the logo in it. */
const ENTER: readonly Pour[] = ([["#ff6647", 35, 2.6, 1], ["#ffc53a", 160, -2.8, 1], ["#35bdf2", -70, 3, 1], ["#8a6bff", 200, -2.6, 0.6], ["#ff6647", 20, 2.2, 0.4], [NAVY, null, 1.6, 1]] as const)
  .map(([color, way, turn, to], i) => ({ color, way, turn, to, at: POURS[i] ?? 0, length: i < 3 ? 960 : i < 5 ? 1350 : 820 }));
/** And onto the page: the brand's wall wells up over the logo, and opens. */
const OPEN = 1250;
const COVERED = 580;
const leaving = (wall: string): readonly Pour[] => [
  { color: "#ff6647", way: null, turn: -1.4, at: 0, length: 640, to: 3.4 },
  { color: "#ffc53a", way: null, turn: -1.4, at: 60, length: 600, to: 3.4 },
  { color: wall, way: null, turn: -1.4, at: 120, length: 520, to: 3.6 },
  { color: null, way: null, turn: 1.4, at: COVERED - 60, length: OPEN - COVERED + 60, to: 3.6 },
];

/** How long the paint has been moving: from `SLOWS` on, less and less. */
const SLOWS = 1500;
const flowed = (ms: number) => {
  if (ms <= SLOWS) return ms;
  const rest = QUIET - SLOWS;
  const x = Math.min(1, (ms - SLOWS) / rest);
  return SLOWS + rest * (x - (x * x) / 2);
};

/**
 * Packly Studio on the way in: colours pour into each other like paint, the
 * logo comes up out of the middle of them, and then the brand's own wall wells
 * up over it and opens onto the page. Any key or tap goes straight to the page.
 */
export function Intro({ wall, onQuiet }: {
  wall: string;
  /** Called when the page may be drawn: once the logo stands still, or at once when nothing plays. */
  onQuiet: () => void;
}) {
  const [on, setOn] = useState(due);
  const root = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    if (!on) onQuiet();
  }, [on, onQuiet]);
  useLayoutEffect(() => {
    const el = root.current;
    if (!on || !el) return;
    const done = () => { setOn(false); };
    const moves: (Animation | null)[] = [];
    const move = (name: string, frames: Keyframe[], options: KeyframeAnimationOptions) => {
      const target = el.querySelector(`[data-part="${name}"]`);
      if (target) moves.push(play(target, frames, { fill: "both", ...options }));
    };
    // Out of the middle of the paint, a little too large, and then at rest.
    move("logo", [{ transform: "scale(0) rotate(-14deg)" }, { transform: "scale(1.1) rotate(3deg)", offset: 0.5 }, { transform: "scale(.97) rotate(-1deg)", offset: 0.74 }, { transform: "none" }], { duration: 900, delay: NAMED, easing: "ease-out" });
    // Written from right to left: the window opens one way while the words stand still.
    move("page", [{ transform: "translateX(100%)" }, { transform: "none" }], { duration: 560, delay: NAMED + 620, easing: "cubic-bezier(.5,0,.3,1)" });
    move("tag", [{ transform: "translateX(-100%)" }, { transform: "none" }], { duration: 560, delay: NAMED + 620, easing: "cubic-bezier(.5,0,.3,1)" });

    // Made here and not by React: a picture that was let go cannot be drawn on again.
    const sheet = () => {
      const canvas = document.createElement("canvas");
      canvas.className = "absolute inset-0 size-full";
      return canvas;
    };
    // One behind the logo, and one that comes over it at the end.
    const [under, over] = [sheet(), sheet()];
    el.prepend(under);
    el.append(over);
    const paint = liquid(under);
    const cover = liquid(over);
    paint?.draw(FIRST, ENTER, 0);
    const out = leaving(wall);
    const sound = playScore();
    let [start, before, left, quiet, frame] = [-1, 0, -1, false, 0];
    const step = (now: number) => {
      if (start < 0) start = now;
      const ms = now - start;
      const calmly = now - before < 60;
      before = now;
      if (left < 0) {
        // The paint slows down and stands still before the page is drawn, which would stop it anyway.
        if (ms < QUIET) paint?.draw(FIRST, ENTER, ms, flowed(ms));
        else if (!quiet) {
          quiet = true;
          paint?.draw(FIRST, ENTER, QUIET, flowed(QUIET));
          onQuiet();
        }
        // A slow phone may still be drawing the page: the logo waits for it.
        if (ms >= LEAVES && (calmly || ms > LEAVES + 1500)) {
          left = now;
          sound.open();
        }
      }
      if (left >= 0) {
        const gone = now - left;
        cover?.draw(null, out, gone);
        // The wall's colour is over everything: what is under it can go, and it opens.
        if (gone >= COVERED && el.dataset.open === undefined) {
          el.dataset.open = "";
          under.remove();
        }
        if (gone >= (cover ? OPEN : COVERED)) {
          done();
          return;
        }
      }
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    // Should the browser never draw, the page is not kept waiting.
    const late = setTimeout(done, 9000);
    window.addEventListener("keydown", done);
    return () => {
      clearTimeout(late);
      cancelAnimationFrame(frame);
      sound.stop();
      window.removeEventListener("keydown", done);
      for (const m of moves) m?.cancel();
      paint?.destroy();
      cover?.destroy();
      under.remove();
      over.remove();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- it plays once, with the wall it started with
  }, [on]);
  if (!on) return null;
  return (
    <div ref={root} data-intro="" aria-hidden="true" dir="ltr" onPointerDown={() => { setOn(false); }} className="group fixed inset-0 z-50 grid place-items-center overflow-hidden bg-[#102544] data-open:bg-transparent">
      <div data-part="logo" className="relative aspect-[618/134] w-[min(84vw,38rem)] will-change-transform group-data-open:invisible">
        <svg viewBox={STUDIO_BOARD} className="absolute inset-0 size-full overflow-visible">
          <g transform={STUDIO_MARK_AT}><StudioMark /></g>
          <g transform={STUDIO_NAME_AT}><path d={STUDIO_PACKLY} fill="#ffffff" /><StudioWord /></g>
        </svg>
        <div data-part="page" className="absolute inset-0 overflow-hidden will-change-transform">
          <svg data-part="tag" viewBox={STUDIO_BOARD} className="absolute inset-0 size-full will-change-transform"><path transform={STUDIO_TAG_AT} d={STUDIO_TAG} fill="#ffffff" /></svg>
        </div>
      </div>
    </div>
  );
}

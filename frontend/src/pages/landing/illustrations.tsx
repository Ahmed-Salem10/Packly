/**
 * Landing-page illustrations: vector packaging in one consistent style
 * (kraft board, white paper, the brand blues), drawn in SVG so they stay
 * sharp, weigh a few kilobytes, need no external images and are clearly
 * illustrations, not photographs of real products or factories.
 *
 * Isometric helpers use the 30° axes X = (cos 30°, sin 30°) and
 * Y = (-cos 30°, sin 30°).
 */
import { LogoMarkPaths } from "../../components/Logo";

const C = 0.866;

const KRAFT = { top: "#e7c49b", left: "#d6a774", right: "#c08e5a", tape: "#b98551", line: "#a8763f" };

type Pt = [number, number];
const add = (p: Pt, x: number, y: number): Pt => [p[0] + x, p[1] + y];
const poly = (...pts: Pt[]) => pts.map((p) => p.join(",")).join(" ");

/** The brand mark mapped onto a box face along the X axis (left face). */
function FaceMark({ at, size, flip = false }: { at: Pt; size: number; flip?: boolean }) {
  const k = size / 32;
  const m = flip ? `matrix(${C * k},${-0.5 * k},0,${k},${at[0]},${at[1]})` : `matrix(${C * k},${0.5 * k},0,${k},${at[0]},${at[1]})`;
  return (
    <g transform={m}>
      <LogoMarkPaths />
    </g>
  );
}

/** A closed shipping box; (x, y) is the top vertex of its lid. */
export function IsoBox({
  x,
  y,
  w,
  d,
  h,
  mark = false,
}: {
  x: number;
  y: number;
  w: number;
  d: number;
  h: number;
  mark?: boolean;
}) {
  const p0: Pt = [x, y];
  const p1 = add(p0, C * w, 0.5 * w);
  const p3 = add(p0, -C * d, 0.5 * d);
  const p2 = add(p1, -C * d, 0.5 * d);
  const down = (p: Pt) => add(p, 0, h);
  const t = Math.min(w, d) * 0.09;
  // Tape across the lid along X, through the middle of the depth.
  const a = add(p0, -C * (d / 2 - t), 0.5 * (d / 2 - t));
  const b = add(p0, -C * (d / 2 + t), 0.5 * (d / 2 + t));
  const tapeTop = poly(a, add(a, C * w, 0.5 * w), add(b, C * w, 0.5 * w), b);
  const ra = add(p1, -C * (d / 2 - t), 0.5 * (d / 2 - t));
  const rb = add(p1, -C * (d / 2 + t), 0.5 * (d / 2 + t));
  const tapeRight = poly(ra, rb, add(rb, 0, h * 0.42), add(ra, 0, h * 0.42));
  return (
    <g>
      <polygon points={poly(p3, p2, down(p2), down(p3))} fill={KRAFT.left} />
      <polygon points={poly(p2, p1, down(p1), down(p2))} fill={KRAFT.right} />
      <polygon points={poly(p0, p1, p2, p3)} fill={KRAFT.top} />
      <polygon points={tapeTop} fill={KRAFT.tape} opacity="0.55" />
      <polygon points={tapeRight} fill={KRAFT.tape} opacity="0.45" />
      <polyline points={poly(p3, p2, p1)} fill="none" stroke={KRAFT.line} strokeOpacity="0.35" strokeWidth="1" />
      {mark && <FaceMark at={add(p3, C * w * 0.34, 0.5 * w * 0.34 + h * 0.26)} size={Math.min(w, h) * 0.34} />}
    </g>
  );
}

/** A kraft paper bag with twisted handles; (x, y) is the front-left top corner. */
export function PaperBag({ x, y, w, h, mark = false }: { x: number; y: number; w: number; h: number; mark?: boolean }) {
  const g = w * 0.34; // side gusset
  return (
    <g>
      <path
        d={`M${x + w * 0.22} ${y + 2} C ${x + w * 0.22} ${y - h * 0.32}, ${x + w * 0.78} ${y - h * 0.32}, ${x + w * 0.78} ${y + 2}`}
        fill="none"
        stroke="#9c6a37"
        strokeWidth={Math.max(2, w * 0.035)}
        strokeLinecap="round"
      />
      <polygon points={poly([x + w, y], [x + w + g, y - g * 0.45], [x + w + g, y + h - g * 0.45], [x + w, y + h])} fill={KRAFT.right} />
      <polygon points={poly([x + w + g * 0.5, y - g * 0.22], [x + w + g * 0.5, y + h * 0.25], [x + w + g, y - g * 0.45])} fill="#b17f4c" opacity="0.5" />
      <rect x={x} y={y} width={w} height={h} fill={KRAFT.left} />
      <rect x={x} y={y} width={w} height={h * 0.07} fill={KRAFT.top} />
      <path
        d={`M${x + w * 0.3} ${y + 2} C ${x + w * 0.3} ${y - h * 0.26}, ${x + w * 0.86} ${y - h * 0.26}, ${x + w * 0.86} ${y + 2}`}
        fill="none"
        stroke="#b47c43"
        strokeWidth={Math.max(2, w * 0.035)}
        strokeLinecap="round"
      />
      {mark && (
        <g transform={`translate(${x + w / 2 - w * 0.17} ${y + h * 0.36}) scale(${(w * 0.34) / 32})`}>
          <LogoMarkPaths />
        </g>
      )}
    </g>
  );
}

/** A double-wall paper cup with a lid; (x, y) is the top-left of the lid. */
export function PaperCup({ x, y, w, h }: { x: number; y: number; w: number; h: number }) {
  const inset = w * 0.13;
  const lid = h * 0.14;
  return (
    <g>
      <path
        d={`M${x + w * 0.04} ${y + lid} L${x + inset} ${y + h} Q ${x + w / 2} ${y + h + w * 0.1} ${x + w - inset} ${y + h} L${x + w * 0.96} ${y + lid} Z`}
        fill={KRAFT.left}
      />
      <path d={`M${x + w * 0.62} ${y + lid} L${x + w - inset * 1.4} ${y + h} L${x + w - inset} ${y + h} L${x + w * 0.96} ${y + lid} Z`} fill={KRAFT.right} />
      <path
        d={`M${x + w * 0.07} ${y + lid + h * 0.3} L${x + w * 0.93} ${y + lid + h * 0.3} L${x + w * 0.89} ${y + lid + h * 0.62} L${x + w * 0.11} ${y + lid + h * 0.62} Z`}
        fill="#fff"
        opacity="0.9"
      />
      <g transform={`translate(${x + w / 2 - w * 0.13} ${y + lid + h * 0.33}) scale(${(w * 0.26) / 32})`}>
        <LogoMarkPaths />
      </g>
      <rect x={x} y={y + lid * 0.35} width={w} height={lid * 0.75} rx={lid * 0.3} fill="#1d2c40" />
      <ellipse cx={x + w / 2} cy={y + lid * 0.4} rx={w * 0.42} ry={lid * 0.42} fill="#2b3b52" />
    </g>
  );
}

/** A roll of food-wrap paper with a sheet pulled out; (x, y) is the roll's top-left. */
export function WrapRoll({ x, y, w, r }: { x: number; y: number; w: number; r: number }) {
  return (
    <g>
      <path d={`M${x + r} ${y + 2 * r} L${x + r - w * 0.18} ${y + 2 * r + w * 0.55} L${x + w * 0.82 + r} ${y + 2 * r + w * 0.55} L${x + w + r} ${y + 2 * r} Z`} fill="#f5efe4" />
      <path d={`M${x + r - w * 0.18} ${y + 2 * r + w * 0.55} L${x + w * 0.82 + r} ${y + 2 * r + w * 0.55}`} stroke="#d9cdb8" strokeWidth="1.2" />
      {[0.25, 0.5, 0.75].map((f) => (
        <circle key={f} cx={x + r + w * f - w * 0.09} cy={y + 2 * r + w * 0.3} r={w * 0.028} fill="#25b5ea" opacity="0.55" />
      ))}
      <rect x={x + r} y={y} width={w} height={2 * r} fill="#f7f2ea" />
      <rect x={x + r} y={y + 2 * r * 0.62} width={w} height={2 * r * 0.38} fill="#e9dfcf" />
      <ellipse cx={x + r + w} cy={y + r} rx={r * 0.55} ry={r} fill="#eadfcd" />
      <ellipse cx={x + r + w} cy={y + r} rx={r * 0.22} ry={r * 0.4} fill="#c79a66" />
      <ellipse cx={x + r} cy={y + r} rx={r * 0.55} ry={r} fill="#f9f5ee" />
    </g>
  );
}

/** A stand-up flexible pouch with a zip; (x, y) is the top-left corner. */
export function Pouch({ x, y, w, h }: { x: number; y: number; w: number; h: number }) {
  return (
    <g>
      <path
        d={`M${x} ${y + h * 0.04} Q ${x + w / 2} ${y - h * 0.02} ${x + w} ${y + h * 0.04} L${x + w * 1.04} ${y + h * 0.9} Q ${x + w / 2} ${y + h * 1.02} ${x - w * 0.04} ${y + h * 0.9} Z`}
        fill="#0789e8"
      />
      <path
        d={`M${x + w * 0.62} ${y + h * 0.03} L${x + w} ${y + h * 0.04} L${x + w * 1.04} ${y + h * 0.9} Q ${x + w * 0.86} ${y + h * 0.95} ${x + w * 0.7} ${y + h * 0.97} Z`}
        fill="#0676cc"
      />
      <rect x={x + w * 0.04} y={y + h * 0.12} width={w * 0.92} height={h * 0.025} fill="#ffffff" opacity="0.55" />
      <rect x={x + w * 0.16} y={y + h * 0.36} width={w * 0.68} height={h * 0.3} rx={w * 0.06} fill="#ffffff" />
      <rect x={x + w * 0.26} y={y + h * 0.45} width={w * 0.48} height={h * 0.035} rx="2" fill="#25b5ea" />
      <rect x={x + w * 0.26} y={y + h * 0.53} width={w * 0.32} height={h * 0.035} rx="2" fill="#cfe3f5" />
    </g>
  );
}

/** The hero composition: the five packaging types Packly sources, together. */
export function PackagingScene({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 560 440" className={className} aria-hidden="true" focusable="false">
      <defs>
        <linearGradient id="scene-blob" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#d6ecff" />
          <stop offset="1" stopColor="#bfe5fb" />
        </linearGradient>
        <radialGradient id="scene-shadow">
          <stop offset="0" stopColor="#102544" stopOpacity="0.18" />
          <stop offset="1" stopColor="#102544" stopOpacity="0" />
        </radialGradient>
      </defs>
      <path
        d="M120 92 C 190 20, 360 10, 452 72 C 540 130, 548 250, 500 330 C 452 410, 300 432, 190 404 C 90 378, 28 300, 40 214 C 50 152, 80 124, 120 92 Z"
        fill="url(#scene-blob)"
      />
      <ellipse cx="300" cy="394" rx="240" ry="24" fill="url(#scene-shadow)" />
      <PaperBag x={250} y={92} w={140} h={206} mark />
      <PaperCup x={414} y={178} w={86} h={156} />
      <IsoBox x={188} y={176} w={122} d={108} h={98} mark />
      <Pouch x={334} y={270} w={80} h={110} />
      <IsoBox x={474} y={306} w={58} d={52} h={44} />
      <WrapRoll x={36} y={352} w={78} r={13} />
    </svg>
  );
}

/** One packaging type, drawn on its own (category cards). */
export function CategoryArt({ code }: { code: string }) {
  return (
    <svg viewBox="0 0 160 142" className="h-full w-auto max-w-full" aria-hidden="true" focusable="false">
      <ellipse cx="80" cy="108" rx="54" ry="7" fill="#102544" opacity="0.07" />
      {code === "box" && <IsoBox x={84} y={22} w={66} d={56} h={52} mark />}
      {code === "bag" && <PaperBag x={52} y={34} w={50} h={74} mark />}
      {code === "cup" && <PaperCup x={56} y={20} w={48} h={86} />}
      {code === "food_wrap" && <WrapRoll x={14} y={36} w={104} r={18} />}
      {code === "flexible_packaging" && <Pouch x={54} y={18} w={54} h={86} />}
    </svg>
  );
}

/** A calm factory skyline for the manufacturer banner. */
export function FactoryArt({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 420 180" className={className} aria-hidden="true" focusable="false">
      <g fill="#ffffff">
        <rect x="70" y="96" width="300" height="70" opacity="0.92" />
        <polygon points="70,96 120,70 120,96 170,70 170,96 220,70 220,96 270,70 270,96" opacity="0.92" />
        <rect x="300" y="40" width="16" height="60" opacity="0.92" />
        <rect x="328" y="56" width="14" height="44" opacity="0.92" />
        <rect x="270" y="74" width="100" height="22" opacity="0.92" />
      </g>
      <g fill="#0789e8" opacity="0.55">
        {[90, 130, 170, 210, 250, 290, 330].map((x) => (
          <rect key={x} x={x} y="112" width="22" height="16" rx="2" />
        ))}
        {[90, 130, 170, 210, 250, 290, 330].map((x) => (
          <rect key={`b${x}`} x={x} y="136" width="22" height="16" rx="2" />
        ))}
      </g>
      <rect x="196" y="134" width="40" height="32" fill="#0676cc" opacity="0.7" />
      <g fill="#ffffff" opacity="0.35">
        <circle cx="40" cy="150" r="18" />
        <circle cx="392" cy="148" r="20" />
        <circle cx="24" cy="160" r="12" />
      </g>
      <rect x="0" y="164" width="420" height="16" fill="#ffffff" opacity="0.4" />
    </svg>
  );
}

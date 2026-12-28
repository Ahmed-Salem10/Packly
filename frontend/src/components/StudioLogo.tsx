import { useId } from "react";
import { cx } from "./ui";
import { STUDIO_FLOW, STUDIO_MARK, STUDIO_PACKLY, STUDIO_PAINT, STUDIO_STUDIO, STUDIO_WORD_AT } from "./studioLetters";

/**
 * Packly Studio: a P poured out of four colours, letting go of a drop, and the
 * name run together like paint. A logo of its own beside the official one
 * (`BrandLogo`), which stays untouched. Everything is outlines, so nothing
 * waits for a font. The same drawing for other uses is in
 * `public/brand/packly-studio.svg` and, for dark grounds, `-white.svg`.
 */
function Poured({ shape, colors }: { shape: string; colors: readonly (readonly [string, string])[] }) {
  const id = useId();
  return (
    <>
      <clipPath id={id}><path d={shape} /></clipPath>
      <g clipPath={`url(#${id})`}>{colors.map(([d, color]) => <path key={color} d={d} fill={color} />)}</g>
    </>
  );
}
export const StudioMark = () => <Poured shape={STUDIO_MARK} colors={STUDIO_FLOW} />;
/** "Studio" in its colours, where it stands beside "Packly". */
export const StudioWord = () => <g transform={STUDIO_WORD_AT}><Poured shape={STUDIO_STUDIO} colors={STUDIO_PAINT} /></g>;

/** For the header: it stands on any brand's own colour, so the mark has a white rim and the name one text colour. */
export function StudioLockup({ className }: { className?: string }) {
  return (
    <span role="img" aria-label="Packly Studio" dir="ltr" className={cx("inline-flex items-center gap-2 text-navy", className)}>
      <svg viewBox="-6 -4 108 122" aria-hidden="true" className="block h-11 w-auto shrink-0">
        <path d={STUDIO_MARK} fill="#ffffff" stroke="#ffffff" strokeWidth="11" strokeLinejoin="round" />
        <StudioMark />
      </svg>
      <svg viewBox="0 -82 682 108" fill="currentColor" aria-hidden="true" className="block h-[1.55rem] w-auto shrink-0">
        <path d={STUDIO_PACKLY} />
        <path d={STUDIO_STUDIO} transform={STUDIO_WORD_AT} />
      </svg>
    </span>
  );
}

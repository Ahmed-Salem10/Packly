import { cx } from "./ui";

/**
 * The official Packly logo: design-references/logo.png (a transparent mark),
 * with only its empty margin trimmed, served at 1x/2x/3x of a 40 px height.
 * Never recoloured or redrawn; the aspect ratio is fixed by width/height.
 */
const SRC = "/images/brand/packly-logo";

export function BrandLogo({ alt = "Packly", className }: { alt?: string; className?: string }) {
  return (
    <img
      src={`${SRC}-40.png`}
      srcSet={`${SRC}-40.png 1x, ${SRC}-80.png 2x, ${SRC}-120.png 3x`}
      alt={alt}
      width={37}
      height={40}
      decoding="async"
      className={cx("block h-10 w-auto shrink-0", className)}
    />
  );
}

/**
 * The official mark with the name "Packly" set beside it (a lockup). The
 * name stays in Latin letters, left to right, mark first, as on the
 * showcase packaging; the whole lockup is one image named "Packly".
 */
export function BrandLockup({ className }: { className?: string }) {
  return (
    <span role="img" aria-label="Packly" dir="ltr" className={cx("inline-flex items-center gap-2", className)}>
      <BrandLogo alt="" className="h-9" />
      <span aria-hidden="true" className="text-[1.625rem] font-bold leading-none tracking-[-0.03em] text-navy">
        Packly
      </span>
    </span>
  );
}

import { cx } from "./ui";

/**
 * The Packly mark: an isometric package cube. A three-tone blue ring (cyan
 * top, brand blue and deep blue sides) around a white box drawn as an
 * outline. Drawn in SVG (never a raster crop), so it stays sharp at every
 * size and reads on white and light-blue backgrounds. The same geometry is
 * in public/favicon.svg and public/brand/, and the illustrations reuse it.
 */
export function LogoMarkPaths() {
  return (
    <>
      <path d="M16 2 28.1 9 16 16 3.9 9z" fill="#25b5ea" />
      <path d="M3.9 9 16 16v14L3.9 23z" fill="#0789e8" />
      <path d="M16 16 28.1 9v14L16 30z" fill="#0676cc" />
      <path d="M16 7.4 23.5 11.7v8.6L16 24.6l-7.5-4.3v-8.6z" fill="#fff" />
      <path d="M16 7.4 23.5 11.7 16 16 8.5 11.7z" fill="#e3f3fd" />
      <path d="M8.5 11.7 16 16l7.5-4.3M16 16v8.6" fill="none" stroke="#0676cc" strokeWidth="1.9" strokeLinejoin="round" strokeLinecap="round" />
    </>
  );
}

export function LogoMark({ size = 32, className }: { size?: number; className?: string }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      aria-hidden="true"
      focusable="false"
      className={cx("shrink-0", className)}
    >
      <LogoMarkPaths />
    </svg>
  );
}

type LogoProps = {
  /** "full": mark and wordmark; "mark": the icon alone (compact layouts). */
  variant?: "full" | "mark";
  size?: "sm" | "md" | "lg";
  className?: string;
};

const SIZES = {
  sm: { mark: 30, text: "text-[1.375rem]" },
  md: { mark: 36, text: "text-[1.625rem]" },
  lg: { mark: 42, text: "text-[1.875rem]" },
} as const;

/** The Packly lockup. The wordmark stays in Latin letters, left to right. */
export function Logo({ variant = "full", size = "md", className }: LogoProps) {
  const s = SIZES[size];
  if (variant === "mark") {
    return (
      <span role="img" aria-label="Packly" className={cx("inline-flex", className)}>
        <LogoMark size={s.mark} />
      </span>
    );
  }
  return (
    <span
      role="img"
      aria-label="Packly"
      dir="ltr"
      className={cx("inline-flex items-center gap-2", className)}
    >
      <LogoMark size={s.mark} />
      <span
        aria-hidden="true"
        className={cx("font-bold leading-none tracking-[-0.03em] text-navy", s.text)}
      >
        Packly
      </span>
    </span>
  );
}

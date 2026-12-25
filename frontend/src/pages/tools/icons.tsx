/** Icons only the design studio needs, on the same grid as the rest. */
import type { SVGProps } from "react";

type IconProps = SVGProps<SVGSVGElement> & { size?: number };
const icon = (d: string) =>
  function StudioIcon({ size = 20, ...rest }: IconProps) {
    return (
      <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" {...rest}>
        <path d={d} />
      </svg>
    );
  };

export const MinusIcon = icon("M5 12h14");
export const FitIcon = icon("M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5");
export const LockIcon = icon("M6 11h12v9H6zM8 11V8a4 4 0 0 1 8 0v3");
export const UnlockIcon = icon("M6 11h12v9H6zM8 11V8a4 4 0 0 1 7.5-2");
export const GroupIcon = icon("M4 4h9v9H4zM11 11h9v9h-9zM2 2h2M20 2h2M2 22h2M20 22h2");
export const UngroupIcon = icon("M3 3h8v8H3zM13 13h8v8h-8zM15 5l4 4M19 5l-4 4");
export const FlipXIcon = icon("M12 3v18M8 7L3 17h5zM16 7l5 10h-5z");
export const FlipYIcon = icon("M3 12h18M7 8L17 3v5zM7 16l10 5v-5z");
export const AlignLeftIcon = icon("M4 3v18M8 7h12M8 7v4h12V7M8 14h7v4H8z");
export const AlignCenterIcon = icon("M12 3v3M12 10v4M12 18v3M5 6h14v4H5zM8 14h8v4H8z");
export const AlignRightIcon = icon("M20 3v18M4 7h12v4H4zM9 14h7v4H9z");
export const AlignTopIcon = icon("M3 4h18M7 8h4v12H7zM14 8h4v7h-4z");
export const AlignMiddleIcon = icon("M3 12h3M10 12h4M18 12h3M6 5h4v14H6zM14 8h4v8h-4z");
export const AlignBottomIcon = icon("M3 20h18M7 4h4v12H7zM14 9h4v7h-4z");
export const SpreadXIcon = icon("M4 4v16M20 4v16M9 8h6v8H9z");
export const SpreadYIcon = icon("M4 4h16M4 20h16M8 9h8v6H8z");
export const FrontIcon = icon("M9 9h11v11H9zM5 15H4V4h11v1");
export const BackwardIcon = icon("M4 4h11v11H4zM19 9h1v11H9v-1");
export const KeyboardIcon = icon("M3 6h18v12H3zM7 10h.01M11 10h.01M15 10h.01M7 14h10M18 10h.01");
export const HistoryIcon = icon("M4 12a8 8 0 1 0 2.5-5.8L4 8.5M4 4v4.5h4.5M12 8v4.5l3 1.8");
export const CheckListIcon = icon("M4 6l1.5 1.5L8 5M4 12l1.5 1.5L8 11M4 18l1.5 1.5L8 17M12 6h8M12 12h8M12 18h8");
export const CubeIcon = icon("M12 3l8 4.5v9L12 21l-8-4.5v-9zM4 7.5l8 4.5 8-4.5M12 12v9");
export const PaletteIcon = icon("M12 3a9 9 0 1 0 0 18c1.6 0 2-1 1.6-2.2-.5-1.6.6-2.8 2.2-2.8H18a3 3 0 0 0 3-3c0-5.5-4-10-9-10zM7.5 12h.01M10 7.5h.01M15 7.5h.01");
export const SlidersIcon = icon("M4 7h10M18 7h2M4 17h2M10 17h10M16 5v4M8 15v4");
export const UploadIcon = icon("M12 16V4M7 9l5-5 5 5M4 16v4h16v-4");
export const SparkIcon = icon("M12 3c1 5 4 8 9 9-5 1-8 4-9 9-1-5-4-8-9-9 5-1 8-4 9-9z");

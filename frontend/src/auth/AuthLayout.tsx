import type { ReactNode } from "react";
import { Link } from "react-router";
import { BrandLockup } from "../components/BrandLogo";
import { BoxIcon, CheckIcon } from "../components/icons";

/** What the blue panel says next to one authentication screen. */
export type AuthAside = {
  headline: string;
  text: string;
  benefits: readonly [string, string, string];
};

/**
 * The shell of every authentication screen: a white form panel and a blue
 * Packly panel. Physically the form is on the left and the blue panel on the
 * right (as in the reference); in the DOM the form comes first, so keyboard
 * and screen-reader order reach it before the marketing copy, and on narrow
 * screens the blue panel follows the form as a compact section.
 */
export function AuthLayout({
  aside,
  children,
  footer,
}: {
  aside: AuthAside;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <main className="grid min-h-dvh bg-surface-lowest md:grid-cols-2">
      <div className="flex flex-col px-5 py-6 sm:px-8 md:order-2 md:min-h-dvh md:px-10 md:py-10 lg:px-16">
        <Link to="/" aria-label="Packly، الصفحة الرئيسية" className="self-start rounded-control">
          <BrandLockup />
        </Link>
        <div className="flex flex-1 flex-col justify-center py-8 md:py-10 md:max-lg:portrait:justify-start md:max-lg:portrait:pt-[12vh]">
          <div className="mx-auto flex w-full max-w-[25rem] flex-col gap-6 [&_button]:shadow-none [&_p]:text-pretty">
            {children}
            {footer && (
              <div className="flex flex-col items-center gap-2 border-t border-outline-variant pt-5 text-center text-body-sm text-on-surface-variant">
                {footer}
              </div>
            )}
          </div>
        </div>
      </div>

      <aside
        aria-label="لماذا Packly"
        className="relative isolate overflow-hidden bg-gradient-to-br from-[#084a82] via-primary to-[#0a6db8] px-5 py-10 text-white sm:px-8 md:order-1 md:flex md:min-h-dvh md:flex-col md:justify-center md:px-10 md:max-lg:portrait:justify-start md:max-lg:portrait:pt-[calc(12vh+4.75rem)] lg:px-16"
      >
        {/* Decoration: a cyan glow and one large faint box outline (md and up only,
            kept clear of the copy). White text keeps 4.67:1 or more even over the
            lightest stop (the main blue, #066fc2) with the full 12% glow on it. */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -end-24 -top-24 -z-10 size-80 rounded-full bg-brand-cyan/12 blur-3xl"
        />
        <BoxIcon
          size={340}
          strokeWidth={0.6}
          className="pointer-events-none absolute -bottom-16 -start-20 -z-10 hidden text-white/10 md:block"
        />
        <div className="mx-auto flex w-full max-w-[30rem] flex-col gap-5 md:gap-6">
          <p className="text-[1.625rem] font-bold leading-[1.35] text-balance sm:text-[2rem] lg:text-[2.5rem]">
            {aside.headline}
          </p>
          <p className="text-[1rem] leading-8 text-pretty text-white lg:text-[1.0625rem]">{aside.text}</p>
          <ul className="flex flex-col gap-3.5 pt-1">
            {aside.benefits.map((b) => (
              <li key={b} className="flex items-center gap-3 text-[1rem] font-semibold">
                <span className="grid size-7 shrink-0 place-items-center rounded-full bg-white/15 ring-1 ring-white/25">
                  <CheckIcon size={16} strokeWidth={2.25} />
                </span>
                {b}
              </li>
            ))}
          </ul>
        </div>
      </aside>
    </main>
  );
}

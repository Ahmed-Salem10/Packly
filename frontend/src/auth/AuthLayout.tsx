import type { ReactNode } from "react";
import { Link } from "react-router";
import { BrandLockup } from "../components/BrandLogo";

/** The shell of the sign-in and registration pages: the logo over one card. */
export function AuthLayout({ children, footer }: { children: ReactNode; footer?: ReactNode }) {
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-7 bg-surface px-4 pb-24 pt-10">
      <Link to="/" aria-label="Packly، الصفحة الرئيسية" className="rounded-control">
        <BrandLockup />
      </Link>
      <div className="flex w-full max-w-[28rem] flex-col gap-6 rounded-[1.25rem] border border-outline-variant bg-surface-lowest px-5 py-8 shadow-[var(--shadow-card)] sm:px-9">
        {children}
      </div>
      {footer && (
        <div className="flex flex-col items-center gap-2 text-center text-body-sm text-on-surface-variant">{footer}</div>
      )}
    </main>
  );
}

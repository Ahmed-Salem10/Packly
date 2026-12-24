import { Outlet } from "react-router";
import type { Me } from "../api/http";
import { BrandLockup } from "../components/BrandLogo";
import { ThemeButton, UserMenu } from "./AppShell";
import { SessionExpiredDialog } from "./SessionExpiredDialog";

/** Setting up a new account: one card on a clear page, without the app's menu. */
export function OnboardingShell({ me }: { me: Me }) {
  return (
    <div className="flex min-h-dvh flex-col bg-surface">
      <header className="flex h-header items-center gap-3 px-4 sm:px-8">
        <BrandLockup />
        <div className="flex-1" />
        <ThemeButton />
        <UserMenu me={me} />
      </header>
      <main id="main" className="flex flex-1 flex-col items-center justify-center gap-6 px-4 pb-24 pt-4">
        <Outlet />
      </main>
      <SessionExpiredDialog previousUserId={me.user.id} />
    </div>
  );
}

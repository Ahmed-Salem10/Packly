import { Suspense, lazy } from "react";
import { Navigate, useLocation } from "react-router";
import { SessionError } from "../api/http";
import { useAuth } from "../auth/AuthProvider";
import { messageFor } from "../lib/messages";
import { CheckingScreen, UnavailableScreen } from "../pages/StatusScreens";
import { AppShell } from "./AppShell";
import { OnboardingShell } from "./OnboardingShell";
import { useMe } from "./useMe";

// The public landing page loads on its own, only for signed-out visitors.
const LandingPage = lazy(async () => ({
  default: (await import("../pages/landing/LandingPage")).LandingPage,
}));

/** Every route below needs a session; the server decides, never the client. */
export function Protected() {
  const { status, expired, loggedOut } = useAuth();
  const location = useLocation();
  const me = useMe();

  if (status === "checking") return <CheckingScreen />;
  if (status === "unavailable") return <UnavailableScreen />;
  if (status === "signed_out" && !expired) {
    // `/` is the public landing page, except right after this tab's own
    // logout (sign-in again is what that tab needs).
    if (location.pathname === "/" && !loggedOut) {
      return (
        <Suspense fallback={<CheckingScreen />}>
          <LandingPage />
        </Suspense>
      );
    }
    const next = location.pathname + location.search;
    // After this tab's own logout there is nothing to return to.
    const target = loggedOut || next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
    return <Navigate to={target} replace />;
  }
  // Setting up a new account has its own page, without the menu.
  if (me.data && location.pathname === "/welcome") return <OnboardingShell me={me.data} />;
  if (me.data) return <AppShell me={me.data} />;
  if (me.isError && !(me.error instanceof SessionError && me.error.result.kind === "signed_out")) {
    return <UnavailableScreen message={messageFor(me.error)} />;
  }
  return <CheckingScreen />;
}

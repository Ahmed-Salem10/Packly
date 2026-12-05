import { Navigate, useLocation } from "react-router";
import { SessionError } from "../api/http";
import { useAuth } from "../auth/AuthProvider";
import { messageFor } from "../lib/messages";
import { CheckingScreen, UnavailableScreen } from "../pages/StatusScreens";
import { AppShell } from "./AppShell";
import { useMe } from "./useMe";

/** Every route below needs a session; the server decides, never the client. */
export function Protected() {
  const { status, expired, loggedOut } = useAuth();
  const location = useLocation();
  const me = useMe();

  if (status === "checking") return <CheckingScreen />;
  if (status === "unavailable") return <UnavailableScreen />;
  if (status === "signed_out" && !expired) {
    const next = location.pathname + location.search;
    // After this tab's own logout there is nothing to return to.
    const target = loggedOut || next === "/" ? "/login" : `/login?next=${encodeURIComponent(next)}`;
    return <Navigate to={target} replace />;
  }
  if (me.data) return <AppShell me={me.data} />;
  if (me.isError && !(me.error instanceof SessionError && me.error.result.kind === "signed_out")) {
    return <UnavailableScreen message={messageFor(me.error)} />;
  }
  return <CheckingScreen />;
}

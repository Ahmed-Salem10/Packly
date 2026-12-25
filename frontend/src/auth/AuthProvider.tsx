/**
 * Session state for the React tree. Start-up follows design 8.3: refresh
 * first; `ok` → load /v1/me, `signed_out` → sign-in, `transient` → retry
 * screen. A sign-out that this tab did not ask for (expired session, or a
 * sign-out in another tab) opens the sign-in dialog over the current page.
 */
import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { createContext, use, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { session } from "./session";
import { dropAllDrafts } from "../features/designs/recovery";

export type AuthStatus = "checking" | "signed_in" | "signed_out" | "unavailable";

interface AuthContextValue {
  status: AuthStatus;
  /** True after a sign-out this tab did not request: shows the sign-in dialog. */
  expired: boolean;
  /** True after this tab's own logout: sign-in opens without a return target. */
  loggedOut: boolean;
  /** Call after verify/register stored a token. */
  signedIn: () => void;
  logout: () => Promise<boolean>;
  logoutAll: () => Promise<boolean>;
  retry: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [status, setStatus] = useState<AuthStatus>("checking");
  const [expired, setExpired] = useState(false);
  const [loggedOut, setLoggedOut] = useState(false);
  const leaving = useRef(false); // this tab is signing out on purpose
  const statusRef = useRef(status);
  useEffect(() => {
    statusRef.current = status;
  }, [status]);

  const start = useCallback(() => {
    void session.refreshAccessToken().then((result) => {
      setStatus(result.kind === "ok" ? "signed_in" : result.kind === "signed_out" ? "signed_out" : "unavailable");
    });
  }, []);

  // Start-up (design 8.3): one refresh decides the initial state.
  useEffect(start, [start]);

  useEffect(
    () =>
      session.onSignedOut(() => {
        if (!leaving.current && statusRef.current === "signed_in") {
          // Not asked for here: keep the page (same account's data) under the
          // sign-in dialog. SessionExpiredDialog clears it if another account
          // signs in.
          setExpired(true);
        } else {
          queryClient.clear();
          if (leaving.current) {
            dropAllDrafts();
            setLoggedOut(true);
          }
        }
        setStatus("signed_out");
      }),
    [queryClient],
  );

  const value = useMemo<AuthContextValue>(
    () => ({
      status,
      expired,
      loggedOut,
      signedIn: () => {
        leaving.current = false;
        setExpired(false);
        setLoggedOut(false);
        setStatus("signed_in");
        void queryClient.invalidateQueries();
      },
      logout: async () => {
        leaving.current = true;
        const ok = await session.logout();
        if (!ok) leaving.current = false;
        return ok;
      },
      logoutAll: async () => {
        leaving.current = true;
        const ok = await session.logoutAll();
        if (!ok) leaving.current = false;
        return ok;
      },
      retry: () => {
        setStatus("checking");
        start();
      },
    }),
    [status, expired, loggedOut, queryClient, start],
  );

  return <AuthContext value={value}>{children}</AuthContext>;
}

export function useAuth(): AuthContextValue {
  const value = use(AuthContext);
  if (!value) throw new Error("useAuth outside AuthProvider");
  return value;
}

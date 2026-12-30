import { useEffect, useRef } from "react";
import { useLocation } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import { track } from "./analytics";

const PUBLIC = new Set(["/", "/login", "/register", "/privacy", "/start"]);

/**
 * One `page_view` per page the visitor really sees. Moving inside the app
 * loads no document, so the router tells; the stops on the way of a redirect
 * (`/` when signed in, a private page when signed out) are not pages.
 */
export function usePageTracking(): void {
  const { pathname } = useLocation();
  const { status, expired, loggedOut } = useAuth();
  const last = useRef<string | null>(null);

  const passing =
    status === "signed_in"
      ? pathname === "/" || pathname === "/login" || pathname === "/register"
      : status === "signed_out" && !expired && (!PUBLIC.has(pathname) || (pathname === "/" && loggedOut));

  useEffect(() => {
    if (status === "checking" || passing || last.current === pathname) return;
    last.current = pathname;
    track("page_view");
  }, [status, passing, pathname]);

  const wasOut = useRef(false);
  useEffect(() => {
    if (loggedOut && !wasOut.current) track("logout");
    wasOut.current = loggedOut;
  }, [loggedOut]);

  // Links that leave the app, wherever they are on the page.
  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      const link = event.target instanceof Element ? event.target.closest("a") : null;
      const href = link?.getAttribute("href") ?? "";
      if (href.startsWith("https://wa.me/")) track("whatsapp_click");
      else if (href.startsWith("/v1/auth/google/start")) track("google_sign_in_click", { method: "google" });
    };
    document.addEventListener("click", onClick, true);
    return () => { document.removeEventListener("click", onClick, true); };
  }, []);
}

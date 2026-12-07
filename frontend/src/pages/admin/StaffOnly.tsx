import type { ReactNode } from "react";
import { useCachedMe } from "../../app/useMe";
import { NotFoundPage } from "../NotFoundPage";

/**
 * Staff pages for staff only. A convenience, not a control: the server
 * answers 403 to anyone else, and this renders the not-found page instead
 * of showing anything (Step 2.7 design 6).
 */
export function StaffOnly({ children }: { children: ReactNode }) {
  const me = useCachedMe();
  if (!me) return null;
  if (!me.staff) return <NotFoundPage />;
  return <>{children}</>;
}

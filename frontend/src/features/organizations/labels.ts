import type { OrgType, Role } from "../../api/http";

/** Arabic terms (Part C, O10). */
export const ROLE_LABEL: Record<Role, string> = {
  owner: "مالك",
  member: "عضو",
  viewer: "مشاهدة فقط",
};

export const TYPE_LABEL: Record<OrgType, string> = {
  buyer: "مشتري / علامة تجارية",
  factory: "مصنع",
  staff: "فريق Packly",
};

const LAST_ORG = "packly.lastOrg";

/**
 * The organization this browser opened last: a navigation preference only.
 * It grants nothing; the server checks the membership on every request, and
 * the id is used only if `/v1/me` still lists it.
 */
export function rememberOrg(orgId: string): void {
  try {
    localStorage.setItem(LAST_ORG, orgId);
  } catch {
    /* storage disabled: not needed */
  }
}

export function lastOrg(): string | null {
  try {
    return localStorage.getItem(LAST_ORG);
  } catch {
    return null;
  }
}

/** Forget the remembered organization if it is `orgId` (after leaving it). */
export function forgetOrg(orgId: string): void {
  try {
    if (localStorage.getItem(LAST_ORG) === orgId) localStorage.removeItem(LAST_ORG);
  } catch {
    /* storage disabled: nothing remembered */
  }
}

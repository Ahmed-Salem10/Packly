import type { Me, OrgType, Role } from "../../api/http";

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

/**
 * What this user may still create: a brand owner has one organization only, so
 * owning a buyer rules out everything and owning a factory rules out a buyer.
 * Memberships by invitation do not count. The server decides.
 */
export function creatableTypes(memberships: Me["memberships"]): ("buyer" | "factory")[] {
  const owned = memberships.filter((m) => m.role === "owner").map((m) => m.organization.type);
  if (owned.includes("buyer")) return [];
  return owned.includes("factory") ? ["factory"] : ["buyer", "factory"];
}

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

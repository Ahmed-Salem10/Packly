import type { ComponentType } from "react";
import type { OrgType, Role } from "../api/http";
import { BuildingIcon, HomeIcon, MailIcon, SettingsIcon, UsersIcon } from "../components/icons";

export interface NavItem {
  to: string;
  label: string;
  Icon: ComponentType<{ size?: number }>;
  end?: boolean;
}

/**
 * Navigation for the active organization, or the start page without one.
 * Invitations are listed for owners only; the server enforces it anyway.
 */
export function navFor(orgId: string | null, role?: Role, type?: OrgType): NavItem[] {
  if (orgId === null) return [{ to: "/welcome", label: "البداية", Icon: HomeIcon, end: true }];
  const base = `/o/${orgId}`;
  const invitations = role === "owner" ? [{ to: `${base}/invitations`, label: "الدعوات", Icon: MailIcon }] : [];
  // The staff team (Step 2.7): its members and, for staff owners, invitations.
  if (type === "staff") return [{ to: `${base}/members`, label: "أعضاء الفريق", Icon: UsersIcon }, ...invitations];
  return [
    { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
    { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon },
    ...invitations,
    { to: `${base}/settings`, label: "ملف المنشأة", Icon: SettingsIcon },
  ];
}

/** The staff section, for platform staff only (`/v1/me.staff`; the server checks). */
export function staffNav(staffOrgId: string): NavItem[] {
  return [
    { to: "/admin/organizations", label: "المنشآت", Icon: BuildingIcon },
    { to: `/o/${staffOrgId}/members`, label: "الفريق", Icon: UsersIcon },
  ];
}

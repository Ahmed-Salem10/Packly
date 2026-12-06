import type { ComponentType } from "react";
import type { Role } from "../api/http";
import { HomeIcon, MailIcon, SettingsIcon, UsersIcon } from "../components/icons";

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
export function navFor(orgId: string | null, role?: Role): NavItem[] {
  if (orgId === null) return [{ to: "/welcome", label: "البداية", Icon: HomeIcon, end: true }];
  const base = `/o/${orgId}`;
  return [
    { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
    { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon },
    ...(role === "owner" ? [{ to: `${base}/invitations`, label: "الدعوات", Icon: MailIcon }] : []),
    { to: `${base}/settings`, label: "ملف المنشأة", Icon: SettingsIcon },
  ];
}

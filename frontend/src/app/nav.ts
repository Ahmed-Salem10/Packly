import type { ComponentType } from "react";
import { HomeIcon, SettingsIcon, UsersIcon } from "../components/icons";

export interface NavItem {
  to: string;
  label: string;
  Icon: ComponentType<{ size?: number }>;
  end?: boolean;
}

/** Navigation for the active organization, or the start page without one. */
export function navFor(orgId: string | null): NavItem[] {
  if (orgId === null) return [{ to: "/welcome", label: "البداية", Icon: HomeIcon, end: true }];
  const base = `/o/${orgId}`;
  return [
    { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
    { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon },
    { to: `${base}/settings`, label: "ملف المنشأة", Icon: SettingsIcon },
  ];
}

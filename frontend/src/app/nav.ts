import type { ComponentType } from "react";
import type { OrgType, Role } from "../api/http";
import {
  BuildingIcon,
  FactoryIcon,
  FileIcon,
  HomeIcon,
  ImageIcon,
  LayersIcon,
  ListIcon,
  MailIcon,
  SettingsIcon,
  ShieldIcon,
  UsersIcon,
} from "../components/icons";

export interface NavItem {
  to: string;
  label: string;
  Icon: ComponentType<{ size?: number }>;
  end?: boolean;
  /** A count shown after the label (the staff verification queue). */
  count?: number | undefined;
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
  // Phase 4 (requirements 12): factory self-service.
  if (type === "factory") {
    return [
      { to: base, label: "لوحة المصنع", Icon: HomeIcon, end: true },
      // Phase 5, Step 5.2: invitations to quote.
      { to: `${base}/rfq-invitations`, label: "طلبات التسعير الواردة", Icon: FileIcon },
      // Step 5.3: orders.
      { to: `${base}/orders`, label: "الطلبات", Icon: ListIcon },
      { to: `${base}/factory/profile`, label: "ملف المصنع", Icon: FactoryIcon },
      { to: `${base}/factory/products`, label: "المنتجات والخدمات", Icon: LayersIcon },
      { to: `${base}/factory/gallery`, label: "معرض الصور", Icon: ImageIcon },
      { to: `${base}/factory/verification`, label: "المستندات والتوثيق", Icon: ShieldIcon },
      { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon },
      ...invitations,
      { to: `${base}/settings`, label: "إعدادات المنشأة", Icon: SettingsIcon },
    ];
  }
  return [
    { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
    // Phase 5: the buyer's RFQs (buyer organizations only).
    ...(type === "buyer"
      ? [
          { to: `${base}/rfqs`, label: "طلبات التسعير", Icon: FileIcon },
          // Step 5.3: orders.
          { to: `${base}/orders`, label: "الطلبات", Icon: ListIcon },
        ]
      : []),
    { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon },
    ...invitations,
    { to: `${base}/settings`, label: "ملف المنشأة", Icon: SettingsIcon },
  ];
}

/** The staff section, for platform staff only (`/v1/me.staff`; the server checks). */
export function staffNav(staffOrgId: string, queueCount?: number): NavItem[] {
  return [
    { to: "/admin/organizations", label: "المنشآت", Icon: BuildingIcon },
    { to: "/admin/verification", label: "قائمة التوثيق", Icon: ShieldIcon, count: queueCount },
    { to: "/admin/sourcing", label: "دعم الطلبات والأوامر", Icon: FileIcon },
    { to: "/admin/vocabulary", label: "القوائم المرجعية", Icon: ListIcon, end: true },
    { to: "/admin/vocabulary/unmapped", label: "قيم قديمة غير مربوطة", Icon: FileIcon },
    { to: `/o/${staffOrgId}/members`, label: "الفريق", Icon: UsersIcon },
  ];
}

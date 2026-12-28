import type { ComponentType } from "react";
import type { OrgType, Role } from "../api/http";
import {
  BrushIcon,
  BuildingIcon,
  ChartIcon,
  FactoryIcon,
  FileIcon,
  HomeIcon,
  ImageIcon,
  LayersIcon,
  ListIcon,
  MailIcon,
  PaletteIcon,
  PlusIcon,
  SettingsIcon,
  ShieldIcon,
  TagIcon,
  UsersIcon,
} from "../components/icons";

export interface NavItem {
  to: string;
  label: string;
  Icon: ComponentType<{ size?: number }>;
  end?: boolean;
  /** The sidebar heading this item sits under; none for the home page. */
  group?: string;
  /** A count shown after the label, and what it counts (for screen readers). */
  count?: number | undefined;
  countLabel?: string | undefined;
}

const WORK = "العمل";
const FACTORY = "المصنع";
const ORGANIZATION = "المنشأة";

/**
 * Navigation for the active organization, or the start page without one.
 * Invitations are listed for owners only; the server enforces it anyway.
 */
export function navFor(orgId: string | null, role?: Role, type?: OrgType): NavItem[] {
  if (orgId === null) return [{ to: "/welcome", label: "البداية", Icon: HomeIcon, end: true }];
  const base = `/o/${orgId}`;
  const invitations = role === "owner" ? [{ to: `${base}/invitations`, label: "الدعوات", Icon: MailIcon, group: ORGANIZATION }] : [];
  // The staff team (Step 2.7): its members and, for staff owners, invitations.
  if (type === "staff") return [{ to: `${base}/members`, label: "أعضاء الفريق", Icon: UsersIcon }, ...invitations];
  // Phase 4 (requirements 12): factory self-service.
  if (type === "factory") {
    return [
      { to: base, label: "لوحة المصنع", Icon: HomeIcon, end: true },
      // Phase 5, Step 5.2: invitations to quote.
      { to: `${base}/rfq-invitations`, label: "طلبات التسعير الواردة", Icon: FileIcon, group: WORK },
      // Step 5.3: orders.
      { to: `${base}/orders`, label: "أوامر الشراء", Icon: ListIcon, group: WORK },
      { to: `${base}/factory/profile`, label: "ملف المصنع", Icon: FactoryIcon, group: FACTORY },
      { to: `${base}/factory/products`, label: "المنتجات والخدمات", Icon: LayersIcon, group: FACTORY },
      { to: `${base}/factory/gallery`, label: "معرض الصور", Icon: ImageIcon, group: FACTORY },
      { to: `${base}/factory/verification`, label: "المستندات والتوثيق", Icon: ShieldIcon, group: FACTORY },
      { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon, group: ORGANIZATION },
      ...invitations,
      { to: `${base}/settings`, label: "إعدادات المنشأة", Icon: SettingsIcon, group: ORGANIZATION },
    ];
  }
  return [
    { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
    // Phase 5: the buyer's RFQs (buyer organizations only).
    ...(type === "buyer"
      ? [
          { to: `${base}/rfqs`, label: "طلبات التسعير", Icon: FileIcon, group: WORK },
          // Step 5.3: orders.
          { to: `${base}/quotes`, label: "عروض الأسعار", Icon: TagIcon, group: WORK },
          // The factory directory is for members and owners.
          ...(role !== "viewer" ? [{ to: `${base}/factories`, label: "المصانع", Icon: FactoryIcon, group: WORK }] : []),
          { to: `${base}/orders`, label: "أوامر الشراء", Icon: ListIcon, group: WORK },
          { to: `${base}/tools`, label: "الأدوات", Icon: BrushIcon, group: WORK },
          // Makes a brand and saves it to the organization, so not for viewers.
          ...(role !== "viewer" ? [{ to: "/start", label: "شكّل براندك", Icon: PaletteIcon, group: WORK }] : []),
        ]
      : []),
    { to: `${base}/members`, label: "الأعضاء", Icon: UsersIcon, group: ORGANIZATION },
    ...invitations,
    { to: `${base}/settings`, label: "ملف المنشأة", Icon: SettingsIcon, group: ORGANIZATION },
  ];
}

/** Consecutive items with the same heading, in menu order. */
export function groupNav(items: NavItem[]): { group: string | undefined; items: NavItem[] }[] {
  const groups: { group: string | undefined; items: NavItem[] }[] = [];
  for (const item of items) {
    const last = groups.at(-1);
    if (last && last.group === item.group) last.items.push(item);
    else groups.push({ group: item.group, items: [item] });
  }
  return groups;
}

/** Where a buyer starts a request; viewers cannot create one (the server checks). */
export function newRequestPath(orgId: string | null, role?: Role, type?: OrgType): string | null {
  return orgId !== null && type === "buyer" && role !== undefined && role !== "viewer" ? `/o/${orgId}/rfqs/new` : null;
}

/** The phone bottom bar: the few places used most, with short labels. */
export function bottomNavFor(orgId: string | null, role?: Role, type?: OrgType): NavItem[] {
  if (orgId === null) return [];
  const base = `/o/${orgId}`;
  if (type === "buyer") {
    const create = newRequestPath(orgId, role, type);
    return [
      { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
      { to: `${base}/rfqs`, label: "التسعير", Icon: FileIcon },
      ...(create ? [{ to: create, label: "طلب جديد", Icon: PlusIcon }] : []),
      { to: `${base}/quotes`, label: "العروض", Icon: TagIcon },
      { to: `${base}/orders`, label: "الأوامر", Icon: ListIcon },
    ];
  }
  if (type === "factory") {
    return [
      { to: base, label: "الرئيسية", Icon: HomeIcon, end: true },
      { to: `${base}/rfq-invitations`, label: "الواردة", Icon: MailIcon },
      { to: `${base}/orders`, label: "الأوامر", Icon: ListIcon },
      { to: `${base}/factory/products`, label: "المنتجات", Icon: LayersIcon },
      { to: `${base}/factory/profile`, label: "المصنع", Icon: FactoryIcon },
    ];
  }
  return [];
}

/** The same items with the unread messages beside the orders. */
export function withUnread(items: NavItem[], unread: number | undefined): NavItem[] {
  return items.map((i) => (i.to.endsWith("/orders") ? { ...i, count: unread, countLabel: "رسالة جديدة" } : i));
}

/** The staff section, for platform staff only (`/v1/me.staff`; the server checks). */
export function staffNav(staffOrgId: string, queueCount?: number, role?: Role): NavItem[] {
  return [
    // Every order and its value: the owner's, not the whole team's.
    ...(role === "owner" ? [{ to: "/admin/activity", label: "متابعة العمل", Icon: ChartIcon }] : []),
    { to: "/admin/organizations", label: "المنشآت", Icon: BuildingIcon },
    { to: "/admin/verification", label: "قائمة التوثيق", Icon: ShieldIcon, count: queueCount, countLabel: "طلب بانتظار المراجعة" },
    { to: "/admin/sourcing", label: "دعم الطلبات والأوامر", Icon: FileIcon },
    { to: "/admin/vocabulary", label: "القوائم المرجعية", Icon: ListIcon, end: true },
    { to: "/admin/vocabulary/unmapped", label: "قيم قديمة غير مربوطة", Icon: FileIcon },
    { to: `/o/${staffOrgId}/members`, label: "الفريق", Icon: UsersIcon },
  ];
}

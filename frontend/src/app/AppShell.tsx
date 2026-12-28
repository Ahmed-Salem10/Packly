import * as Dialog from "@radix-ui/react-dialog";
import { BrandLockup, BrandLogo } from "../components/BrandLogo";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import { Link, NavLink, Outlet, useLocation, useMatch, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import type { Me } from "../api/http";
import {
  BellIcon,
  BuildingIcon,
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  FactoryIcon,
  LogoutIcon,
  MailIcon,
  MenuIcon,
  MoonIcon,
  PlusIcon,
  SunIcon,
} from "../components/icons";
import { HelpLink } from "../components/HelpButton";
import { OrgLogo } from "../components/OrgLogo";
import { Notice, buttonClass, cx } from "../components/ui";
import { useUnreadMessages } from "../features/chat/messages";
import { useMyInvitations } from "../features/invitations/queries";
import { unreadLabel } from "../features/notifications/labels";
import { useUnreadCount } from "../features/notifications/queries";
import { ROLE_LABEL, TYPE_LABEL, creatableTypes } from "../features/organizations/labels";
import { setTheme, useTheme } from "../lib/theme";
import type { NavItem } from "./nav";
import { useStaffQueue } from "../features/verification/queries";
import { bottomNavFor, groupNav, navFor, newRequestPath, staffNav, withUnread } from "./nav";
import { SessionExpiredDialog } from "./SessionExpiredDialog";

type Membership = Me["memberships"][number];

/** The organization in the URL, if `/v1/me` lists it (the server still checks). */
function useActiveMembership(me: Me): Membership | null {
  const match = useMatch("/o/:orgId/*");
  const orgId = match?.params.orgId;
  // The staff team (Step 2.7, U8) is not in `memberships`; `/v1/me.staff` names it.
  if (me.staff && orgId === me.staff.organization_id) {
    return {
      organization: { id: orgId, name: "فريق Packly", type: "staff", verified: false, logo_file_id: null },
      role: me.staff.role,
    };
  }
  return me.memberships.find((m) => m.organization.id === orgId) ?? null;
}

/** Unread order messages of the open organization, for the menus. */
function useUnread(active: Membership | null): number | undefined {
  const type = active?.organization.type;
  return useUnreadMessages(active?.organization.id ?? "", type === "buyer" || type === "factory").data?.total;
}

export function AppShell({ me }: { me: Me }) {
  const [drawer, setDrawer] = useState(false);
  const active = useActiveMembership(me);
  // The design studio needs the whole screen and has its own way back.
  if (useMatch("/o/:orgId/tools/designs/:designId")) {
    return (
      <>
        <main id="main" data-app="" className="mx-auto min-h-dvh w-full max-w-[90rem] p-4 sm:p-6">
          <Outlet />
        </main>
        <SessionExpiredDialog previousUserId={me.user.id} />
      </>
    );
  }
  return (
    <div className="flex min-h-dvh">
      <aside className="sticky top-0 z-[31] hidden h-dvh w-sidebar shrink-0 py-3 ps-3 lg:block">
        <div className="h-full overflow-y-auto rounded-card border border-outline-variant bg-(--menu-panel) shadow-(--shadow-menu)">
          <SidebarContent active={active} staff={me.staff} />
        </div>
      </aside>
      <Dialog.Root open={drawer} onOpenChange={setDrawer}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-scrim/50 lg:hidden" />
          <Dialog.Content className="fixed inset-y-0 start-0 z-50 flex w-[min(18rem,85vw)] flex-col bg-surface-lowest shadow-[var(--shadow-raised)] lg:hidden">
            <Dialog.Title className="sr-only">القائمة</Dialog.Title>
            <Dialog.Description className="sr-only">التنقل الرئيسي في Packly</Dialog.Description>
            <Dialog.Close className="absolute end-3 top-4 grid size-9 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low" aria-label="إغلاق القائمة">
              <CloseIcon size={20} />
            </Dialog.Close>
            <SidebarContent active={active} staff={me.staff} onNavigate={() => { setDrawer(false); }} />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-header items-center gap-3 bg-surface/95 px-4 backdrop-blur sm:px-6">
          <button
            type="button"
            onClick={() => { setDrawer(true); }}
            className="grid size-10 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low lg:hidden"
            aria-label="فتح القائمة"
          >
            <MenuIcon />
          </button>
          <BrandLogo className="h-8 lg:hidden" />
          <OrgSwitcher me={me} active={active} />
          <div className="flex-1" />
          <ThemeButton />
          <NotificationsLink />
          <InvitationsLink />
          <UserMenu me={me} />
        </header>
        <main id="main" data-app="" className="mx-auto w-full max-w-[90rem] flex-1 px-4 pb-[calc(6rem+var(--bottom-bar,0px))] pt-4 sm:px-6 sm:pt-6">
          <Outlet />
        </main>
      </div>
      <BottomBar active={active} />
      <SessionExpiredDialog previousUserId={me.user.id} />
    </div>
  );
}

/** Phones and tablets: the main places in reach of the thumb. The drawer keeps the full menu. */
function BottomBar({ active }: { active: Membership | null }) {
  const items = withUnread(
    bottomNavFor(active?.organization.id ?? null, active?.role, active?.organization.type),
    useUnread(active),
  );
  const create = newRequestPath(active?.organization.id ?? null, active?.role, active?.organization.type);
  const { pathname } = useLocation();
  if (items.length === 0) return null;
  return (
    <nav
      aria-label="الشريط السفلي"
      data-bottom-bar=""
      className="fixed inset-x-3 bottom-[calc(0.75rem+env(safe-area-inset-bottom))] z-20 mx-auto flex h-16 max-w-md items-stretch gap-1 rounded-card border border-outline-variant bg-surface-lowest p-1.5 shadow-[var(--shadow-raised)] lg:hidden print:hidden"
    >
      {items.map(({ to, label, Icon, end, count = 0, countLabel }) => (
        <NavLink
          key={to}
          to={to}
          end={end === true || to === create}
          className={({ isActive }) => {
            // "New request" is a page under the requests list: only one is current.
            const current = isActive && (to === create || pathname !== create);
            return cx(
              "relative flex min-w-0 flex-1 flex-col items-center justify-center gap-0.5 rounded-control text-label-sm font-semibold transition-colors duration-[var(--duration-state)]",
              to === create
                ? "bg-primary text-on-primary hover:bg-primary-hover"
                : current
                  ? "bg-primary-container text-on-primary-container"
                  : "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
            );
          }}
        >
          <Icon size={20} />
          <span className="max-w-full truncate">{label}</span>
          {count > 0 && (
            <span className="absolute start-1/2 top-0.5 ms-1.5 min-w-5 rounded-full bg-primary px-1 text-center text-label-sm text-on-primary tabular-nums">
              {count >= 100 ? "99+" : count}
              <span className="sr-only"> {countLabel}</span>
            </span>
          )}
        </NavLink>
      ))}
    </nav>
  );
}

function SidebarContent({
  active,
  staff,
  onNavigate,
}: {
  active: Membership | null;
  staff: Me["staff"];
  onNavigate?: () => void;
}) {
  // Staff only: the verification queue count (the server checks the role).
  const queue = useStaffQueue(Boolean(staff));
  const create = newRequestPath(active?.organization.id ?? null, active?.role, active?.organization.type);
  // Packly's team has no start page: its own section below is the menu.
  const unread = useUnread(active);
  const groups =
    !active && staff
      ? []
      : groupNav(withUnread(navFor(active?.organization.id ?? null, active?.role, active?.organization.type), unread));
  return (
    <div className="flex min-h-full flex-col gap-5 p-4">
      <div className="flex justify-center px-2 pt-1">
        <BrandLockup />
      </div>
      {active && (
        <div className="flex items-center gap-3 rounded-control bg-surface-low px-3 py-2.5">
          {active.organization.logo_file_id && (
            <OrgLogo
              orgId={active.organization.id}
              fileId={active.organization.logo_file_id}
              type={active.organization.type}
              className="size-10 rounded-full"
            />
          )}
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="truncate text-label font-semibold">{active.organization.name}</span>
            <span className="text-body-sm text-on-surface-variant">
              {TYPE_LABEL[active.organization.type]} · {ROLE_LABEL[active.role]}
            </span>
          </div>
        </div>
      )}
      {create && (
        <Link to={create} className={buttonClass("primary", true)} {...(onNavigate ? { onClick: onNavigate } : {})}>
          <PlusIcon size={18} />
          طلب جديد
        </Link>
      )}
      {groups.length > 0 && <nav aria-label="التنقل الرئيسي" className="flex flex-col gap-4">
        {groups.map((g) => (
          <div key={g.group ?? "home"} className="flex flex-col gap-1">
            {g.group && <span className="px-3 text-body-sm font-semibold text-on-surface-variant">{g.group}</span>}
            {g.items.map((item) => (
              <SidebarLink key={item.to} item={item} onNavigate={onNavigate} />
            ))}
          </div>
        ))}
      </nav>}
      {staff && (
        <nav aria-label="فريق Packly" className="flex flex-col gap-1">
          <span className="px-3 text-body-sm font-semibold text-on-surface-variant">فريق Packly</span>
          {staffNav(staff.organization_id, queue.data?.items.length, staff.role).map((item) => (
            <SidebarLink key={item.to} item={item} onNavigate={onNavigate} />
          ))}
        </nav>
      )}
      <HelpLink />
    </div>
  );
}

/** Switching is navigation only: no new code and no new token (plan 1.2). */
function OrgSwitcher({ me, active }: { me: Me; active: Membership | null }) {
  const navigate = useNavigate();
  const location = useLocation();
  if (me.memberships.length === 0) return null;
  return (
    // Non-modal: the page is not aria-hidden while its links stay focusable.
    <Menu.Root key={location.pathname} modal={false}>
      <Menu.Trigger
        aria-label={active ? `المنشأة الحالية: ${active.organization.name}. تبديل المنشأة` : "اختيار منشأة"}
        className="flex min-w-0 max-w-[min(18rem,55vw)] items-center gap-2 rounded-control border border-outline-variant px-3 py-2 text-start hover:bg-surface-low"
      >
        <BuildingIcon size={18} className="shrink-0 text-on-surface-variant" />
        <span className="truncate text-label font-semibold">{active ? active.organization.name : "اختر منشأة"}</span>
        <ChevronDownIcon size={16} className="shrink-0 text-on-surface-variant" />
      </Menu.Trigger>
      <Menu.Portal>
        <Menu.Content
          align="start"
          sideOffset={6}
          className="z-50 max-h-[min(24rem,70vh)] min-w-64 max-w-[90vw] overflow-y-auto rounded-control border border-outline-variant bg-surface-lowest p-1.5 shadow-[var(--shadow-raised)]"
        >
          <Menu.Label className="px-2.5 pb-1.5 pt-1 text-label-sm font-semibold text-on-surface-variant">منشآتك</Menu.Label>
          {me.memberships.map((m) => {
            const current = m.organization.id === active?.organization.id;
            return (
              <Menu.Item
                key={m.organization.id}
                textValue={m.organization.name}
                onSelect={() => void navigate(`/o/${m.organization.id}`)}
                className="flex cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 outline-none data-[highlighted]:bg-surface-low"
              >
                <span className="text-on-surface-variant">
                  {m.organization.type === "factory" ? <FactoryIcon size={18} /> : <BuildingIcon size={18} />}
                </span>
                <span className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-label font-semibold">{m.organization.name}</span>
                  <span className="text-body-sm text-on-surface-variant">
                    {TYPE_LABEL[m.organization.type]} · {ROLE_LABEL[m.role]}
                  </span>
                </span>
                {current && (
                  <>
                    <CheckIcon size={18} className="text-primary" />
                    <span className="sr-only">(المنشأة الحالية)</span>
                  </>
                )}
              </Menu.Item>
            );
          })}
          {creatableTypes(me.memberships).length > 0 && (
            <>
              <Menu.Separator className="my-1 h-px bg-outline-variant" />
              <Menu.Item
                onSelect={() => void navigate("/organizations/new")}
                className="flex cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 text-label font-semibold text-primary outline-none data-[highlighted]:bg-surface-low"
              >
                <PlusIcon size={18} />
                منشأة جديدة
              </Menu.Item>
            </>
          )}
        </Menu.Content>
      </Menu.Portal>
    </Menu.Root>
  );
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "؟";
}

export function UserMenu({ me }: { me: Me }) {
  const { logout, logoutAll } = useAuth();
  const dark = useTheme() === "dark";
  const navigate = useNavigate();
  const location = useLocation();
  const [failed, setFailed] = useState(false);
  const run = async (action: () => Promise<boolean>) => {
    setFailed(false);
    if (await action()) void navigate("/login", { replace: true });
    else setFailed(true);
  };
  return (
    <div className="flex items-center gap-3">
      {failed && (
        <div className="hidden sm:block">
          <Notice tone="error">تعذر تسجيل الخروج. تحقق من الاتصال ثم حاول مرة أخرى.</Notice>
        </div>
      )}
      <Menu.Root key={location.pathname}>
        <Menu.Trigger className="flex items-center gap-2.5 rounded-control px-2 py-1.5 text-start hover:bg-surface-low">
          <span aria-hidden="true" className="grid size-9 place-items-center rounded-full bg-primary-container text-label font-bold text-on-primary-container">
            {initials(me.user.name)}
          </span>
          <span className="hidden flex-col leading-tight sm:flex">
            <span className="text-label font-semibold">{me.user.name}</span>
            <bdi dir="ltr" className="text-body-sm text-on-surface-variant">{me.user.email}</bdi>
          </span>
          <span className="sr-only">قائمة الحساب</span>
        </Menu.Trigger>
        <Menu.Portal>
          <Menu.Content align="end" sideOffset={6} className="z-50 min-w-56 rounded-control border border-outline-variant bg-surface-lowest p-1.5 shadow-[var(--shadow-raised)]">
            <Menu.Item
              onSelect={() => { setTheme(dark ? "light" : "dark"); }}
              className="flex cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 text-label outline-none data-[highlighted]:bg-surface-low sm:hidden"
            >
              {dark ? <SunIcon size={18} /> : <MoonIcon size={18} />}
              {dark ? "الوضع الفاتح" : "الوضع الداكن"}
            </Menu.Item>
            <Menu.Item
              onSelect={() => void run(logout)}
              className="flex cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 text-label outline-none data-[highlighted]:bg-surface-low"
            >
              <LogoutIcon size={18} />
              تسجيل الخروج
            </Menu.Item>
            <Menu.Item
              onSelect={() => void run(logoutAll)}
              className="flex cursor-pointer items-center gap-2.5 rounded-sm px-2.5 py-2 text-label text-on-error-container outline-none data-[highlighted]:bg-error-container"
            >
              <LogoutIcon size={18} />
              الخروج من كل الأجهزة
            </Menu.Item>
          </Menu.Content>
        </Menu.Portal>
      </Menu.Root>
    </div>
  );
}

/** Dark or light, remembered in this browser. On phones it is in the account menu. */
export function ThemeButton() {
  const dark = useTheme() === "dark";
  return (
    <button
      type="button"
      aria-pressed={dark}
      aria-label="الوضع الداكن"
      title={dark ? "الوضع الفاتح" : "الوضع الداكن"}
      onClick={() => { setTheme(dark ? "light" : "dark"); }}
      className="hidden size-10 shrink-0 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low hover:text-on-surface sm:grid"
    >
      {dark ? <SunIcon size={20} /> : <MoonIcon size={20} />}
    </button>
  );
}

/**
 * Header link to my invitations with their count (Step 2.6 design 8). The
 * count is in the accessible name ("دعواتي (2)"); the dot is decorative.
 */
/** Header bell (Phase 3, Step 3.5): unread count, polled every 60 s. */
function NotificationsLink() {
  const { data } = useUnreadCount();
  const count = data?.unread_count ?? 0;
  return (
    <Link
      to="/notifications"
      aria-label={unreadLabel(count)}
      className="relative grid size-10 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low hover:text-on-surface"
    >
      <BellIcon size={20} />
      {count > 0 && (
        <span
          aria-hidden="true"
          className="absolute -end-0.5 -top-0.5 grid min-w-5 place-items-center rounded-full bg-primary px-1 text-label-sm font-bold text-on-primary tabular-nums"
        >
          {count > 99 ? "99+" : count}
        </span>
      )}
    </Link>
  );
}

function InvitationsLink() {
  const { data } = useMyInvitations();
  const count = data?.length ?? 0;
  return (
    <Link
      to="/invitations"
      aria-label={count > 0 ? `دعواتي (${count})` : "دعواتي"}
      className="relative grid size-10 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low hover:text-on-surface"
    >
      <MailIcon size={20} />
      {count > 0 && (
        <span
          aria-hidden="true"
          className="absolute -end-0.5 -top-0.5 grid min-w-5 place-items-center rounded-full bg-primary px-1 text-label-sm font-bold text-on-primary tabular-nums"
        >
          {count > 99 ? "99+" : count}
        </span>
      )}
    </Link>
  );
}

function SidebarLink({ item: { to, label, Icon, end, count, countLabel }, onNavigate }: { item: NavItem; onNavigate?: (() => void) | undefined }) {
  return (
    <NavLink
      to={to}
      end={end === true}
      {...(onNavigate ? { onClick: onNavigate } : {})}
      className={({ isActive }) =>
        cx(
          "flex items-center gap-3 rounded-control px-3 py-2.5 text-label font-semibold transition-colors duration-[var(--duration-state)]",
          isActive
            ? "bg-(--menu-item) text-on-surface shadow-(--shadow-menu-item) [&>svg]:text-primary"
            : "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
        )
      }
    >
      <Icon size={20} />
      {label}
      {count !== undefined && count > 0 && (
        <span className="ms-auto rounded-full bg-primary px-2 text-label-sm text-on-primary tabular-nums">
          {count >= 100 ? "99+" : count}
          <span className="sr-only"> {countLabel}</span>
        </span>
      )}
    </NavLink>
  );
}

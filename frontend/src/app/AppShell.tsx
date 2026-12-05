import * as Dialog from "@radix-ui/react-dialog";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import type { Me } from "../api/http";
import { BoxIcon, CloseIcon, LogoutIcon, MenuIcon } from "../components/icons";
import { Notice, cx } from "../components/ui";
import { NAV_ITEMS } from "./nav";
import { SessionExpiredDialog } from "./SessionExpiredDialog";

export function AppShell({ me }: { me: Me }) {
  const [drawer, setDrawer] = useState(false);
  return (
    <div className="flex min-h-dvh">
      <aside className="sticky top-0 hidden h-dvh w-sidebar shrink-0 flex-col border-s border-outline-variant bg-surface-lowest lg:flex">
        <SidebarContent />
      </aside>
      <Dialog.Root open={drawer} onOpenChange={setDrawer}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-on-surface/40 lg:hidden" />
          <Dialog.Content className="fixed inset-y-0 start-0 z-50 flex w-[min(18rem,85vw)] flex-col bg-surface-lowest shadow-[var(--shadow-raised)] lg:hidden">
            <Dialog.Title className="sr-only">القائمة</Dialog.Title>
            <Dialog.Description className="sr-only">التنقل الرئيسي في Packly</Dialog.Description>
            <Dialog.Close className="absolute end-3 top-4 grid size-9 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low" aria-label="إغلاق القائمة">
              <CloseIcon size={20} />
            </Dialog.Close>
            <SidebarContent onNavigate={() => { setDrawer(false); }} />
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-header items-center gap-3 border-b border-outline-variant bg-surface-lowest px-4 sm:px-6">
          <button
            type="button"
            onClick={() => { setDrawer(true); }}
            className="grid size-10 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low lg:hidden"
            aria-label="فتح القائمة"
          >
            <MenuIcon />
          </button>
          <div className="flex-1" />
          <UserMenu me={me} />
        </header>
        <main id="main" className="mx-auto w-full max-w-[90rem] flex-1 px-4 py-6 sm:px-6 sm:py-8">
          <Outlet />
        </main>
      </div>
      <SessionExpiredDialog previousUserId={me.user.id} />
    </div>
  );
}

function SidebarContent({ onNavigate }: { onNavigate?: () => void }) {
  return (
    <div className="flex h-full flex-col gap-6 p-4">
      <div className="flex items-center gap-3 px-2 pt-1">
        <span className="grid size-9 place-items-center rounded-control bg-primary text-on-primary">
          <BoxIcon size={20} />
        </span>
        <span className="text-title font-bold">Packly</span>
      </div>
      <nav aria-label="التنقل الرئيسي" className="flex flex-col gap-1">
        {NAV_ITEMS.map(({ to, label, Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end === true}
            {...(onNavigate ? { onClick: onNavigate } : {})}
            className={({ isActive }) =>
              cx(
                "flex items-center gap-3 rounded-control px-3 py-2.5 text-label font-semibold transition-colors duration-[var(--duration-state)]",
                isActive
                  ? "bg-primary-container text-on-primary-container"
                  : "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
              )
            }
          >
            <Icon size={20} />
            {label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}

function initials(name: string): string {
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts[1]?.[0] ?? "")).toUpperCase() || "؟";
}

function UserMenu({ me }: { me: Me }) {
  const { logout, logoutAll } = useAuth();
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


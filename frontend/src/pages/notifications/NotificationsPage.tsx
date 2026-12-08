import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import type { AppNotification, EmailPreference } from "../../api/http";
import { api } from "../../api/http";
import { BellIcon, RefreshIcon } from "../../components/icons";
import { Button, Card, Notice, Skeleton, cx } from "../../components/ui";
import {
  NOTIFICATIONS_KEY,
  PREFERENCES_KEY,
  useNotifications,
  usePreferences,
} from "../../features/notifications/queries";
import { CATEGORY_LABEL, notificationText } from "../../features/notifications/labels";
import { messageFor } from "../../lib/messages";
import { dayOf } from "../invitations/MyInvitations";

/** Inbox (Phase 3, Step 3.5): newest first, "load more", mark read on open. */
function Inbox() {
  const list = useNotifications();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = () => queryClient.invalidateQueries({ queryKey: NOTIFICATIONS_KEY });

  const open = async (n: AppNotification, to: string | null) => {
    setError(null);
    try {
      if (n.read_at === null) await api.notifications.read(n.id);
    } catch (e) {
      setError(messageFor(e));
    } finally {
      await refresh();
    }
    if (to) void navigate(to);
  };

  const readAll = async () => {
    setBusy(true);
    setError(null);
    try {
      await api.notifications.readAll();
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setBusy(false);
      await refresh();
    }
  };

  if (list.isPending) {
    return (
      <Card className="flex flex-col gap-3 p-6" aria-busy="true" aria-label="جارٍ تحميل الإشعارات">
        <Skeleton className="h-5 w-64" />
        <Skeleton className="h-5 w-48" />
      </Card>
    );
  }
  if (list.isError) {
    return (
      <Notice
        tone="error"
        action={
          <Button variant="secondary" className="h-9" onClick={() => void list.refetch()}>
            <RefreshIcon size={16} />
            إعادة المحاولة
          </Button>
        }
      >
        {messageFor(list.error)}
      </Notice>
    );
  }
  const items = list.data.pages.flatMap((p) => p.items);
  const unread = list.data.pages[0]?.unread_count ?? 0;
  return (
    <section aria-label="صندوق الإشعارات" className="flex flex-col gap-3">
      <div className="flex items-center gap-3">
        <h2 className="flex-1 text-title font-bold">الإشعارات</h2>
        {unread > 0 && (
          <Button variant="secondary" className="h-9" loading={busy} onClick={() => void readAll()}>
            تعليم الكل كمقروء
          </Button>
        )}
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {items.length === 0 ? (
        <Card className="flex flex-col items-start gap-2 p-6">
          <BellIcon size={22} className="text-on-surface-variant" />
          <p className="text-body text-on-surface-variant">لا توجد إشعارات.</p>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant">
            {items.map((n) => {
              const { text, to } = notificationText(n);
              const isUnread = n.read_at === null;
              return (
                <li key={n.id}>
                  <button
                    type="button"
                    onClick={() => void open(n, to)}
                    className={cx(
                      "flex w-full items-start gap-3 px-5 py-4 text-start hover:bg-surface-low",
                      isUnread && "bg-primary-container/30",
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className={cx("mt-2 size-2 shrink-0 rounded-full", isUnread ? "bg-primary" : "bg-transparent")}
                    />
                    <span className="flex min-w-0 flex-1 flex-col gap-1">
                      <span className={cx("text-body", isUnread && "font-semibold")}>
                        {text}
                        {isUnread && <span className="sr-only"> (غير مقروء)</span>}
                      </span>
                      <span dir="ltr" className="self-end text-body-sm text-on-surface-variant tabular-nums">
                        {dayOf(n.created_at)}
                      </span>
                    </span>
                  </button>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
      {list.hasNextPage && (
        <Button
          variant="secondary"
          className="h-10 self-center"
          loading={list.isFetchingNextPage}
          onClick={() => void list.fetchNextPage()}
        >
          عرض المزيد
        </Button>
      )}
    </section>
  );
}

/** Email preferences: security mail cannot be turned off (design 9.2). */
function Preferences() {
  const prefs = usePreferences();
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const toggle = async (enabled: boolean) => {
    setSaving(true);
    setError(null);
    // Show the new state at once; the server's answer (or a rollback) follows.
    queryClient.setQueryData<EmailPreference[]>(PREFERENCES_KEY, (current) =>
      current?.map((p) => (p.category === "invitations" ? { ...p, email_enabled: enabled } : p)),
    );
    try {
      const next = await api.notifications.setPreference("invitations", enabled);
      queryClient.setQueryData(PREFERENCES_KEY, next);
    } catch (e) {
      setError(messageFor(e));
      await queryClient.invalidateQueries({ queryKey: PREFERENCES_KEY });
    } finally {
      setSaving(false);
    }
  };

  return (
    <section aria-label="تفضيلات البريد الإلكتروني" className="flex flex-col gap-3">
      <h2 className="text-title font-bold">تفضيلات البريد الإلكتروني</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {prefs.isPending ? (
        <Card className="p-6" aria-busy="true" aria-label="جارٍ تحميل التفضيلات">
          <Skeleton className="h-5 w-56" />
        </Card>
      ) : prefs.isError ? (
        <Notice tone="error">{messageFor(prefs.error)}</Notice>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant">
            {prefs.data.map((p) => {
              const label = CATEGORY_LABEL[p.category] ?? { title: p.category, description: "" };
              const id = `pref-${p.category}`;
              return (
                <li key={p.category} className="flex items-start gap-3 px-5 py-4">
                  <input
                    id={id}
                    type="checkbox"
                    className="mt-1 size-5 shrink-0 accent-primary"
                    checked={p.email_enabled}
                    disabled={!p.editable || saving}
                    aria-describedby={`${id}-desc`}
                    onChange={(e) => void toggle(e.currentTarget.checked)}
                  />
                  <span className="flex flex-col gap-0.5">
                    <label htmlFor={id} className="text-label font-semibold">
                      {label.title}
                    </label>
                    <span id={`${id}-desc`} className="text-body-sm text-on-surface-variant">
                      {label.description}
                    </span>
                  </span>
                </li>
              );
            })}
          </ul>
        </Card>
      )}
    </section>
  );
}

export function NotificationsPage() {
  return (
    <div className="flex max-w-3xl flex-col gap-8">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">الإشعارات</h1>
        <p className="text-body text-on-surface-variant">
          ما يخصك على Packly، وما يصلك منه بالبريد الإلكتروني.
        </p>
      </div>
      <Inbox />
      <Preferences />
    </div>
  );
}

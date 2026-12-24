import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { MyInvitation } from "../../api/http";
import { api } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { BuildingIcon, FactoryIcon, MailIcon, RefreshIcon } from "../../components/icons";
import { Badge, Button, Card, Notice, Skeleton } from "../../components/ui";
import { MY_INVITATIONS_KEY, useMyInvitations } from "../../features/invitations/queries";
import { ROLE_LABEL, TYPE_LABEL } from "../../features/organizations/labels";
import { messageFor } from "../../lib/messages";
import { VerifiedBadge } from "../organizations/VerifiedBadge";

/** Western digits, year first (as the members page). */
export function dayOf(iso: string): string {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}/${pad(d.getMonth() + 1)}/${pad(d.getDate())}`;
}

/**
 * Invitations addressed to my verified email (Step 2.6 design 8). Accepting
 * refreshes `/v1/me` and opens the organization; declining asks first. Every
 * decision is the server's: a stale invitation answers 404 and the list is
 * refetched.
 */
export function MyInvitationsList({ compact = false }: { compact?: boolean }) {
  const invitations = useMyInvitations();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [declining, setDeclining] = useState<MyInvitation | null>(null);
  const [declineError, setDeclineError] = useState<string | null>(null);
  const returnFocus = useRef<HTMLElement | null>(null);

  const refresh = () => queryClient.invalidateQueries({ queryKey: MY_INVITATIONS_KEY });

  const accept = async (inv: MyInvitation) => {
    setBusy(inv.id);
    setError(null);
    try {
      const joined = await api.myInvitations.accept(inv.id);
      await queryClient.invalidateQueries({ queryKey: ME_KEY });
      void navigate(`/o/${joined.organization_id}`);
    } catch (e) {
      setError(messageFor(e));
      await refresh();
    } finally {
      setBusy(null);
    }
  };

  const decline = async () => {
    if (!declining) return;
    setBusy(declining.id);
    setDeclineError(null);
    try {
      await api.myInvitations.decline(declining.id);
      setDeclining(null);
      await refresh();
    } catch (e) {
      setDeclineError(messageFor(e));
      await refresh();
    } finally {
      setBusy(null);
    }
  };

  if (invitations.isPending) {
    return compact ? null : (
      <Card className="flex flex-col gap-3 p-6" aria-busy="true" aria-label="جارٍ تحميل الدعوات">
        <Skeleton className="h-5 w-56" />
        <Skeleton className="h-5 w-72" />
      </Card>
    );
  }
  if (invitations.isError) {
    return compact ? null : (
      <Notice
        tone="error"
        action={
          <Button variant="secondary" className="h-9" onClick={() => void invitations.refetch()}>
            <RefreshIcon size={16} />
            إعادة المحاولة
          </Button>
        }
      >
        {messageFor(invitations.error)}
      </Notice>
    );
  }
  const items = invitations.data;
  if (items.length === 0) {
    return compact ? null : (
      <Card className="flex flex-col items-start gap-2 p-6">
        <MailIcon size={22} className="text-on-surface-variant" />
        <p className="text-body text-on-surface-variant">لا توجد دعوات بانتظارك.</p>
      </Card>
    );
  }
  const title = compact ? "دعوات بانتظارك" : "الدعوات";
  return (
    // aria-label, not aria-labelledby: see PendingList in InvitationsPage.
    <section aria-label={title} className="flex flex-col gap-3">
      <h2 className="text-title font-bold">{title}</h2>
      {error && (
        <Notice tone="error">
          {error}
        </Notice>
      )}
      <Card className="overflow-hidden">
        <ul className="divide-y divide-outline-variant">
          {items.map((inv) => (
            <li key={inv.id} className="flex flex-col gap-3 px-5 py-4 sm:flex-row sm:items-center">
              <span className="grid size-10 shrink-0 place-items-center rounded-control bg-surface-low text-on-surface-variant">
                {inv.organization.type === "factory" ? <FactoryIcon size={20} /> : <BuildingIcon size={20} />}
              </span>
              <div className="flex min-w-0 flex-1 flex-col gap-1">
                <span className="flex flex-wrap items-center gap-2">
                  <span className="truncate text-label font-semibold">{inv.organization.name}</span>
                  <VerifiedBadge verified={inv.organization.verified} />
                </span>
                <span className="text-body-sm text-on-surface-variant">
                  {TYPE_LABEL[inv.organization.type]} · دعوة بصلاحية <Badge>{ROLE_LABEL[inv.role]}</Badge>
                  {inv.invited_by_name ? ` · من ${inv.invited_by_name}` : ""}
                </span>
                <span className="text-body-sm text-on-surface-variant">
                  تنتهي في <span dir="ltr" className="tabular-nums">{dayOf(inv.expires_at)}</span>
                </span>
              </div>
              <div className="flex gap-2">
                <Button
                  className="h-9"
                  loading={busy === inv.id && declining === null}
                  disabled={busy !== null}
                  onClick={() => void accept(inv)}
                  aria-label={`قبول دعوة ${inv.organization.name}`}
                >
                  قبول
                </Button>
                <Button
                  variant="secondary"
                  className="h-9"
                  disabled={busy !== null}
                  onClick={(e) => {
                    returnFocus.current = e.currentTarget;
                    setDeclineError(null);
                    setDeclining(inv);
                  }}
                  aria-label={`رفض دعوة ${inv.organization.name}`}
                >
                  رفض
                </Button>
              </div>
            </li>
          ))}
        </ul>
      </Card>
      <ConfirmDialog
        open={declining !== null}
        onOpenChange={(open) => {
          if (!open) setDeclining(null);
        }}
        title="رفض الدعوة"
        description={
          declining
            ? `لن تنضم إلى «${declining.organization.name}». يمكن للمالك دعوتك مرة أخرى لاحقاً.`
            : ""
        }
        confirmLabel="رفض الدعوة"
        pending={busy !== null}
        error={declineError}
        onConfirm={() => void decline()}
        returnFocusRef={returnFocus}
      />
    </section>
  );
}

export function MyInvitationsPage() {
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">دعواتي</h1>
        <p className="text-body text-on-surface-variant">
          دعوات الانضمام إلى منشآت على Packly والمرسلة إلى بريدك الإلكتروني. تأكد من المنشأة قبل القبول.
        </p>
      </div>
      <MyInvitationsList />
    </div>
  );
}

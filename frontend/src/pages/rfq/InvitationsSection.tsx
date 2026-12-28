import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { BuyerInvitation, RevokeReason, Rfq } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../components/forms";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, Notice } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { buyerInvitationsKey, useBuyerInvitations } from "../../features/quotations/queries";
import {
  DECLINE_REASONS,
  INVITATION_STATUS,
  labelOf,
  QUOTATION_STATUS,
  REVOKE_REASONS,
} from "../../features/rfq/labels";
import { messageFor } from "../../lib/messages";
import { LoadError } from "../factory/common";
import { FactoryPickerDialog } from "./FactoryPickerDialog";
import { SuggestionsPanel } from "./SuggestionsPanel";

/**
 * The buyer's invitations of a published (or later) RFQ: who was invited,
 * their answer, whether a quotation was submitted (never its contents here),
 * and, for members, inviting more factories and revoking (E13–E15).
 */
export function InvitationsSection({
  orgId,
  rfq,
  canWrite,
  invite = false,
  onInviteSeen,
}: {
  orgId: string;
  rfq: Rfq;
  canWrite: boolean;
  /** Starts with the directory open. */
  invite?: boolean;
  onInviteSeen?: () => void;
}) {
  const queryClient = useQueryClient();
  const invitations = useBuyerInvitations(orgId, rfq.id);
  const [picking, setPicking] = useState(invite && canWrite && rfq.effective_status === "published");
  // The directory picker starts unfiltered, or (from the suggestions' empty
  // state) filtered by the RFQ's packaging type and delivery governorate.
  const [pickerFiltered, setPickerFiltered] = useState(false);
  const [revoking, setRevoking] = useState<BuyerInvitation | null>(null);
  const [reason, setReason] = useState<RevokeReason>("requirements_changed");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const open = rfq.effective_status === "published";
  const key = buyerInvitationsKey(orgId, rfq.id);

  const revoke = async () => {
    if (!revoking || pending) return;
    setPending(true);
    setError(null);
    try {
      await api.rfqs.revoke(orgId, rfq.id, revoking.id, revoking.version, reason, note.trim() || null);
      setRevoking(null);
      setDone("سُحبت الدعوة وأُبلغ المصنع دون ذكر السبب.");
      await queryClient.invalidateQueries({ queryKey: key });
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await queryClient.invalidateQueries({ queryKey: key });
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  const list = invitations.data ?? [];
  const invitedIds = new Set(
    list.filter((i) => i.status === "pending" || i.status === "accepted").map((i) => i.factory.organization_id),
  );

  return (
    <section aria-label="المصانع المدعوة" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="invitations-title" className="text-title font-semibold">
          المصانع المدعوة
        </h2>
        {canWrite && open && (
          <Button
            variant="secondary"
            onClick={() => {
              setDone(null);
              setPickerFiltered(false);
              setPicking(true);
            }}
          >
            دعوة مصانع
          </Button>
        )}
      </div>
      {done && <Notice tone="success">{done}</Notice>}
      {canWrite && open && (
        <SuggestionsPanel
          orgId={orgId}
          rfq={rfq}
          onInvited={(created) => {
            setDone(`أُرسلت ${String(created.length)} دعوة.`);
            void queryClient.invalidateQueries({ queryKey: key });
          }}
          onBrowse={() => {
            setDone(null);
            setPickerFiltered(true);
            setPicking(true);
          }}
        />
      )}
      {invitations.isPending ? (
        <p role="status" className="text-body text-on-surface-variant">
          جارٍ تحميل الدعوات…
        </p>
      ) : invitations.isError ? (
        <LoadError error={invitations.error} onRetry={() => void invitations.refetch()} />
      ) : list.length === 0 ? (
        <p className="text-body text-on-surface-variant">لم تُرسل دعوات بعد.</p>
      ) : (
        <ul className="flex flex-col gap-2" aria-label="الدعوات">
          {list.map((inv) => {
            const status = INVITATION_STATUS[inv.effective_status] ?? INVITATION_STATUS.pending;
            const quotation = inv.quotation ? QUOTATION_STATUS[inv.quotation.status] : null;
            return (
              <li
                key={inv.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-card border border-outline-variant p-3"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <OrgLogo orgId={inv.factory.organization_id} fileId={inv.factory.logo_file_id} type="factory" viewerOrgId={orgId} className="size-10 rounded-control" />
                  <div className="flex min-w-0 flex-col gap-1">
                    <span className="font-semibold">{inv.factory.name}</span>
                    <span className="text-body-sm text-on-surface-variant">
                      دُعي {formatCairo(inv.invited_at)}
                      {inv.viewed_at ? " · اطّلع على الطلب" : " · لم يطّلع بعد"}
                      {inv.status === "declined" && ` · السبب: ${labelOf(DECLINE_REASONS, inv.decline_reason)}`}
                      {inv.decline_note ? ` — ${inv.decline_note}` : ""}
                      {inv.status === "revoked" && ` · سبب السحب: ${labelOf(REVOKE_REASONS, inv.revoke_reason)}`}
                    </span>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {status && <Badge tone={status.tone}>{status.label}</Badge>}
                  {quotation && inv.quotation && (
                    <Badge tone={quotation.tone}>
                      {quotation.label}
                      {inv.quotation.current_revision_no
                        ? ` (مراجعة ${String(inv.quotation.current_revision_no)})`
                        : ""}
                    </Badge>
                  )}
                  {canWrite && open && (inv.status === "pending" || inv.status === "accepted") && !inv.quotation && (
                    <Button
                      variant="ghost"
                      onClick={() => {
                        setError(null);
                        setReason("requirements_changed");
                        setNote("");
                        setRevoking(inv);
                      }}
                    >
                      سحب الدعوة
                    </Button>
                  )}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      <FactoryPickerDialog
        key={pickerFiltered ? "filtered" : "all"}
        initialPackagingTypeId={pickerFiltered ? (rfq.packaging_type?.id ?? "") : ""}
        initialGovernorateId={pickerFiltered ? (rfq.delivery_governorate?.id ?? "") : ""}
        open={picking}
        onOpenChange={(next) => {
          setPicking(next);
          if (!next) onInviteSeen?.();
        }}
        orgId={orgId}
        rfqId={rfq.id}
        invitedIds={invitedIds}
        onInvited={(created) => {
          setPicking(false);
          onInviteSeen?.();
          setDone(`أُرسلت ${String(created.length)} دعوة.`);
          void queryClient.invalidateQueries({ queryKey: key });
        }}
      />
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(o) => {
          if (!o) setRevoking(null);
        }}
        title={`سحب دعوة ${revoking?.factory.name ?? ""}`}
        description="يُبلَّغ المصنع بسحب الدعوة دون ذكر السبب، ولا يرى الطلب بعد ذلك. يمكن دعوته مجدداً لاحقاً."
        confirmLabel="سحب الدعوة"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        confirmDisabled={reason === "other" && !note.trim()}
        onConfirm={() => void revoke()}
      >
        <div className="flex flex-col gap-3">
          <SelectField
            label="السبب"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value as RevokeReason);
            }}
          >
            {REVOKE_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </SelectField>
          <TextAreaField
            label={reason === "other" ? "ملاحظة (مطلوبة)" : "ملاحظة (اختيارية)"}
            maxLength={500}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
            }}
          />
        </div>
      </ConfirmDialog>
    </section>
  );
}

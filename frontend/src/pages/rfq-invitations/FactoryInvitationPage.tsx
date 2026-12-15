import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useParams } from "react-router";
import type {
  DeclineReason,
  FactoryInvitation,
  FactoryQuotation,
  WithdrawReason,
} from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../components/forms";
import { Badge, Button, Notice } from "../../components/ui";
import { formatCairo, remaining } from "../../features/cairoTime";
import { saveBlob } from "../../features/files/ProtectedImage";
import { QuotationEditor } from "../../features/quotations/QuotationEditor";
import {
  factoryInvitationKey,
  factoryInvitationsKey,
  quotationKey,
  useFactoryInvitation,
  useQuotation,
} from "../../features/quotations/queries";
import { RevisionView } from "../../features/quotations/RevisionView";
import {
  DECLINE_REASONS,
  INVITATION_STATUS,
  labelOf,
  OWNER_ONLY_HINT,
  QUOTATION_STATUS,
  WITHDRAW_REASONS,
} from "../../features/rfq/labels";
import { messageFor } from "../../lib/messages";
import { FactoryOnly, LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { newKey } from "../rfq/common";
import { RfqBody } from "../rfq/RfqBody";

/** `/o/:orgId/rfq-invitations/:invitationId` (E17–E27). */
export function FactoryInvitationPage() {
  return (
    <FactoryOnly>
      <Detail />
    </FactoryOnly>
  );
}

function Detail() {
  const { invitationId = "" } = useParams();
  const { organization } = useOrgDetail();
  const invitation = useFactoryInvitation(organization.id, invitationId);
  if (invitation.isPending) return <LoadingCard label="جارٍ تحميل الدعوة" />;
  if (invitation.isError)
    return <LoadError error={invitation.error} onRetry={() => void invitation.refetch()} />;
  return <InvitationView orgId={organization.id} invitation={invitation.data} />;
}

type Action = "accept" | "decline" | null;

function InvitationView({ orgId, invitation }: { orgId: string; invitation: FactoryInvitation }) {
  const { role } = useOrgDetail();
  const queryClient = useQueryClient();
  const [action, setAction] = useState<Action>(null);
  const [reason, setReason] = useState<DeclineReason>("capacity");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canWrite = role !== "viewer";
  const rfq = invitation.rfq;
  const open = rfq.effective_status === "published";
  const status = INVITATION_STATUS[invitation.effective_status];

  const respond = async (accept: boolean) => {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      const next = accept
        ? await api.rfqInvitations.accept(orgId, invitation.id, invitation.version)
        : await api.rfqInvitations.decline(orgId, invitation.id, invitation.version, reason, note.trim() || null);
      queryClient.setQueryData(factoryInvitationKey(orgId, invitation.id), next);
      await queryClient.invalidateQueries({ queryKey: [...factoryInvitationsKey(orgId), "list"] });
      setAction(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409)
        await queryClient.invalidateQueries({ queryKey: factoryInvitationKey(orgId, invitation.id) });
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title={rfq.title}
        description={`${invitation.buyer_name} · طلب تسعير رقم ${String(rfq.number)}`}
        action={status && <Badge tone={status.tone}>{status.label}</Badge>}
      />
      {open && rfq.quote_deadline ? (
        <Notice tone="info">
          آخر موعد للعروض: {formatCairo(rfq.quote_deadline)} — {remaining(rfq.quote_deadline, rfq.server_time)}.
        </Notice>
      ) : (
        <Notice tone="warning">هذا الطلب لا يستقبل العروض الآن.</Notice>
      )}
      {invitation.status === "declined" && (
        <Notice tone="info">
          رفضت منشأتك هذه الدعوة: {labelOf(DECLINE_REASONS, invitation.decline_reason)}
          {invitation.decline_note ? ` — ${invitation.decline_note}` : ""}
        </Notice>
      )}
      {invitation.effective_status === "pending" && canWrite && (
        <div className="flex flex-wrap gap-3" role="group" aria-label="الرد على الدعوة">
          <Button
            onClick={() => {
              setError(null);
              setAction("accept");
            }}
          >
            قبول الدعوة
          </Button>
          <Button
            variant="secondary"
            onClick={() => {
              setError(null);
              setReason("capacity");
              setNote("");
              setAction("decline");
            }}
          >
            رفض الدعوة
          </Button>
        </div>
      )}

      <RfqBody
        rfq={rfq}
        onDownload={(fileId, filename) =>
          void api.rfqInvitations
            .attachment(orgId, invitation.id, fileId)
            .then((blob) => {
              saveBlob(blob, filename);
            })
            .catch((e: unknown) => {
              setError(messageFor(e));
            })
        }
      />
      {error && action === null && <Notice tone="error">{error}</Notice>}

      {invitation.status === "accepted" && (
        <QuotationPanel orgId={orgId} invitation={invitation} />
      )}

      <ConfirmDialog
        open={action === "accept"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="قبول الدعوة"
        description="يستطيع أعضاء منشأتك بعد القبول إعداد مسودة العرض؛ يرسله المالك."
        confirmLabel="قبول"
        tone="primary"
        pending={pending}
        error={error}
        onConfirm={() => void respond(true)}
      />
      <ConfirmDialog
        open={action === "decline"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="رفض الدعوة"
        description="يرى المشتري سبب الرفض. لا يمكن التراجع عن الرفض."
        confirmLabel="رفض"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        confirmDisabled={reason === "other" && !note.trim()}
        onConfirm={() => void respond(false)}
      >
        <div className="flex flex-col gap-3">
          <SelectField
            label="السبب"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value as DeclineReason);
            }}
          >
            {DECLINE_REASONS.map((r) => (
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
    </div>
  );
}

type QAction = "submit" | "withdraw" | "discard" | null;

/**
 * The quotation thread (Q1–Q5): members prepare drafts, start a revision
 * from the current offer and discard drafts; submitting and withdrawing are
 * owner-only (PD5-53), with the "owner only" hint for members.
 */
function QuotationPanel({ orgId, invitation }: { orgId: string; invitation: FactoryInvitation }) {
  const { role } = useOrgDetail();
  const queryClient = useQueryClient();
  const quotation = useQuotation(orgId, invitation.id, true);
  const [editing, setEditing] = useState(false);
  const [action, setAction] = useState<QAction>(null);
  const [reason, setReason] = useState<WithdrawReason>("pricing_error");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const submitKey = useRef(newKey());
  const rfq = invitation.rfq;
  const isOwner = role === "owner";
  const canWrite = role !== "viewer";
  const open = rfq.effective_status === "published";
  const key = quotationKey(orgId, invitation.id);

  if (quotation.isPending) return <LoadingCard label="جارٍ تحميل العرض" />;
  if (quotation.isError)
    return <LoadError error={quotation.error} onRetry={() => void quotation.refetch()} />;
  const q: FactoryQuotation | null = quotation.data;

  const run = async (fn: () => Promise<FactoryQuotation | undefined>, message: string) => {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      const next = await fn();
      queryClient.setQueryData(key, next ?? null);
      await queryClient.invalidateQueries({ queryKey: [...factoryInvitationsKey(orgId), "list"] });
      setAction(null);
      setDone(message);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await queryClient.invalidateQueries({ queryKey: key });
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  const download = (fileId: string, filename: string) =>
    void api.files
      .content(orgId, fileId)
      .then((blob) => {
        saveBlob(blob, filename);
      })
      .catch((e: unknown) => {
        setError(messageFor(e));
      });

  if (editing)
    return (
      <section aria-label={q?.draft ? `تعديل مسودة المراجعة ${String(q.draft.revision_no)}` : "مسودة عرض جديدة"} className="flex flex-col gap-3">
        <h2 id="quotation-title" className="text-title font-semibold">
          {q?.draft ? `تعديل مسودة المراجعة ${String(q.draft.revision_no)}` : "مسودة عرض جديدة"}
        </h2>
        <QuotationEditor
          orgId={orgId}
          invitationId={invitation.id}
          rfq={rfq}
          quotation={q}
          onSaved={(saved) => {
            queryClient.setQueryData(key, saved);
            setEditing(false);
            setDone("حُفظت المسودة. الإجماليات المعروضة أدناه من الخادم.");
          }}
          onCancel={() => {
            setEditing(false);
          }}
        />
      </section>
    );

  const qs = q ? QUOTATION_STATUS[q.status] : null;
  const ownerButton = (label: string, next: QAction, tone: "primary" | "danger" | "secondary") =>
    isOwner ? (
      <Button
        variant={tone}
        onClick={() => {
          setError(null);
          setReason("pricing_error");
          setNote("");
          setAction(next);
        }}
      >
        {label}
      </Button>
    ) : (
      <Button variant={tone} disabled aria-describedby="quotation-owner-hint">
        {label}
      </Button>
    );

  return (
    <section aria-label="عرض منشأتك" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="quotation-title" className="text-title font-semibold">
          عرض منشأتك
        </h2>
        {qs && <Badge tone={qs.tone}>{qs.label}</Badge>}
      </div>
      {done && <Notice tone="success">{done}</Notice>}
      {q?.status === "withdrawn" && (
        <Notice tone="warning">
          سحبت منشأتك العرض: {labelOf(WITHDRAW_REASONS, q.withdraw_reason)}
          {q.withdraw_note ? ` — ${q.withdraw_note}` : ""}
        </Notice>
      )}
      {q?.validity_before_deadline && (
        <Notice tone="warning">صلاحية العرض الحالي تنتهي قبل آخر موعد للعروض.</Notice>
      )}

      {canWrite && open && (
        <div className="flex flex-wrap gap-3" role="group" aria-label="إجراءات العرض">
          {(!q || q.draft) && (
            <Button
              variant={q?.draft ? "secondary" : "primary"}
              onClick={() => {
                setDone(null);
                setEditing(true);
              }}
            >
              {q?.draft ? "تعديل المسودة" : "إعداد عرض"}
            </Button>
          )}
          {q && !q.draft && q.current_revision && (
            <Button
              variant="secondary"
              loading={pending && action === null}
              onClick={() =>
                void run(
                  () => api.rfqInvitations.draftFromCurrent(orgId, invitation.id, q.version),
                  "أُنشئت مسودة مراجعة جديدة من العرض الحالي.",
                )
              }
            >
              {q.status === "withdrawn" ? "إعداد عرض جديد من العرض المسحوب" : "مراجعة العرض"}
            </Button>
          )}
          {q?.draft && ownerButton("إرسال العرض", "submit", "primary")}
          {q?.draft && (
            <Button
              variant="danger"
              onClick={() => {
                setError(null);
                setAction("discard");
              }}
            >
              حذف المسودة
            </Button>
          )}
          {q?.status === "submitted" && ownerButton("سحب العرض", "withdraw", "danger")}
          {!isOwner && (
            <p id="quotation-owner-hint" className="w-full text-body-sm text-on-surface-variant">
              الإرسال والسحب: {OWNER_ONLY_HINT}
            </p>
          )}
        </div>
      )}
      {error && action === null && <Notice tone="error">{error}</Notice>}

      {!q && <p className="text-body text-on-surface-variant">لم تُعَدّ مسودة بعد.</p>}
      {q?.draft && (
        <div className="flex flex-col gap-2">
          <h3 className="text-label font-semibold">المسودة (لا يراها المشتري)</h3>
          <RevisionView revision={q.draft} rfq={rfq} onDownload={download} />
        </div>
      )}
      {q?.current_revision && (
        <div className="flex flex-col gap-2">
          <h3 className="text-label font-semibold">
            {q.status === "withdrawn" ? "العرض المسحوب" : "العرض المُرسل الحالي"}
          </h3>
          <RevisionView revision={q.current_revision} rfq={rfq} onDownload={download} />
        </div>
      )}
      {q && q.history.length > 0 && (
        <details className="flex flex-col gap-2">
          <summary className="cursor-pointer font-semibold">
            المراجعات السابقة ({q.history.length})
          </summary>
          {q.history.map((r) => (
            <RevisionView key={r.id} revision={r} rfq={rfq} onDownload={download} />
          ))}
        </details>
      )}

      <ConfirmDialog
        open={action === "submit"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="إرسال العرض"
        description="يرى المشتري العرض فور إرساله، ولا يمكن تعديل المراجعة المرسلة؛ يمكنك إرسال مراجعة جديدة قبل الموعد."
        confirmLabel="إرسال"
        tone="primary"
        pending={pending}
        error={error}
        onConfirm={() => {
          if (q)
            void run(async () => {
              const sent = await api.rfqInvitations.submit(orgId, invitation.id, q.version, submitKey.current);
              submitKey.current = newKey();
              return sent;
            }, "أُرسل العرض إلى المشتري.");
        }}
      />
      <ConfirmDialog
        open={action === "discard"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="حذف المسودة"
        description="تُحذف المسودة نهائياً. العرض المرسل، إن وُجد، يبقى كما هو."
        confirmLabel="حذف"
        pending={pending}
        error={error}
        onConfirm={() => {
          if (q)
            void run(async () => {
              await api.rfqInvitations.discardDraft(orgId, invitation.id, q.version);
              try {
                return await api.rfqInvitations.quotation(orgId, invitation.id);
              } catch (e) {
                if (e instanceof ApiError && e.status === 404) return undefined;
                throw e;
              }
            }, "حُذفت المسودة.");
        }}
      />
      <ConfirmDialog
        open={action === "withdraw"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="سحب العرض"
        description="يرى المشتري أن العرض سُحب وسببه. يمكنك إرسال عرض جديد قبل الموعد."
        confirmLabel="سحب العرض"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        confirmDisabled={reason === "other" && !note.trim()}
        onConfirm={() => {
          if (q)
            void run(
              () => api.rfqInvitations.withdraw(orgId, invitation.id, q.version, reason, note.trim() || null),
              "سُحب العرض.",
            );
        }}
      >
        <div className="flex flex-col gap-3">
          <SelectField
            label="السبب"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value as WithdrawReason);
            }}
          >
            {WITHDRAW_REASONS.map((r) => (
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

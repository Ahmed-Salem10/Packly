import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import { api } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { ConfirmDialog } from "../../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../../components/forms";
import { formatDate, StatusTimeline } from "../../../components/StatusTimeline";
import { Badge, Button, Card, Notice } from "../../../components/ui";
import { ADMIN_KEY } from "../../../features/admin/queries";
import {
  GRANT_KIND_LABEL,
  reasonLabel,
  REQUEST_KIND_LABEL,
  REQUEST_STATUS_LABEL,
  REVOKE_REASONS,
  STATE_LABEL,
} from "../../../features/verification/labels";
import { staffOrgKey, useStaffOrganization } from "../../../features/verification/queries";
import { messageFor } from "../../../lib/messages";
import { LoadError, LoadingCard } from "../../factory/common";

/**
 * A factory's verification on its staff page (Step 4.4): grants, requests,
 * revoke (T10) and, for staff owners, override (T11). The legacy switch is
 * for buyers only.
 */
export function FactoryVerificationPanel({ orgId }: { orgId: string }) {
  const data = useStaffOrganization(orgId);
  const me = useCachedMe();
  const role = me?.staff?.role ?? "viewer";
  if (data.isPending) return <LoadingCard label="جارٍ تحميل سجل التوثيق" />;
  if (data.isError) return <LoadError error={data.error} onRetry={() => void data.refetch()} />;
  const v = data.data;
  const active = v.grants.find((g) => g.active) ?? null;
  const state = STATE_LABEL[v.state];
  const canWrite = role !== "viewer" && !v.conflict_of_interest;
  return (
    <Card className="flex flex-col gap-4 p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-title font-bold">توثيق المصنع</h2>
        {state && <Badge tone={state.tone}>{state.text}</Badge>}
      </div>
      {v.conflict_of_interest && <Notice tone="warning">أنت عضو، أو كنت عضواً، في هذه المنشأة؛ لا يمكنك تغيير توثيقها.</Notice>}
      {active && (
        <p className="text-body-sm">
          موثق منذ {formatDate(active.granted_at)} ({GRANT_KIND_LABEL[active.kind] ?? active.kind})
        </p>
      )}
      {v.open_request_id && (
        <Link to={`/admin/verification/${v.open_request_id}`} className="self-start text-label font-semibold text-primary hover:underline">
          فتح الطلب المفتوح
        </Link>
      )}
      {canWrite && active && <Revoke orgId={orgId} />}
      {canWrite && role === "owner" && !active && !v.open_request_id && <Override orgId={orgId} />}
      <h3 className="text-label font-bold">الطلبات</h3>
      <StatusTimeline
        label="طلبات التوثيق"
        events={v.requests.map((r) => ({
          key: r.id,
          title: REQUEST_KIND_LABEL[r.kind] ?? r.kind,
          status: { text: REQUEST_STATUS_LABEL[r.status] ?? r.status, tone: r.status === "approved" ? "success" : r.status === "submitted" ? "primary" : "neutral" },
          at: r.decided_at ?? r.submitted_at,
          details: (
            <span className="flex flex-col gap-1">
              {r.reasons.length > 0 && <span>الأسباب: {r.reasons.map(reasonLabel).join("، ")}</span>}
              <Link to={`/admin/verification/${r.id}`} className="font-semibold text-primary hover:underline">
                تفاصيل الطلب
              </Link>
            </span>
          ),
        }))}
      />
      {v.grants.some((g) => !g.active) && (
        <>
          <h3 className="text-label font-bold">توثيقات سابقة</h3>
          <ul className="flex flex-col gap-1 text-body-sm">
            {v.grants
              .filter((g) => !g.active)
              .map((g) => (
                <li key={g.id}>
                  {GRANT_KIND_LABEL[g.kind] ?? g.kind}: {formatDate(g.granted_at)}
                  {g.revoked_at && ` — أُلغي في ${formatDate(g.revoked_at)} (${reasonLabel(g.revoke_reason ?? "other")})`}
                </li>
              ))}
          </ul>
        </>
      )}
    </Card>
  );
}

function useAfterWrite(orgId: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: staffOrgKey(orgId) }),
      queryClient.invalidateQueries({ queryKey: ADMIN_KEY }),
    ]);
  };
}

function Revoke({ orgId }: { orgId: string }) {
  const after = useAfterWrite(orgId);
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState<string>("licence_expired");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirm = async () => {
    setPending(true);
    setError(null);
    try {
      await api.staffVerification.revoke(orgId, { reason, note: note.trim() === "" ? null : note.trim() });
      setOpen(false);
      await after();
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <>
      <div>
        <Button
          variant="danger"
          onClick={() => {
            setOpen(true);
          }}
        >
          إلغاء التوثيق
        </Button>
      </div>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="إلغاء توثيق المصنع؟"
        description="تختفي شارة التوثيق ويُبلَّغ المصنع بالسبب. يمكنه إرسال طلب جديد."
        confirmLabel="إلغاء التوثيق"
        pending={pending}
        error={error}
        onConfirm={() => void confirm()}
      >
        <div className="flex flex-col gap-3">
          <SelectField
            label="السبب"
            value={reason}
            onChange={(e) => {
              setReason(e.currentTarget.value);
            }}
          >
            {REVOKE_REASONS.map((code) => (
              <option key={code} value={code}>
                {reasonLabel(code)}
              </option>
            ))}
          </SelectField>
          <TextAreaField
            label="ملاحظة تظهر للمصنع (مطلوبة مع «أخرى»)"
            maxLength={1000}
            value={note}
            onChange={(e) => {
              setNote(e.currentTarget.value);
            }}
          />
        </div>
      </ConfirmDialog>
    </>
  );
}

function Override({ orgId }: { orgId: string }) {
  const after = useAfterWrite(orgId);
  const [open, setOpen] = useState(false);
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const confirm = async () => {
    setPending(true);
    setError(null);
    try {
      await api.staffVerification.override(orgId, note.trim());
      setOpen(false);
      await after();
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <>
      <div>
        <Button
          variant="secondary"
          onClick={() => {
            setOpen(true);
          }}
        >
          توثيق استثنائي (للمالك)
        </Button>
      </div>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        tone="primary"
        title="توثيق المصنع دون طلب؟"
        description="استثناء يُسجَّل باسمك في سجل التدقيق. اكتب سبب الاستثناء."
        confirmLabel="توثيق"
        pending={pending}
        error={error}
        confirmDisabled={note.trim() === ""}
        onConfirm={() => void confirm()}
      >
        <TextAreaField
          label="سبب الاستثناء (مطلوب)"
          maxLength={1000}
          value={note}
          onChange={(e) => {
            setNote(e.currentTarget.value);
          }}
        />
      </ConfirmDialog>
    </>
  );
}

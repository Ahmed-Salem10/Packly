import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { StaffRequest } from "../../../api/http";
import { api } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { SelectField, TextAreaField } from "../../../components/forms";
import { DownloadIcon } from "../../../components/icons";
import { formatDate } from "../../../components/StatusTimeline";
import { Badge, Button, Card, Notice } from "../../../components/ui";
import { formatBytes } from "../../../features/files/upload";
import { saveBlob } from "../../../features/files/ProtectedImage";
import {
  CHANGE_REASONS,
  DOCUMENT_LABEL,
  DOCUMENT_REASONS,
  DOCUMENT_STATUS_LABEL,
  GRANT_KIND_LABEL,
  reasonLabel,
  REJECT_REASONS,
  REQUEST_KIND_LABEL,
  REQUEST_STATUS_LABEL,
  STATE_LABEL,
} from "../../../features/verification/labels";
import { adminOrgKey, ADMIN_KEY } from "../../../features/admin/queries";
import { STAFF_QUEUE_KEY, staffOrgKey, staffRequestKey, useStaffRequest } from "../../../features/verification/queries";
import { messageFor } from "../../../lib/messages";
import { isStale, LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { NotFoundPage } from "../../NotFoundPage";
import { StaffOnly } from "../StaffOnly";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** Snapshot keys, in display order (the profile at submission). */
const SNAPSHOT_LABEL: Record<string, string> = {
  name: "اسم المصنع",
  kind: "النوع",
  governorate: "المحافظة",
  city: "المدينة",
  address: "العنوان",
  wa_phone: "رقم الواتساب",
  organization_name: "اسم المنشأة",
};

/** `/admin/verification/:requestId` (J3): documents, reviews and the decision. */
export function AdminVerificationRequestPage() {
  const { requestId = "" } = useParams();
  if (!UUID.test(requestId)) return <NotFoundPage />;
  return (
    <StaffOnly>
      <Request key={requestId} id={requestId} />
    </StaffOnly>
  );
}

function Request({ id }: { id: string }) {
  const request = useStaffRequest(id);
  const me = useCachedMe();
  // Kept here: a decision closes the request, which removes the decision panel.
  const [decided, setDecided] = useState<string | null>(null);
  if (request.isPending) return <LoadingCard label="جارٍ تحميل الطلب" lines={6} />;
  if (request.isError) return <LoadError error={request.error} onRetry={() => void request.refetch()} />;
  const r = request.data;
  const role = me?.staff?.role ?? "viewer";
  const open = r.status === "submitted";
  const canDecide = open && role !== "viewer" && !r.conflict_of_interest;
  const state = STATE_LABEL[r.state];
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle
        title={r.organization_name}
        description={`${REQUEST_KIND_LABEL[r.kind] ?? r.kind} — أُرسل في ${formatDate(r.submitted_at)}`}
        action={
          <Link to={`/admin/organizations/${r.organization_id}`} className="text-label font-semibold text-primary hover:underline">
            صفحة المنشأة وسجل التوثيق
          </Link>
        }
      />
      <div className="flex flex-wrap gap-2">
        <Badge tone={open ? "primary" : "neutral"}>{REQUEST_STATUS_LABEL[r.status] ?? r.status}</Badge>
        {state && <Badge tone={state.tone}>{state.text}</Badge>}
        {r.grant_kind && <Badge>{`التوثيق الحالي: ${GRANT_KIND_LABEL[r.grant_kind] ?? r.grant_kind}`}</Badge>}
      </div>
      {decided && <Notice tone="success">{decided}</Notice>}
      {r.conflict_of_interest && (
        <Notice tone="warning">أنت عضو، أو كنت عضواً، في هذه المنشأة. لا يمكنك مراجعة طلبها أو اتخاذ قرار فيه.</Notice>
      )}
      {open && role === "viewer" && <Notice tone="info">صلاحيتك للمشاهدة فقط؛ القرارات لأعضاء الفريق ومالكيه.</Notice>}
      <Card className="flex flex-col gap-3 p-6">
        <h2 className="text-title font-bold">بيانات المصنع عند الإرسال</h2>
        <dl className="grid gap-3 sm:grid-cols-2">
          {Object.entries(SNAPSHOT_LABEL).map(([key, label]) => {
            const value: unknown = r.profile_snapshot[key];
            return typeof value !== "string" && typeof value !== "number" ? null : (
              <div key={key} className="flex flex-col gap-0.5">
                <dt className="text-body-sm text-on-surface-variant">{label}</dt>
                <dd className="text-label font-semibold break-words">{value}</dd>
              </div>
            );
          })}
        </dl>
      </Card>
      <Documents request={r} canReview={canDecide} />
      {(r.reasons.length > 0 || r.staff_note || r.internal_note) && (
        <Card className="flex flex-col gap-2 p-6">
          <h2 className="text-title font-bold">القرار</h2>
          {r.decided_at && <p className="text-body-sm">في {formatDate(r.decided_at)}</p>}
          {r.reasons.length > 0 && <p className="text-body">الأسباب: {r.reasons.map(reasonLabel).join("، ")}</p>}
          {r.staff_note && <p className="text-body whitespace-pre-wrap break-words">ملاحظة للمصنع: {r.staff_note}</p>}
          {r.internal_note && <p className="text-body whitespace-pre-wrap break-words">ملاحظة داخلية: {r.internal_note}</p>}
        </Card>
      )}
      {canDecide && <DecisionPanel request={r} onDecided={setDecided} />}
    </div>
  );
}

function Documents({ request: r, canReview }: { request: StaffRequest; canReview: boolean }) {
  const queryClient = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const missing = r.required_documents.filter((t) => !r.documents.some((d) => d.document_type === t));
  const download = async (fileId: string, filename: string) => {
    setError(null);
    setBusy(fileId);
    try {
      saveBlob(await api.staffVerification.document(r.id, fileId), filename);
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setBusy(null);
    }
  };
  const review = async (fileId: string, status: "accepted" | "needs_changes") => {
    setError(null);
    setBusy(fileId);
    try {
      const next = await api.staffVerification.reviewDocument(r.id, fileId, {
        version: r.version,
        status,
        reason: status === "needs_changes" ? (reasons[fileId] ?? "document_unreadable") : null,
      });
      queryClient.setQueryData(staffRequestKey(r.id), next);
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: staffRequestKey(r.id) });
    } finally {
      setBusy(null);
    }
  };
  return (
    <Card className="flex flex-col gap-4 p-6">
      <h2 className="text-title font-bold">المستندات</h2>
      <p className="text-body-sm text-on-surface-variant">كل تنزيل يُسجَّل في سجل التدقيق.</p>
      {error && <Notice tone="error">{error}</Notice>}
      {missing.length > 0 && (
        <Notice tone="warning">مستندات مطلوبة غير مرفقة: {missing.map((t) => DOCUMENT_LABEL[t] ?? t).join("، ")}</Notice>
      )}
      <ul className="flex flex-col gap-3">
        {r.documents.map((d) => {
          const status = DOCUMENT_STATUS_LABEL[d.review_status] ?? { text: d.review_status, tone: "neutral" as const };
          const label = DOCUMENT_LABEL[d.document_type] ?? d.document_type;
          return (
            <li key={d.file_id} className="flex flex-col gap-3 rounded-card border border-outline-variant p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex min-w-0 flex-col gap-0.5">
                  <span className="text-label font-bold">{label}</span>
                  <span className="text-body-sm break-all text-on-surface-variant">
                    {d.filename ?? "ملف غير متاح"}
                    {d.size_bytes !== null && ` (${formatBytes(d.size_bytes)})`}
                  </span>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={status.tone}>{status.text}</Badge>
                  {d.review_reason && <span className="text-body-sm">{reasonLabel(d.review_reason)}</span>}
                </div>
              </div>
              <div className="flex flex-wrap items-end gap-2">
                {/* Not gated on `scanned`: the server decides (409 file_not_scanned
                    when a scanner is required); without one, scanned is always false. */}
                <Button variant="secondary" className="h-9" loading={busy === d.file_id} disabled={d.filename === null} onClick={() => void download(d.file_id, d.filename ?? "document")}>
                  <DownloadIcon size={16} />
                  تنزيل<span className="sr-only">: {label}</span>
                </Button>
                {canReview && (
                  <>
                    <Button className="h-9" disabled={busy !== null} onClick={() => void review(d.file_id, "accepted")}>
                      قبول<span className="sr-only">: {label}</span>
                    </Button>
                    <SelectField
                      label={`سبب الاستبدال: ${label}`}
                      className="min-w-48"
                      value={reasons[d.file_id] ?? "document_unreadable"}
                      onChange={(e) => {
                        const value = e.currentTarget.value;
                        setReasons((x) => ({ ...x, [d.file_id]: value }));
                      }}
                    >
                      {DOCUMENT_REASONS.map((code) => (
                        <option key={code} value={code}>
                          {reasonLabel(code)}
                        </option>
                      ))}
                    </SelectField>
                    <Button variant="danger" className="h-9" disabled={busy !== null} onClick={() => void review(d.file_id, "needs_changes")}>
                      يحتاج استبدال<span className="sr-only">: {label}</span>
                    </Button>
                  </>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

type Decision = "approve" | "request_changes" | "reject";

function DecisionPanel({ request: r, onDecided }: { request: StaffRequest; onDecided: (text: string | null) => void }) {
  const queryClient = useQueryClient();
  const [decision, setDecision] = useState<Decision>("approve");
  const [reasons, setReasons] = useState<string[]>([]);
  const [staffNote, setStaffNote] = useState("");
  const [internalNote, setInternalNote] = useState("");
  const [exception, setException] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const choices = decision === "reject" ? REJECT_REASONS : CHANGE_REASONS;
  const needsException = r.kind === "re_review" && (r.grant_kind === "migrated" || r.grant_kind === "override");
  const note = (v: string) => (v.trim() === "" ? null : v.trim());
  const submit = async () => {
    setPending(true);
    setError(null);
    onDecided(null);
    try {
      const next =
        decision === "approve"
          ? await api.staffVerification.approve(r.id, {
              version: r.version,
              staff_note: note(staffNote),
              internal_note: note(internalNote),
              evidence_exception: exception,
            })
          : await (decision === "reject" ? api.staffVerification.reject : api.staffVerification.requestChanges)(r.id, {
              version: r.version,
              reasons,
              staff_note: note(staffNote),
              internal_note: note(internalNote),
            });
      onDecided("تم تسجيل القرار وإبلاغ المصنع.");
      queryClient.setQueryData(staffRequestKey(r.id), next);
      // A decision can change the grant and `verified`: refresh the queue, the
      // organization's staff page and the directory (not this request: it is set).
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: STAFF_QUEUE_KEY }),
        queryClient.invalidateQueries({ queryKey: staffOrgKey(r.organization_id) }),
        queryClient.invalidateQueries({ queryKey: adminOrgKey(r.organization_id) }),
        queryClient.invalidateQueries({ queryKey: [...ADMIN_KEY, "organizations"] }),
      ]);
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: staffRequestKey(r.id) });
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="flex flex-col gap-4 p-6">
      <h2 className="text-title font-bold">اتخاذ القرار</h2>
      {error && <Notice tone="error">{error}</Notice>}
      <fieldset className="flex flex-wrap gap-4" disabled={pending}>
        <legend className="mb-2 text-label font-semibold">القرار</legend>
        {(
          [
            ["approve", "الموافقة"],
            ...(r.kind === "review" ? [["request_changes", "طلب تعديلات"] as const] : []),
            ["reject", "الرفض"],
          ] as const
        ).map(([value, label]) => (
          <label key={value} className="flex items-center gap-2 text-body">
            <input
              type="radio"
              name="decision"
              className="size-4 accent-primary"
              checked={decision === value}
              onChange={() => {
                setDecision(value);
                setReasons([]);
              }}
            />
            {label}
          </label>
        ))}
      </fieldset>
      {decision !== "approve" && (
        <fieldset className="flex flex-col gap-2" disabled={pending}>
          <legend className="mb-1 text-label font-semibold">الأسباب (سبب واحد على الأقل)</legend>
          {choices.map((code) => (
            <label key={code} className="flex items-center gap-2 text-body">
              <input
                type="checkbox"
                className="size-4 accent-primary"
                checked={reasons.includes(code)}
                onChange={(e) => {
                  const on = e.currentTarget.checked;
                  setReasons((x) => (on ? [...x, code] : x.filter((c) => c !== code)));
                }}
              />
              {reasonLabel(code)}
            </label>
          ))}
        </fieldset>
      )}
      {decision === "approve" && needsException && (
        <label className="flex items-start gap-2 text-body">
          <input
            type="checkbox"
            className="mt-1 size-4 accent-primary"
            checked={exception}
            onChange={(e) => {
              setException(e.currentTarget.checked);
            }}
          />
          الموافقة دون المجموعة الكاملة من المستندات (استثناء؛ يتطلب ملاحظة داخلية)
        </label>
      )}
      <TextAreaField
        label="ملاحظة تظهر للمصنع (اختياري، ومطلوبة مع سبب «أخرى»)"
        maxLength={1000}
        value={staffNote}
        disabled={pending}
        onChange={(e) => {
          setStaffNote(e.currentTarget.value);
        }}
      />
      <TextAreaField
        label="ملاحظة داخلية لفريق Packly (اختياري)"
        maxLength={1000}
        value={internalNote}
        disabled={pending}
        onChange={(e) => {
          setInternalNote(e.currentTarget.value);
        }}
      />
      <div>
        <Button
          variant={decision === "reject" ? "danger" : "primary"}
          loading={pending}
          disabled={decision !== "approve" && reasons.length === 0}
          onClick={() => void submit()}
        >
          {decision === "approve" ? "اعتماد التوثيق" : decision === "reject" ? "رفض الطلب" : "إرسال طلب التعديلات"}
        </Button>
      </div>
    </Card>
  );
}

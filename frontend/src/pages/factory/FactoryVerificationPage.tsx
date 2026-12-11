import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import type { DocumentWrite, StoredFile, Verification, VerificationRequestView } from "../../api/http";
import { api } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { FileDropzone } from "../../components/FileDropzone";
import { BadgeCheckIcon, TrashIcon } from "../../components/icons";
import { formatDate, StatusTimeline } from "../../components/StatusTimeline";
import { Badge, Button, buttonClass, Card, Notice } from "../../components/ui";
import { factoryKey, useOverview } from "../../features/factory/queries";
import { DOCUMENT_TYPES, formatBytes } from "../../features/files/upload";
import {
  DOCUMENT_LABEL,
  DOCUMENT_STATUS_LABEL,
  GRANT_KIND_LABEL,
  reasonLabel,
  REQUEST_KIND_LABEL,
  REQUEST_STATUS_LABEL,
  STATE_LABEL,
} from "../../features/verification/labels";
import { useVerification, verificationKey } from "../../features/verification/queries";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "../organizations/OrgLayout";
import { FactoryOnly, isStale, LoadError, LoadingCard, PageTitle } from "./common";

interface Attached {
  type: string;
  id: string;
  /** Null for a document reused from the previous request (no file details there). */
  filename: string | null;
  size: number | null;
  reused: boolean;
}

const uploaded = (type: string, file: StoredFile): Attached => ({
  type,
  id: file.id,
  filename: file.filename,
  size: file.size_bytes,
  reused: false,
});

/**
 * J4 (requirements 7, resubmission): after "changes requested", documents the
 * staff accepted may be reused; only the flagged ones must be replaced (the
 * server refuses those). History is newest first.
 */
export function reusableDocuments(data: Verification): Attached[] {
  const latest = data.history[0];
  if (data.open_request || latest?.status !== "changes_requested") return [];
  return latest.documents
    .filter((d) => d.review_status === "accepted")
    .map((d) => ({ type: d.document_type, id: d.file_id, filename: null, size: null, reused: true }));
}

export function FactoryVerificationPage() {
  return (
    <FactoryOnly>
      <VerificationScreen />
    </FactoryOnly>
  );
}

function VerificationScreen() {
  const { organization: org, role } = useOrgDetail();
  const verification = useVerification(org.id);
  const overview = useOverview(org.id);
  // Success messages live here: a submit or withdrawal swaps the panel below
  // (SubmitPanel <-> OpenRequest), which would drop a message kept inside it.
  const [announced, announce] = useState<string | null>(null);
  if (verification.isPending) return <LoadingCard label="جارٍ تحميل حالة التوثيق" lines={5} />;
  if (verification.isError) return <LoadError error={verification.error} onRetry={() => void verification.refetch()} />;
  const data = verification.data;
  const isOwner = role === "owner";
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle
        title="المستندات والتوثيق"
        description="توثيق Packly تحقق من المنصة لبيانات المصنع ومستنداته، وليس شهادة قانونية."
      />
      {announced && <Notice tone="success">{announced}</Notice>}
      <StateCard data={data} />
      {data.open_request ? (
        <OpenRequest orgId={org.id} request={data.open_request} data={data} isOwner={isOwner} announce={announce} />
      ) : (data.state === "verified" ? null : (
        <SubmitPanel orgId={org.id} data={data} ready={overview.data?.ready_to_submit === true} overviewLoaded={overview.isSuccess} isOwner={isOwner} announce={announce} />
      ))}
      <Card className="flex flex-col gap-4 p-6">
        <h2 className="text-title font-bold">السجل</h2>
        <StatusTimeline
          label="سجل طلبات التوثيق"
          events={data.history.map((r) => ({
            key: r.id,
            title: REQUEST_KIND_LABEL[r.kind] ?? r.kind,
            status: { text: REQUEST_STATUS_LABEL[r.status] ?? r.status, tone: statusTone(r.status) },
            at: r.decided_at ?? r.submitted_at,
            details: <RequestDetails request={r} />,
          }))}
        />
        {data.revocations.length > 0 && (
          <div className="flex flex-col gap-2">
            <h3 className="text-label font-bold">إلغاءات التوثيق</h3>
            <ul className="flex flex-col gap-2">
              {data.revocations.map((r) => (
                <li key={r.revoked_at} className="text-body-sm">
                  {formatDate(r.revoked_at)} — {reasonLabel(r.reason)}
                  {r.note && <span className="block whitespace-pre-wrap break-words text-on-surface-variant">{r.note}</span>}
                </li>
              ))}
            </ul>
          </div>
        )}
      </Card>
    </div>
  );
}

function statusTone(status: string): "neutral" | "primary" | "success" | "warning" | "error" {
  return status === "approved" ? "success" : status === "changes_requested" ? "warning" : status === "rejected" ? "error" : status === "submitted" ? "primary" : "neutral";
}

function StateCard({ data }: { data: Verification }) {
  const state = STATE_LABEL[data.state] ?? { text: data.state, tone: "neutral" as const, description: "" };
  return (
    <Card className="flex flex-col gap-3 p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-title font-bold">الحالة</h2>
        <Badge tone={state.tone}>
          {(data.state === "verified" || data.state === "verified_re_review") && <BadgeCheckIcon size={14} />}
          {state.text}
        </Badge>
      </div>
      <p className="text-body text-on-surface-variant">{state.description}</p>
      {data.grant && (
        <p className="text-body-sm">
          موثق منذ {formatDate(data.grant.granted_at)} ({GRANT_KIND_LABEL[data.grant.kind] ?? data.grant.kind})
        </p>
      )}
    </Card>
  );
}

function RequestDetails({ request: r }: { request: VerificationRequestView }) {
  return (
    <div className="flex flex-col gap-1.5">
      {r.reasons.length > 0 && <span>الأسباب: {r.reasons.map(reasonLabel).join("، ")}</span>}
      {r.staff_note && <span className="whitespace-pre-wrap break-words">ملاحظة فريق Packly: {r.staff_note}</span>}
      {r.documents.length > 0 && (
        <ul className="flex flex-col gap-1">
          {r.documents.map((d) => {
            const s = DOCUMENT_STATUS_LABEL[d.review_status] ?? { text: d.review_status, tone: "neutral" as const };
            return (
              <li key={d.file_id} className="flex flex-wrap items-center gap-2">
                {DOCUMENT_LABEL[d.document_type] ?? d.document_type}
                <Badge tone={s.tone}>{s.text}</Badge>
                {d.review_reason && <span>({reasonLabel(d.review_reason)})</span>}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** Upload slots, one per document type; returns the attached files. */
function DocumentSlots({
  orgId,
  types,
  required,
  attached,
  setAttached,
  disabled,
}: {
  orgId: string;
  types: string[];
  required: Set<string>;
  attached: Attached[];
  setAttached: (next: Attached[]) => void;
  disabled: boolean;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const upload = async (type: string, files: File[]) => {
    setBusy(type);
    setError(null);
    const added: Attached[] = [];
    try {
      for (const file of files) added.push(uploaded(type, await api.files.upload(orgId, file, "verification")));
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setBusy(null);
      if (added.length > 0) setAttached([...attached, ...added]);
    }
  };
  return (
    <div className="flex flex-col gap-4">
      {error && <Notice tone="error">{error}</Notice>}
      <ul className="flex flex-col gap-4">
        {types.map((type) => {
          const mine = attached.filter((a) => a.type === type);
          const label = DOCUMENT_LABEL[type] ?? type;
          return (
            <li key={type} className="flex flex-col gap-2 rounded-card border border-outline-variant p-4">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-label font-bold">{label}</h3>
                <Badge tone={required.has(type) ? "warning" : "neutral"}>{required.has(type) ? "مطلوب" : "اختياري"}</Badge>
              </div>
              {mine.length > 0 && (
                <ul className="flex flex-col gap-1">
                  {mine.map((a) => (
                    <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 text-body-sm">
                      {a.reused ? (
                        <span className="flex flex-wrap items-center gap-2">
                          <Badge tone="success">مقبول سابقاً</Badge>
                          المستند المقبول في الطلب السابق
                        </span>
                      ) : (
                        <span className="break-all">
                          {a.filename} {a.size !== null && `(${formatBytes(a.size)})`}
                        </span>
                      )}
                      <Button
                        variant="ghost"
                        className="h-8 px-2"
                        disabled={disabled}
                        onClick={() => {
                          setAttached(attached.filter((x) => x.id !== a.id));
                        }}
                      >
                        <TrashIcon size={16} />
                        إزالة<span className="sr-only">: {a.filename ?? label}</span>
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
              <FileDropzone
                label={`ارفع ${label}`}
                hint="PDF أو صورة PNG/JPEG، حتى 10 ميجابايت. يُفحص كل ملف أمنياً قبل حفظه."
                types={DOCUMENT_TYPES}
                multiple
                busy={busy === type}
                disabled={disabled || (busy !== null && busy !== type)}
                onFiles={(f) => void upload(type, f)}
                onRejected={setError}
              />
            </li>
          );
        })}
      </ul>
    </div>
  );
}

// The types come from the server's own lists (required/optional documents).
const toWrite = (attached: Attached[]): DocumentWrite[] =>
  attached.map((a) => ({ document_type: a.type as DocumentWrite["document_type"], file_id: a.id }));

function SubmitPanel({
  orgId,
  data,
  ready,
  overviewLoaded,
  isOwner,
  announce,
}: {
  orgId: string;
  data: Verification;
  ready: boolean;
  overviewLoaded: boolean;
  isOwner: boolean;
  announce: (text: string | null) => void;
}) {
  const queryClient = useQueryClient();
  const [attached, setAttached] = useState<Attached[]>(() => reusableDocuments(data));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const required = new Set(data.required_documents);
  const missing = data.required_documents.filter((t) => !attached.some((a) => a.type === t));
  if (!isOwner) {
    return (
      <Card className="p-6">
        <Notice tone="info">إرسال طلب التوثيق ورفع مستنداته متاحان لمالك المنشأة فقط.</Notice>
      </Card>
    );
  }
  const submit = async () => {
    setPending(true);
    setError(null);
    announce(null);
    try {
      const next = await api.verification.submit(orgId, toWrite(attached));
      announce("أُرسل طلب التوثيق. سيراجعه فريق Packly.");
      queryClient.setQueryData(verificationKey(orgId), next);
      await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="flex flex-col gap-4 p-6">
      <h2 className="text-title font-bold">إرسال طلب التوثيق</h2>
      {error && <Notice tone="error">{error}</Notice>}
      {overviewLoaded && !ready && (
        <Notice tone="warning">
          أكمل العناصر المطلوبة في ملف المصنع أولاً.{" "}
          <Link to={`/o/${orgId}/factory/setup`} className="font-semibold underline">
            خطوات الإعداد
          </Link>
        </Notice>
      )}
      <DocumentSlots
        orgId={orgId}
        types={[...data.required_documents, ...data.optional_documents]}
        required={required}
        attached={attached}
        setAttached={setAttached}
        disabled={pending}
      />
      {missing.length > 0 && (
        <p className="text-body-sm text-on-surface-variant">
          مستندات مطلوبة لم تُرفع بعد: {missing.map((t) => DOCUMENT_LABEL[t] ?? t).join("، ")}
        </p>
      )}
      <div>
        <Button loading={pending} disabled={!ready || missing.length > 0} onClick={() => void submit()}>
          إرسال الطلب
        </Button>
      </div>
    </Card>
  );
}

function OpenRequest({
  orgId,
  request,
  data,
  isOwner,
  announce,
}: {
  orgId: string;
  request: VerificationRequestView;
  data: Verification;
  isOwner: boolean;
  announce: (text: string | null) => void;
}) {
  const queryClient = useQueryClient();
  const [attached, setAttached] = useState<Attached[]>([]);
  const [pending, setPending] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (action: () => Promise<Verification>, success: string) => {
    setPending(true);
    setError(null);
    announce(null);
    try {
      const next = await action();
      setAttached([]);
      setConfirm(false);
      announce(success);
      queryClient.setQueryData(verificationKey(orgId), next);
      await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="flex flex-col gap-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-title font-bold">الطلب الحالي: {REQUEST_KIND_LABEL[request.kind] ?? request.kind}</h2>
        <span className="text-body-sm text-on-surface-variant">أُرسل في {formatDate(request.submitted_at)}</span>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      <RequestDetails request={request} />
      {isOwner ? (
        <>
          <details className="rounded-card border border-outline-variant p-4">
            <summary className="cursor-pointer text-label font-semibold">إضافة مستندات إلى الطلب</summary>
            <div className="mt-4 flex flex-col gap-4">
              <DocumentSlots
                orgId={orgId}
                types={[...data.required_documents, ...data.optional_documents]}
                required={new Set()}
                attached={attached}
                setAttached={setAttached}
                disabled={pending}
              />
              <div>
                <Button
                  loading={pending}
                  disabled={attached.length === 0}
                  onClick={() => void run(() => api.verification.addDocuments(orgId, request.id, request.version, toWrite(attached)), "أُضيفت المستندات إلى الطلب.")}
                >
                  إضافة المستندات
                </Button>
              </div>
            </div>
          </details>
          <div>
            <Button
              variant="danger"
              disabled={pending}
              onClick={() => {
                setConfirm(true);
              }}
            >
              سحب الطلب
            </Button>
          </div>
          <ConfirmDialog
            open={confirm}
            onOpenChange={setConfirm}
            title="سحب طلب التوثيق؟"
            description="سيتوقف فريق Packly عن مراجعة هذا الطلب. يمكنك إرسال طلب جديد لاحقاً."
            confirmLabel="سحب الطلب"
            pending={pending}
            error={error}
            onConfirm={() => void run(() => api.verification.withdraw(orgId, request.id, request.version), "سُحب الطلب.")}
          />
        </>
      ) : (
        <p className="text-body-sm text-on-surface-variant">إضافة المستندات وسحب الطلب متاحان لمالك المنشأة فقط.</p>
      )}
      <Link to={`/o/${orgId}`} className={buttonClass("ghost") + " self-start"}>
        العودة إلى لوحة المصنع
      </Link>
    </Card>
  );
}

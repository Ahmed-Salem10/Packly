import { HowItWorks } from "../../components/HowItWorks";
import { Link } from "react-router";
import type { FactoryOverview, Verification } from "../../api/http";
import { Checklist } from "../../components/Checklist";
import { BadgeCheckIcon } from "../../components/icons";
import { formatDate } from "../../components/StatusTimeline";
import { Badge, buttonClass, Card, Notice } from "../../components/ui";
import { actionLabel, ITEM_LABEL, ITEM_SCREEN } from "../../features/factory/labels";
import { useOverview } from "../../features/factory/queries";
import { DOCUMENT_LABEL, reasonLabel, STATE_LABEL } from "../../features/verification/labels";
import { useVerification } from "../../features/verification/queries";
import { useVocabulary } from "../../features/vocabulary/queries";
import { unitLabel } from "../../features/factory/labels";
import { useOrgDetail } from "../organizations/OrgLayout";
import { LoadError, LoadingCard } from "./common";
import { SubscriptionCard, SubscriptionNotice } from "./SubscriptionCard";

/** Basic factory dashboard (requirements 6): Phase 4 data only. */
export function FactoryDashboard({ created }: { created: boolean }) {
  const { organization: org, role, member_count } = useOrgDetail();
  const overview = useOverview(org.id);
  const verification = useVerification(org.id);
  const base = `/o/${org.id}/factory`;
  const canAct = role !== "viewer";
  return (
    <div className="flex max-w-5xl flex-col gap-6">
      {created && <Notice tone="success">تم إنشاء المنشأة، وأنت مالكها. ابدأ بإعداد ملف المصنع.</Notice>}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-headline font-bold break-words">{org.name}</h1>
          <p className="text-body text-on-surface-variant">لوحة المصنع: ما ينقص ملفك وحالة التوثيق.</p>
        </div>
        <div className="flex flex-wrap gap-3">
          {overview.data && !overview.data.ready_to_submit && canAct && (
            <Link to={`${base}/setup`} className={buttonClass("primary")}>
              متابعة الإعداد
            </Link>
          )}
          <HowItWorks side="factory" />
        </div>
      </div>
      <SubscriptionNotice orgId={org.id} />
      <div className="grid gap-4 lg:grid-cols-2">
        <section aria-label="التوثيق">
          {verification.isPending ? (
            <LoadingCard label="جارٍ تحميل حالة التوثيق" />
          ) : verification.isError ? (
            <LoadError error={verification.error} onRetry={() => void verification.refetch()} />
          ) : (
            <VerificationCard data={verification.data} overview={overview.data} base={base} canAct={role === "owner"} />
          )}
        </section>
        <section aria-label="اكتمال الملف">
          {overview.isPending ? (
            <LoadingCard label="جارٍ تحميل اكتمال الملف" />
          ) : overview.isError ? (
            <LoadError error={overview.error} onRetry={() => void overview.refetch()} />
          ) : (
            <Card className="flex h-full flex-col gap-4 p-6">
              <h2 id="card-completeness" className="text-title font-bold">
                اكتمال الملف
              </h2>
              <Checklist
                label="عناصر ملف المصنع"
                items={overview.data.completeness.map((i) => ({
                  key: i.item,
                  label: ITEM_LABEL[i.item] ?? i.item,
                  done: i.done,
                  required: i.required,
                  to: canAct ? `${base}/${ITEM_SCREEN[i.item] ?? "profile"}` : undefined,
                }))}
              />
            </Card>
          )}
        </section>
        {overview.data && <CapabilitiesCard data={overview.data} base={base} />}
        {verification.data && <DocumentsCard data={verification.data} base={base} />}
        {overview.data && <ActionsCard data={overview.data} base={base} canAct={canAct} />}
        <section aria-label="الاشتراك">
          <SubscriptionCard orgId={org.id} name={org.name} />
        </section>
        <section aria-label="الفريق">
          <Card className="flex h-full flex-col gap-3 p-6">
            <h2 id="card-team" className="text-title font-bold">
              الفريق
            </h2>
            <p className="text-body">
              عدد الأعضاء: <span className="font-semibold tabular-nums">{member_count}</span>
            </p>
            <div className="flex flex-wrap gap-2">
              <Link to={`/o/${org.id}/members`} className={buttonClass("secondary")}>
                الأعضاء
              </Link>
              {role === "owner" && (
                <Link to={`/o/${org.id}/invitations`} className={buttonClass("secondary")}>
                  الدعوات المعلقة
                </Link>
              )}
            </div>
          </Card>
        </section>
      </div>
    </div>
  );
}

/** The latest decided request, if any (history is newest first). */
function latestDecided(data: Verification) {
  return data.history.find((r) => r.status !== "submitted" && r.status !== "withdrawn") ?? null;
}

function VerificationCard({
  data,
  overview,
  base,
  canAct,
}: {
  data: Verification;
  overview: FactoryOverview | undefined;
  base: string;
  canAct: boolean;
}) {
  const state = STATE_LABEL[data.state] ?? { text: data.state, tone: "neutral" as const, description: "" };
  const latest = latestDecided(data);
  const revocation = data.revocations[0];
  const showReasons = data.state === "action_needed" || data.state === "rejected";
  let next: { text: string; to: string } | null = null;
  if (data.state === "action_needed") next = { text: "استبدل المستندات وأرسل طلباً جديداً", to: `${base}/verification` };
  else if (["unverified", "rejected", "revoked"].includes(data.state)) {
    next = overview?.ready_to_submit
      ? { text: "أرسل طلب التوثيق", to: `${base}/verification` }
      : { text: "أكمل ملف المصنع أولاً", to: `${base}/setup` };
  }
  return (
    <Card className="flex h-full flex-col gap-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="card-verification" className="text-title font-bold">
          التوثيق
        </h2>
        <Badge tone={state.tone}>
          {(data.state === "verified" || data.state === "verified_re_review") && <BadgeCheckIcon size={14} />}
          {state.text}
        </Badge>
      </div>
      <p className="text-body text-on-surface-variant">{state.description}</p>
      {data.grant && <p className="text-body-sm">موثق منذ {formatDate(data.grant.granted_at)}</p>}
      {data.open_request && <p className="text-body-sm">أُرسل الطلب في {formatDate(data.open_request.submitted_at)}</p>}
      {showReasons && latest && latest.reasons.length > 0 && (
        <div className="flex flex-col gap-1">
          <span className="text-label font-semibold">الأسباب</span>
          <ul className="flex flex-wrap gap-2">
            {latest.reasons.map((r) => (
              <li key={r}>
                <Badge tone="warning">{reasonLabel(r)}</Badge>
              </li>
            ))}
          </ul>
        </div>
      )}
      {showReasons && latest?.staff_note && (
        <blockquote className="rounded-control bg-surface-low px-3 py-2 text-body-sm whitespace-pre-wrap break-words">
          <span className="font-semibold">ملاحظة فريق Packly: </span>
          {latest.staff_note}
        </blockquote>
      )}
      {data.state === "revoked" && revocation && (
        <p className="text-body-sm">
          سبب الإلغاء: {reasonLabel(revocation.reason)}
          {revocation.note && <span className="block whitespace-pre-wrap break-words">{revocation.note}</span>}
        </p>
      )}
      {next &&
        (canAct ? (
          <Link to={next.to} className={buttonClass("primary") + " self-start"}>
            {next.text}
          </Link>
        ) : (
          <p className="text-body-sm text-on-surface-variant">الخطوة التالية (للمالك): {next.text}</p>
        ))}
      <Link to={`${base}/verification`} className="self-start text-label font-semibold text-primary hover:underline">
        تفاصيل التوثيق والسجل
      </Link>
    </Card>
  );
}

function CapabilitiesCard({ data, base }: { data: FactoryOverview; base: string }) {
  const vocabulary = useVocabulary();
  const c = data.capabilities;
  return (
    <section aria-label="المنتجات والخدمات">
      <Card className="flex h-full flex-col gap-3 p-6">
        <h2 id="card-capabilities" className="text-title font-bold">
          المنتجات والخدمات
        </h2>
        {c.count === 0 ? (
          <p className="text-body text-on-surface-variant">لم تضف أي منتج أو خدمة بعد. أضف واحداً على الأقل ليكتمل ملفك.</p>
        ) : (
          <dl className="grid gap-3 sm:grid-cols-2">
            <div>
              <dt className="text-body-sm text-on-surface-variant">العدد</dt>
              <dd className="text-label font-semibold tabular-nums">{c.count}</dd>
            </div>
            <div>
              <dt className="text-body-sm text-on-surface-variant">مدة التنفيذ</dt>
              <dd className="text-label font-semibold">
                {c.lead_days_min === c.lead_days_max
                  ? `${String(c.lead_days_min)} يوم`
                  : `من ${String(c.lead_days_min)} إلى ${String(c.lead_days_max)} يوم`}
              </dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-body-sm text-on-surface-variant">أنواع التغليف</dt>
              <dd className="text-label font-semibold">{c.packaging_types.map((p) => p.label_ar).join("، ")}</dd>
            </div>
            <div className="sm:col-span-2">
              <dt className="text-body-sm text-on-surface-variant">الحد الأدنى للطلب</dt>
              <dd className="flex flex-col text-label font-semibold">
                {c.moq_ranges.map((r) => (
                  <span key={r.unit}>
                    {r.min === r.max ? String(r.min) : `${String(r.min)}–${String(r.max)}`}{" "}
                    {unitLabel(vocabulary.data?.units ?? {}, "moq", r.unit)}
                  </span>
                ))}
              </dd>
            </div>
          </dl>
        )}
        {c.inactive_value_entries.length > 0 && (
          <Notice tone="warning">
            {`${String(c.inactive_value_entries.length)} من منتجاتك تستخدم قيماً لم تعد متاحة. اختر بديلاً لها.`}
          </Notice>
        )}
        <Link to={`${base}/products`} className="self-start text-label font-semibold text-primary hover:underline">
          إدارة المنتجات والخدمات
        </Link>
      </Card>
    </section>
  );
}

/** Per required document type: missing, uploaded, accepted or needs replacement. */
export function documentStatus(data: Verification, type: string): { text: string; tone: "neutral" | "primary" | "success" | "warning"; reason?: string | null } {
  const open = data.open_request?.documents.find((d) => d.document_type === type);
  if (open) {
    if (open.review_status === "accepted") return { text: "مقبول", tone: "success" };
    if (open.review_status === "needs_changes") return { text: "يحتاج استبدال", tone: "warning", reason: open.review_reason };
    return { text: "مرفوع — بانتظار المراجعة", tone: "primary" };
  }
  for (const request of data.history) {
    const doc = request.documents.find((d) => d.document_type === type);
    if (!doc) continue;
    if (doc.review_status === "needs_changes") return { text: "يحتاج استبدال", tone: "warning", reason: doc.review_reason };
    if (request.status === "approved" && doc.review_status === "accepted") return { text: "مقبول", tone: "success" };
    break;
  }
  return { text: "غير مرفوع", tone: "neutral" };
}

function DocumentsCard({ data, base }: { data: Verification; base: string }) {
  return (
    <section aria-label="المستندات المطلوبة">
      <Card className="flex h-full flex-col gap-3 p-6">
        <h2 id="card-documents" className="text-title font-bold">
          المستندات المطلوبة
        </h2>
        <ul className="flex flex-col gap-2">
          {data.required_documents.map((type) => {
            const status = documentStatus(data, type);
            return (
              <li key={type} className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-body">{DOCUMENT_LABEL[type] ?? type}</span>
                <span className="flex flex-col items-end gap-0.5">
                  <Badge tone={status.tone}>{status.text}</Badge>
                  {status.reason && <span className="text-label-sm text-on-surface-variant">{reasonLabel(status.reason)}</span>}
                </span>
              </li>
            );
          })}
        </ul>
        <Link to={`${base}/verification`} className="self-start text-label font-semibold text-primary hover:underline">
          المستندات والتوثيق
        </Link>
      </Card>
    </section>
  );
}

function ActionsCard({ data, base, canAct }: { data: FactoryOverview; base: string; canAct: boolean }) {
  return (
    <section aria-label="الإجراءات المطلوبة">
      <Card className="flex h-full flex-col gap-3 p-6">
        <h2 id="card-actions" className="text-title font-bold">
          الإجراءات المطلوبة
        </h2>
        {data.actions.length === 0 ? (
          <p className="text-body text-on-surface-variant">لا توجد إجراءات مطلوبة الآن.</p>
        ) : (
          <ol className="flex list-decimal flex-col gap-2 ps-5">
            {data.actions.map((a) => {
              const { text, screen } = actionLabel(a);
              return (
                <li key={a} className="text-body">
                  {canAct ? (
                    <Link to={`${base}/${screen}`} className="font-semibold text-primary hover:underline">
                      {text}
                    </Link>
                  ) : (
                    text
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </Card>
    </section>
  );
}

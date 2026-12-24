import { Link } from "react-router";
import type { Rfq } from "../../api/http";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, buttonClass, Card } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { formatMoney } from "../../features/quotations/money";
import { useBuyerQuotations } from "../../features/quotations/queries";
import { labelOf, WITHDRAW_REASONS } from "../../features/rfq/labels";
import { LoadError } from "../factory/common";

/**
 * The quotations received for a published (or later) RFQ (E28): open as
 * they arrive (PD5-21), in invitation order, with coverage and totals as
 * stated; the comparison and each quotation's page carry the details.
 */
export function QuotationsSection({ orgId, rfq }: { orgId: string; rfq: Rfq }) {
  const quotations = useBuyerQuotations(orgId, rfq.id);
  return (
    <section aria-label="العروض المستلمة" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="quotations-title" className="text-title font-semibold">
          العروض المستلمة
        </h2>
        <Link to={`/o/${orgId}/rfqs/${rfq.id}/compare`} className={buttonClass("secondary")}>
          مقارنة العروض
        </Link>
      </div>
      {quotations.isPending ? (
        <p className="text-body text-on-surface-variant">جارٍ تحميل العروض…</p>
      ) : quotations.isError ? (
        <LoadError error={quotations.error} onRetry={() => void quotations.refetch()} />
      ) : quotations.data.length === 0 ? (
        <Card className="p-5">
          <p className="text-body text-on-surface-variant">لم يصل أي عرض بعد.</p>
        </Card>
      ) : (
        <ul aria-label="العروض المستلمة" className="flex flex-col gap-3">
          {quotations.data.map((q) => (
            <li key={q.id}>
              <Card className="flex flex-wrap items-center justify-between gap-3 p-5">
                <div className="flex min-w-0 items-center gap-3">
                  <OrgLogo orgId={q.factory.organization_id} fileId={q.factory.logo_file_id} type="factory" viewerOrgId={orgId} className="size-10 rounded-control" />
                  <div className="flex min-w-0 flex-col gap-1">
                    <Link
                      to={`/o/${orgId}/rfqs/${rfq.id}/quotations/${q.id}`}
                      className="font-semibold text-primary underline-offset-4 hover:underline"
                    >
                      {q.factory.name}
                    </Link>
                    <span className="text-body-sm text-on-surface-variant">
                      {q.status === "withdrawn"
                        ? `مسحوب — ليس عرضاً سارياً${q.withdraw_reason ? ` (${labelOf(WITHDRAW_REASONS, q.withdraw_reason)})` : ""}`
                        : [
                            `المراجعة ${String(q.current_revision_no ?? "")}`,
                            q.coverage
                              ? `يسعّر ${String(q.coverage.quoted_items)} من ${String(q.coverage.rfq_items)} بنود`
                              : null,
                            q.submitted_at ? formatCairo(q.submitted_at) : null,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                    </span>
                  </div>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  {q.factory.verified && <Badge tone="success">موثّق</Badge>}
                  {q.expired && <Badge tone="error">انتهت صلاحيته</Badge>}
                  {q.total && <span className="font-semibold">{formatMoney(q.total)} شامل الضريبة كما ذكرها المصنع</span>}
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

import { Link } from "react-router";
import type { RfqSummary } from "../../api/http";
import { buttonClass, cx } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { formatMoney } from "../../features/quotations/money";
import { RfqStatusBadge } from "./common";

const COLUMNS = "lg:grid lg:grid-cols-[minmax(0,2.4fr)_minmax(0,1.6fr)_minmax(0,1fr)_minmax(0,1.3fr)_9.5rem] lg:items-center lg:gap-4";

/** Requests as table rows on wide screens and cards on narrow ones: one markup. */
export function RfqRows({ orgId, items, label }: { orgId: string; items: RfqSummary[]; label: string }) {
  return (
    <div className="flex flex-col gap-3 lg:gap-0 lg:overflow-hidden lg:rounded-card lg:border lg:border-outline-variant lg:bg-surface-lowest">
      <div aria-hidden="true" className={cx("hidden bg-surface-low px-5 py-3 text-body-sm font-semibold text-on-surface-variant", COLUMNS)}>
        <span>الطلب</span>
        <span>آخر موعد للعروض</span>
        <span>العروض</span>
        <span>الحالة</span>
        <span />
      </div>
      <ul aria-label={label} className="flex flex-col gap-3 lg:gap-0 lg:divide-y lg:divide-outline-variant">
        {items.map((rfq) => {
          const open = rfq.quotation_count > 0;
          return (
            <li key={rfq.id} className={cx("flex flex-col gap-3 rounded-card border border-outline-variant bg-surface-lowest p-4 lg:rounded-none lg:border-0 lg:px-5", COLUMNS)}>
              <div className="flex min-w-0 flex-col">
                <Link to={`/o/${orgId}/rfqs/${rfq.id}`} className="text-label font-semibold break-words text-primary hover:underline">
                  {rfq.title}
                </Link>
                <span className="text-body-sm text-on-surface-variant">رقم {rfq.number} · {rfq.item_count} بند</span>
              </div>
              <span className="text-body-sm">
                <span className="text-on-surface-variant lg:hidden">آخر موعد للعروض: </span>
                {formatCairo(rfq.quote_deadline)}
              </span>
              <span className="flex flex-col text-label tabular-nums">
                <span><span className="text-body-sm text-on-surface-variant lg:hidden">العروض: </span>{rfq.quotation_count}</span>
                {rfq.lowest_total !== null && (
                  <span className="text-body-sm text-on-surface-variant">أقل إجمالي كامل: {formatMoney(rfq.lowest_total)}</span>
                )}
              </span>
              <span><RfqStatusBadge status={rfq.effective_status} /></span>
              <Link
                to={`/o/${orgId}/rfqs/${rfq.id}${open ? "/compare" : ""}`}
                aria-label={`${open ? "مقارنة العروض" : "عرض التفاصيل"}: طلب رقم ${String(rfq.number)}`}
                className={buttonClass("secondary", true)}
              >
                {open ? "مقارنة العروض" : "عرض التفاصيل"}
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

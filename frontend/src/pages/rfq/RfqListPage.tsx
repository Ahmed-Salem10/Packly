import { useState } from "react";
import { Link } from "react-router";
import type { RfqStatus } from "../../api/http";
import { SelectField } from "../../components/forms";
import { PlusIcon } from "../../components/icons";
import { buttonClass, Card, TextField } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { RFQ_STATUS } from "../../features/rfq/labels";
import { useRfqList } from "../../features/rfq/queries";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly, RfqStatusBadge } from "./common";

/** `/o/:orgId/rfqs` (FR-RFQ-13): the buyer's RFQs by effective status. */
export function RfqListPage() {
  return (
    <BuyerOnly>
      <RfqList />
    </BuyerOnly>
  );
}

function RfqList() {
  const { organization, role } = useOrgDetail();
  const [status, setStatus] = useState<RfqStatus | "">("");
  const [q, setQ] = useState("");
  const list = useRfqList(organization.id, status, q.trim());
  const canCreate = role !== "viewer";
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="طلبات التسعير"
        description="اطلب عروض أسعار من المصانع الموثقة وقارن بينها."
        action={
          canCreate ? (
            <Link
              to={`/o/${organization.id}/rfqs/new`}
              className={buttonClass()}
            >
              <PlusIcon size={18} />
              طلب تسعير جديد
            </Link>
          ) : undefined
        }
      />
      <div className="flex flex-wrap gap-4">
        <SelectField
          label="الحالة"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as RfqStatus | "");
          }}
        >
          <option value="">كل الحالات</option>
          {(Object.keys(RFQ_STATUS) as RfqStatus[]).map((s) => (
            <option key={s} value={s}>
              {RFQ_STATUS[s].label}
            </option>
          ))}
        </SelectField>
        <TextField
          label="بحث في العنوان"
          type="search"
          maxLength={100}
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
          }}
        />
      </div>
      {list.isPending ? (
        <LoadingCard label="جارٍ تحميل طلبات التسعير" />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => void list.refetch()} />
      ) : list.data.items.length === 0 ? (
        <Card>
          <p className="text-body text-on-surface-variant">
            لا توجد طلبات تسعير بعد.
          </p>
        </Card>
      ) : (
        <ul className="flex flex-col gap-3" aria-label="طلبات التسعير">
          {list.data.items.map((rfq) => (
            <li key={rfq.id}>
              <Card>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div className="flex min-w-0 flex-col gap-1">
                    <Link
                      to={`/o/${organization.id}/rfqs/${rfq.id}`}
                      className="text-title font-semibold break-words text-primary hover:underline"
                    >
                      {rfq.title}
                    </Link>
                    <span className="text-body-sm text-on-surface-variant">
                      رقم {rfq.number} · {rfq.item_count} بند · آخر موعد للعروض:{" "}
                      {formatCairo(rfq.quote_deadline)}
                    </span>
                  </div>
                  <RfqStatusBadge status={rfq.effective_status} />
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

import { useState } from "react";
import { Link } from "react-router";
import type { RfqInvitationStatusFilter } from "../../api/http";
import { SelectField } from "../../components/forms";
import { Badge, Card } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { useFactoryInvitations } from "../../features/quotations/queries";
import { INVITATION_STATUS, QUOTATION_STATUS } from "../../features/rfq/labels";
import { FactoryOnly, LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";

const FILTERS: { value: RfqInvitationStatusFilter | ""; label: string }[] = [
  { value: "", label: "الكل" },
  { value: "pending", label: "بانتظار الرد" },
  { value: "accepted", label: "مقبولة" },
  { value: "declined", label: "مرفوضة" },
  { value: "expired", label: "انتهت دون رد" },
];

/** `/o/:orgId/rfq-invitations`: RFQs the factory was invited to (E16). */
export function FactoryInvitationsPage() {
  return (
    <FactoryOnly>
      <List />
    </FactoryOnly>
  );
}

function List() {
  const { organization } = useOrgDetail();
  const [status, setStatus] = useState<RfqInvitationStatusFilter | "">("");
  const page = useFactoryInvitations(organization.id, status);
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="طلبات التسعير الواردة"
        description="الطلبات التي دعاك المشترون لتقديم عروض عليها."
      />
      <div className="max-w-xs">
        <SelectField
          label="الحالة"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as RfqInvitationStatusFilter | "");
          }}
        >
          {FILTERS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </SelectField>
      </div>
      {page.isPending ? (
        <LoadingCard label="جارٍ تحميل الدعوات" />
      ) : page.isError ? (
        <LoadError error={page.error} onRetry={() => void page.refetch()} />
      ) : page.data.items.length === 0 ? (
        <Card className="p-5">
          <p className="text-body text-on-surface-variant">لا توجد دعوات بعد.</p>
        </Card>
      ) : (
        <ul aria-label="الدعوات الواردة" className="flex flex-col gap-3">
          {page.data.items.map((inv) => {
            const s = INVITATION_STATUS[inv.effective_status];
            const q = inv.quotation_status ? QUOTATION_STATUS[inv.quotation_status] : null;
            return (
              <li key={inv.id}>
                <Card className="flex flex-wrap items-center justify-between gap-3 p-5">
                  <div className="flex flex-col gap-1">
                    <Link
                      to={`/o/${organization.id}/rfq-invitations/${inv.id}`}
                      className="font-semibold text-primary underline-offset-4 hover:underline"
                    >
                      {inv.rfq_title}
                    </Link>
                    <span className="text-body-sm text-on-surface-variant">
                      {inv.buyer_name} · طلب رقم {inv.rfq_number} · آخر موعد {formatCairo(inv.quote_deadline)}
                    </span>
                  </div>
                  <div className="flex gap-2">
                    {s && <Badge tone={s.tone}>{s.label}</Badge>}
                    {q && <Badge tone={q.tone}>{q.label}</Badge>}
                  </div>
                </Card>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

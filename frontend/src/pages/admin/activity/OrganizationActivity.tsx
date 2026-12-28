import type { OrgType, OwnerActivity } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { Badge } from "../../../components/ui";
import { formatDay, useOrganizationActivity } from "../../../features/admin/activity";
import { formatBytes } from "../../../features/files/upload";
import { formatMoney } from "../../../features/quotations/money";
import { INVITATION_STATUS, QUOTATION_STATUS, RFQ_STATUS } from "../../../features/rfq/labels";
import { LoadError, LoadingCard } from "../../factory/common";
import { Line, OrderLines, Section } from "./parts";

const PURPOSE: Record<string, string> = {
  general: "عام أو محادثة",
  gallery: "معرض الصور",
  verification: "توثيق",
  rfq: "طلب تسعير",
  quotation: "عرض سعر",
  logo: "اللوجو",
};

/** Everything the organization did, on its staff page; for the Packly owner. */
export function OrganizationActivity({ orgId, type }: { orgId: string; type: OrgType }) {
  const me = useCachedMe();
  return me?.staff?.role === "owner" ? <Loaded orgId={orgId} type={type} /> : null;
}

function Loaded({ orgId, type }: { orgId: string; type: OrgType }) {
  const activity = useOrganizationActivity(orgId);
  if (activity.isPending) return <LoadingCard label="جارٍ تحميل نشاط المنشأة" />;
  if (activity.isError) return <LoadError error={activity.error} onRetry={() => void activity.refetch()} />;
  return <Activity data={activity.data} type={type} />;
}

const Empty = ({ children }: { children: string }) => <p className="text-body text-on-surface-variant">{children}</p>;

function Activity({ data, type }: { data: OwnerActivity; type: OrgType }) {
  const count = (total: number) =>
    total > data.limit ? `آخر ${String(data.limit)} من ${String(total)}` : `العدد: ${String(total)}`;
  const requests = data.rfq_counts.reduce((sum, c) => sum + c.count, 0);
  const drafts = data.rfq_counts.find((c) => c.status === "draft")?.count ?? 0;
  return (
    <>
      <Section title="أوامر الشراء" note={`${count(data.order_count)}، بقيمة ${formatMoney(data.order_value)}`}>
        {data.orders.length === 0 ? <Empty>مفيش أوامر شراء لحد دلوقتي.</Empty> : <OrderLines orders={data.orders} label="أوامر شراء المنشأة" />}
      </Section>
      {type === "buyer" && (
        <Section title="طلبات التسعير" note={`${count(requests)}، منهم مسودات: ${String(drafts)}`}>
          {data.rfqs.length === 0 ? (
            <Empty>المشتري لسه ما كتبش أي طلب.</Empty>
          ) : (
            <ul aria-label="طلبات تسعير المنشأة" className="flex flex-col divide-y divide-outline-variant">
              {data.rfqs.map((r) => (
                <Line
                  key={r.id}
                  title={`طلب رقم ${String(r.number)}: ${r.title}`}
                  sub={
                    r.status === "draft"
                      ? `اتكتب ${formatDay(r.created_at)} ولسه ما اتبعتش`
                      : `اتبعت ${formatDay(r.published_at)}، مصانع اتدعت: ${String(r.invited)}، عروض: ${String(r.quotations)}`
                  }
                >
                  <Badge tone={RFQ_STATUS[r.status].tone}>{RFQ_STATUS[r.status].label}</Badge>
                </Line>
              ))}
            </ul>
          )}
        </Section>
      )}
      {type === "factory" && (
        <Section title="الدعوات وعروض الأسعار" note={count(data.invitation_count)}>
          {data.invitations.length === 0 ? (
            <Empty>المصنع لسه ما اتدعاش لأي طلب.</Empty>
          ) : (
            <ul aria-label="دعوات المصنع" className="flex flex-col divide-y divide-outline-variant">
              {data.invitations.map((i) => (
                <Line
                  key={i.id}
                  title={`طلب رقم ${String(i.rfq_number)}: ${i.rfq_title}`}
                  sub={<><bdi>{i.buyer_name}</bdi>، اتدعى {formatDay(i.invited_at)}</>}
                >
                  {i.total && <span className="font-semibold">{formatMoney(i.total)}</span>}
                  <Badge tone={INVITATION_STATUS[i.status]?.tone ?? "neutral"}>{INVITATION_STATUS[i.status]?.label ?? i.status}</Badge>
                  {i.quotation_status && (
                    <Badge tone={QUOTATION_STATUS[i.quotation_status]?.tone ?? "neutral"}>
                      العرض: {QUOTATION_STATUS[i.quotation_status]?.label ?? i.quotation_status}
                    </Badge>
                  )}
                </Line>
              ))}
            </ul>
          )}
        </Section>
      )}
      {type === "buyer" && (
        <Section title="التصميمات" note={`${count(data.design_count)}${data.has_brand_kit ? "، وعنده براند محفوظ" : ""}`}>
          {data.designs.length === 0 ? (
            <Empty>مفيش تصميمات محفوظة.</Empty>
          ) : (
            <ul aria-label="تصميمات المنشأة" className="flex flex-col divide-y divide-outline-variant">
              {data.designs.map((d) => (
                <Line key={d.id} title={d.name} sub={`آخر تعديل ${formatDay(d.updated_at)}`}>
                  {d.kind === "template" && <Badge>قالب</Badge>}
                </Line>
              ))}
            </ul>
          )}
        </Section>
      )}
      <Section title="الملفات" note={`${count(data.file_count)}، ${formatBytes(data.file_bytes)}`}>
        {data.files.length === 0 ? (
          <Empty>مفيش ملفات مرفوعة.</Empty>
        ) : (
          <ul aria-label="ملفات المنشأة" className="flex max-h-96 flex-col divide-y divide-outline-variant overflow-y-auto">
            {data.files.map((f) => (
              <Line key={f.id} title={<bdi>{f.filename}</bdi>} sub={`${formatBytes(f.size_bytes)}، ${formatDay(f.created_at)}`}>
                <Badge>{PURPOSE[f.purpose] ?? f.purpose}</Badge>
              </Line>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

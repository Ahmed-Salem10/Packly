import { type ReactNode, useMemo, useState } from "react";
import { Link, useParams } from "react-router";
import type { Comparison, ComparisonColumn } from "../../api/http";
import { SelectField } from "../../components/forms";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, buttonClass, Card, Notice } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { formatMoney, formatUnitPrice } from "../../features/quotations/money";
import { useComparison } from "../../features/quotations/queries";
import {
  CHARGE_KINDS,
  DELIVERY_METHODS,
  labelOf,
  OWNER_ONLY_HINT,
  PAYMENT_TERMS,
  unitLabel,
  VAT_TREATMENTS,
} from "../../features/rfq/labels";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { AwardDialog } from "./AwardDialog";
import { BuyerOnly, RfqStatusBadge } from "./common";

type Sort = "invitation" | "total" | "total_excluding_vat" | "estimated_days" | "valid_until";

const SORTS: { value: Sort; label: string }[] = [
  { value: "invitation", label: "ترتيب الدعوة" },
  { value: "total", label: "الإجمالي شامل الضريبة" },
  { value: "total_excluding_vat", label: "الإجمالي قبل الضريبة" },
  { value: "estimated_days", label: "المدة التقديرية" },
  { value: "valid_until", label: "تاريخ انتهاء الصلاحية" },
];

const NOT_AWARDABLE: Record<string, string> = {
  rfq_not_closed: "الترسية بعد إغلاق الطلب",
  quotation_expired: "انتهت صلاحية العرض",
  invitation_not_accepted: "الدعوة لم تعد نشطة",
  factory_not_verified: "المصنع لم يعد موثقاً",
  factory_suspended: "حساب المصنع موقوف",
  conflict_of_interest: "يشترك المصنع مع منشأتك في عضو",
  award_exists: "تمت ترسية الطلب",
  rfq_not_awardable: "الطلب ملغى",
  quotation_already_awarded: "سبقت ترسية هذا العرض",
};

/**
 * `/o/:orgId/rfqs/:rfqId/compare`: the current revision of every submitted
 * quotation side by side (FR-AWD-02–05). Available while published; no
 * score, rank or recommendation. A table with a sticky item column on wide
 * screens, one card per factory on narrow ones.
 */
export function ComparisonPage() {
  return (
    <BuyerOnly>
      <Page />
    </BuyerOnly>
  );
}

function Page() {
  const { rfqId = "" } = useParams();
  const { organization } = useOrgDetail();
  const comparison = useComparison(organization.id, rfqId);
  if (comparison.isPending) return <LoadingCard label="جارٍ تحميل المقارنة" />;
  if (comparison.isError)
    return <LoadError error={comparison.error} onRetry={() => void comparison.refetch()} />;
  return <View orgId={organization.id} data={comparison.data} />;
}

function sortKey(column: ComparisonColumn, sort: Sort): number | string {
  const r = column.revision;
  if (sort === "total") return Number(r.total);
  if (sort === "total_excluding_vat") return Number(r.total_excluding_vat);
  if (sort === "estimated_days") return r.estimated_days;
  return r.valid_until;
}

function View({ orgId, data }: { orgId: string; data: Comparison }) {
  const { role } = useOrgDetail();
  const [sort, setSort] = useState<Sort>("invitation");
  const [awarding, setAwarding] = useState<ComparisonColumn | null>(null);
  const rfq = data.rfq;
  const status = rfq.effective_status;
  const columns = useMemo(() => {
    if (sort === "invitation") return data.columns;
    // A stable sort: equal values keep the invitation order. Flags travel
    // with their column (FR-AWD-05).
    return [...data.columns].sort((a, b) => {
      const x = sortKey(a, sort);
      const y = sortKey(b, sort);
      return x < y ? -1 : x > y ? 1 : 0;
    });
  }, [data.columns, sort]);

  const awardAction = (column: ComparisonColumn) => {
    if (status !== "closed" || role === "viewer") return null;
    if (role !== "owner")
      return (
        <Button variant="primary" disabled aria-describedby="award-owner-hint">
          ترسية
        </Button>
      );
    return (
      <Button
        variant="primary"
        disabled={!column.awardable}
        onClick={() => {
          setAwarding(column);
        }}
      >
        ترسية على هذا العرض
      </Button>
    );
  };

  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title={`مقارنة العروض — ${rfq.title}`}
        description={`طلب تسعير رقم ${String(rfq.number)}. الأسعار كما قدّمها كل مصنع، دون ترتيب أو توصية.`}
        action={<RfqStatusBadge status={status} />}
      />
      <Link to={`/o/${orgId}/rfqs/${rfq.id}`} className={buttonClass("secondary")}>
        العودة إلى الطلب
      </Link>
      {status === "published" && (
        <Notice tone="info">
          يمكنك متابعة العروض أثناء استقبالها. تتم الترسية بعد إغلاق الطلب فقط (عند آخر موعد أو بإغلاقه مبكراً).
        </Notice>
      )}
      {status === "awarded" && <Notice tone="success">تمت ترسية هذا الطلب.</Notice>}
      {role === "member" && status === "closed" && (
        <p id="award-owner-hint" className="text-body-sm text-on-surface-variant">
          الترسية: {OWNER_ONLY_HINT}
        </p>
      )}

      {data.columns.length === 0 ? (
        <Card className="p-5">
          <p className="text-body text-on-surface-variant">لا توجد عروض مُرسلة للمقارنة بعد.</p>
        </Card>
      ) : (
        <>
          <div className="max-w-xs">
            <SelectField
              label="ترتيب العروض"
              value={sort}
              onChange={(e) => {
                setSort(e.target.value as Sort);
              }}
            >
              {SORTS.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </SelectField>
          </div>
          <WideTable data={data} columns={columns} awardAction={awardAction} />
          <ul aria-label="العروض" className="flex flex-col gap-4 md:hidden">
            {columns.map((column) => (
              <li key={column.quotation_id}>
                <ColumnCard data={data} column={column} action={awardAction(column)} />
              </li>
            ))}
          </ul>
        </>
      )}
      <AwardDialog
        orgId={orgId}
        comparison={data}
        column={awarding}
        onClose={() => {
          setAwarding(null);
        }}
      />
    </div>
  );
}

function FactoryLogo({ factory }: { factory: ComparisonColumn["factory"] }) {
  const { orgId } = useParams();
  return (
    <OrgLogo
      orgId={factory.organization_id}
      fileId={factory.logo_file_id}
      type="factory"
      viewerOrgId={orgId}
      className="size-9 rounded-control"
    />
  );
}

function Flags({ column }: { column: ComparisonColumn }) {
  const r = column.revision;
  return (
    <div className="flex flex-wrap gap-1">
      {column.factory.verified && <Badge tone="success">موثّق</Badge>}
      {!r.like_for_like && <Badge tone="warning">غير مطابق للطلب</Badge>}
      {r.zero_price && <Badge tone="warning">سعر صفري</Badge>}
      {r.expired && <Badge tone="error">انتهت صلاحيته</Badge>}
      {!r.expired && r.expiring_soon && <Badge tone="warning">تنتهي صلاحيته قريباً</Badge>}
      {!column.awardable && column.not_awardable_reason && column.not_awardable_reason !== "rfq_not_closed" && (
        <Badge tone="neutral">
          {NOT_AWARDABLE[column.not_awardable_reason] ?? "لا تمكن الترسية"}
        </Badge>
      )}
    </div>
  );
}

function coverageText(column: ComparisonColumn): string {
  return `يسعّر ${String(column.coverage.quoted_items)} من ${String(column.coverage.rfq_items)} بنود`;
}

function vatLine(column: ComparisonColumn): string {
  const r = column.revision;
  return `${labelOf(VAT_TREATMENTS, r.vat_treatment)} ${r.tax_rate_percent}٪ (كما ذكرها المصنع)`;
}

function payment(column: ComparisonColumn): string {
  const r = column.revision;
  return [
    labelOf(PAYMENT_TERMS, r.payment_terms),
    r.deposit_percent ? `مقدم ${r.deposit_percent}٪` : null,
    r.net_days ? `${String(r.net_days)} يوماً` : null,
    r.payment_note,
  ]
    .filter(Boolean)
    .join(" — ");
}

/** One cell: the offered line, or "not quoted" (never a price of 0). */
function Cell({ column, itemId }: { column: ComparisonColumn; itemId: string }) {
  const cell = column.cells.find((c) => c.rfq_item_id === itemId);
  if (!cell?.line) return <span className="text-on-surface-variant">غير مُسعَّر</span>;
  const line = cell.line;
  return (
    <div className="flex flex-col gap-0.5">
      <span>
        {line.offered_quantity} {unitLabel(line.unit)}
        {(line.quantity_differs || line.unit_differs) && (
          <Badge tone="warning">{line.unit_differs ? "وحدة مختلفة" : "كمية مختلفة"}</Badge>
        )}
      </span>
      <span>
        {formatUnitPrice(line.unit_price)} للوحدة — {formatMoney(line.line_total)} قبل الضريبة
      </span>
      <span className="text-body-sm text-on-surface-variant">
        مدة التنفيذ {line.lead_days} يوماً{line.moq ? ` · الحد الأدنى ${line.moq}` : ""}
      </span>
      {line.deviation_note && (
        <span className="whitespace-pre-line text-body-sm text-on-surface-variant">{line.deviation_note}</span>
      )}
    </div>
  );
}

function WideTable({
  data,
  columns,
  awardAction,
}: {
  data: Comparison;
  columns: ComparisonColumn[];
  awardAction: (c: ComparisonColumn) => ReactNode;
}) {
  const head = "sticky start-0 z-10 bg-surface-lowest p-2 text-start align-top";
  return (
    <div className="hidden overflow-x-auto md:block">
      <table className="w-full min-w-[40rem] border-collapse text-body">
        <caption className="sr-only">مقارنة العروض بنداً بنداً</caption>
        <thead>
          <tr>
            <th scope="col" className={head}>
              البند المطلوب
            </th>
            {columns.map((c) => (
              <th key={c.quotation_id} scope="col" className="p-2 text-start align-top">
                <div className="flex flex-col gap-1">
                  <span className="flex items-center gap-2 font-semibold">
                    <FactoryLogo factory={c.factory} />
                    {c.factory.name}
                  </span>
                  <span className="text-body-sm font-normal text-on-surface-variant">
                    المراجعة {c.revision.revision_no}
                    {c.revision.submitted_at ? ` · ${formatCairo(c.revision.submitted_at)}` : ""}
                  </span>
                  <span className="text-body-sm font-normal">{coverageText(c)}</span>
                  <Flags column={c} />
                </div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {data.rfq.items.map((item) => (
            <tr key={item.id} className="border-t border-outline-variant">
              <th scope="row" className={head}>
                {item.position}. {item.name}
                <span className="block text-body-sm font-normal text-on-surface-variant">
                  {item.quantity} {unitLabel(item.unit)}
                </span>
              </th>
              {columns.map((c) => (
                <td key={c.quotation_id} className="p-2 align-top">
                  <Cell column={c} itemId={item.id} />
                </td>
              ))}
            </tr>
          ))}
          <SummaryRow label="الرسوم الإضافية (قبل الضريبة)" columns={columns} render={(c) => <Charges column={c} />} />
          <SummaryRow
            label="إجمالي البنود المسعّرة"
            columns={columns}
            render={(c) => formatMoney(c.revision.items_subtotal)}
          />
          <SummaryRow
            label="الإجمالي قبل الضريبة"
            columns={columns}
            render={(c) => formatMoney(c.revision.total_excluding_vat)}
          />
          <SummaryRow label="الضريبة" columns={columns} render={(c) => `${vatLine(c)}: ${formatMoney(c.revision.tax_amount)}`} />
          <SummaryRow
            label="الإجمالي شامل الضريبة"
            columns={columns}
            render={(c) => (
              <span className="font-bold">
                {formatMoney(c.revision.total)}
                {!c.revision.like_for_like && (
                  <span className="block text-body-sm font-normal text-on-surface-variant">
                    لا يُقارن مباشرةً بعرض كامل
                  </span>
                )}
              </span>
            )}
          />
          <SummaryRow label="شروط الدفع" columns={columns} render={payment} />
          <SummaryRow
            label="التسليم"
            columns={columns}
            render={(c) =>
              `${labelOf(DELIVERY_METHODS, c.revision.delivery_method)} خلال ${String(c.revision.delivery_days)} يوماً`
            }
          />
          <SummaryRow
            label="المدة التقديرية بعد التأكيد"
            columns={columns}
            render={(c) => `${String(c.revision.estimated_days)} يوماً (تقديرية)`}
          />
          <SummaryRow label="صالح حتى" columns={columns} render={(c) => c.revision.valid_until} />
          <SummaryRow label="" columns={columns} render={awardAction} />
        </tbody>
      </table>
    </div>
  );
}

function SummaryRow({
  label,
  columns,
  render,
}: {
  label: string;
  columns: ComparisonColumn[];
  render: (c: ComparisonColumn) => ReactNode;
}) {
  return (
    <tr className="border-t border-outline-variant">
      <th scope="row" className="sticky start-0 z-10 bg-surface-lowest p-2 text-start align-top font-normal text-on-surface-variant">
        {label}
      </th>
      {columns.map((c) => (
        <td key={c.quotation_id} className="p-2 align-top">
          {render(c)}
        </td>
      ))}
    </tr>
  );
}

function Charges({ column }: { column: ComparisonColumn }) {
  const charges = column.revision.charges;
  if (charges.length === 0) return <span className="text-on-surface-variant">لا توجد</span>;
  return (
    <ul>
      {charges.map((ch) => (
        <li key={ch.position}>
          {labelOf(CHARGE_KINDS, ch.kind)}
          {ch.description ? ` (${ch.description})` : ""}: {formatMoney(ch.amount)}
        </li>
      ))}
    </ul>
  );
}

function ColumnCard({
  data,
  column,
  action,
}: {
  data: Comparison;
  column: ComparisonColumn;
  action: ReactNode;
}) {
  const r = column.revision;
  return (
    <Card className="flex flex-col gap-3 p-5">
      <div className="flex flex-col gap-1">
        <div className="flex items-center gap-2">
          <FactoryLogo factory={column.factory} />
          <h2 className="text-title font-semibold">{column.factory.name}</h2>
        </div>
        <span className="text-body-sm text-on-surface-variant">
          المراجعة {r.revision_no}
          {r.submitted_at ? ` · ${formatCairo(r.submitted_at)}` : ""} · {coverageText(column)}
        </span>
        <Flags column={column} />
      </div>
      <ul aria-label={`بنود عرض ${column.factory.name}`} className="flex flex-col gap-2">
        {data.rfq.items.map((item) => (
          <li key={item.id} className="border-t border-outline-variant pt-2">
            <p className="font-semibold">
              {item.position}. {item.name} ({item.quantity} {unitLabel(item.unit)})
            </p>
            <Cell column={column} itemId={item.id} />
          </li>
        ))}
      </ul>
      <Charges column={column} />
      <dl className="flex flex-col gap-1 text-body">
        <div className="flex justify-between gap-2">
          <dt>الإجمالي قبل الضريبة</dt>
          <dd>{formatMoney(r.total_excluding_vat)}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt>{vatLine(column)}</dt>
          <dd>{formatMoney(r.tax_amount)}</dd>
        </div>
        <div className="flex justify-between gap-2 font-bold">
          <dt>الإجمالي شامل الضريبة</dt>
          <dd>{formatMoney(r.total)}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt>شروط الدفع</dt>
          <dd>{payment(column)}</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt>المدة التقديرية بعد التأكيد</dt>
          <dd>{r.estimated_days} يوماً (تقديرية)</dd>
        </div>
        <div className="flex justify-between gap-2">
          <dt>صالح حتى</dt>
          <dd>{r.valid_until}</dd>
        </div>
      </dl>
      {!r.like_for_like && (
        <p className="text-body-sm text-on-surface-variant">لا يُقارن مباشرةً بعرض كامل</p>
      )}
      {action}
    </Card>
  );
}

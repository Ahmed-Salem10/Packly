import { useState } from "react";
import { Link } from "react-router";
import type { OrderStatus, OwnerOverview, OwnerPeriod } from "../../../api/http";
import { BoxIcon } from "../../../components/icons";
import { SelectField } from "../../../components/forms";
import { Button, buttonClass, Card, cx, EmptyState } from "../../../components/ui";
import { daysSince, PERIODS, useAllOrders, useOrderPath, useOverview } from "../../../features/admin/activity";
import { ORDER_FILTERS } from "../../../features/orders/labels";
import { formatMoney } from "../../../features/quotations/money";
import { LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { Line, LINK, OrderLines, OrderPath, PacklyOwnerOnly, Section } from "./parts";

/** `/admin/activity`: the Packly owner follows every request and order. */
export function AdminActivityPage() {
  return (
    <PacklyOwnerOnly>
      <Activity />
    </PacklyOwnerOnly>
  );
}

function Activity() {
  const [period, setPeriod] = useState<OwnerPeriod>("month");
  const overview = useOverview(period);
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="متابعة العمل"
        description="كل الطلبات والعروض وأوامر الشراء على Packly. كل اطلاع هنا بيتسجل."
        action={
          <div role="group" aria-label="الفترة" className="flex flex-wrap gap-2">
            {PERIODS.map((p) => (
              <button
                key={p.value}
                type="button"
                aria-pressed={p.value === period}
                onClick={() => { setPeriod(p.value); }}
                className={cx(
                  "h-10 rounded-full border px-4 text-label font-semibold transition-colors duration-[var(--duration-state)]",
                  p.value === period
                    ? "border-primary bg-primary text-on-primary"
                    : "border-outline bg-surface-lowest hover:bg-surface-low",
                )}
              >
                {p.label}
              </button>
            ))}
          </div>
        }
      />
      {overview.isPending ? (
        <LoadingCard label="جارٍ تحميل المتابعة" />
      ) : overview.isError ? (
        <LoadError error={overview.error} onRetry={() => void overview.refetch()} />
      ) : (
        <Overview data={overview.data} />
      )}
      <Orders period={period} />
    </div>
  );
}

function Overview({ data }: { data: OwnerOverview }) {
  const { funnel } = data;
  const tiles = [
    { label: "قيمة أوامر الشراء", value: formatMoney(data.order_value), note: "بين المشتري والمصنع، من غير الملغي" },
    { label: "أوامر الشراء", value: String(data.orders), note: `${String(data.orders_completed)} اكتملت، ${String(data.orders_ended)} اتلغت أو اترفضت` },
    { label: "طلبات التسعير", value: String(funnel.sent), note: `${String(funnel.quoted)} وصلها عروض` },
    { label: "منشآت جديدة", value: String(data.new_buyers + data.new_factories), note: `المشترين: ${String(data.new_buyers)}، المصانع: ${String(data.new_factories)}` },
  ];
  const steps = [
    ["طلبات اتبعتت", funnel.sent],
    ["وصلها عروض", funnel.quoted],
    ["اتحولت لأمر شراء", funnel.ordered],
    ["المصنع أكّد", funnel.confirmed],
    ["اكتملت", funnel.completed],
  ] as const;
  const waiting = data.waiting_orders.length + data.waiting_rfqs.length;
  return (
    <>
      <Card className="p-5">
        <dl className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
          {tiles.map((t) => (
            <div key={t.label} className="flex flex-col gap-0.5">
              <dt className="text-label">{t.label}</dt>
              <dd className="flex flex-col">
                <span className="text-headline font-bold">{t.value}</span>
                <span className="text-body-sm text-on-surface-variant">{t.note}</span>
              </dd>
            </div>
          ))}
        </dl>
      </Card>
      <Section title="الشغل ماشي لحد فين" note="من الطلبات اللي اتبعتت في الفترة دي">
        <ol className="grid gap-2 lg:grid-cols-5">
          {steps.map(([label, n]) => (
            <li key={label} className="relative flex items-center justify-between gap-2 overflow-hidden rounded-control bg-surface-low px-4 py-3 lg:flex-col lg:items-start">
              <span>{label}</span>
              <span className="text-title font-bold">{n}</span>
              <span aria-hidden="true" className="absolute bottom-0 start-0 h-1 bg-primary" style={{ width: `${String(funnel.sent ? (n / funnel.sent) * 100 : 0)}%` }} />
            </li>
          ))}
        </ol>
      </Section>
      <Section title="محتاج متابعة">
        {waiting === 0 ? (
          <p className="text-body text-on-surface-variant">مفيش حاجة متأخرة. اللي يستنى أكتر من يومين بيظهر هنا.</p>
        ) : (
          <ul aria-label="محتاج متابعة" className="flex flex-col divide-y divide-outline-variant">
            {data.waiting_orders.map((o) => (
              <Line
                key={o.id}
                title={
                  o.waiting_for === "confirmation"
                    ? `أمر شراء رقم ${String(o.number)} مستني تأكيد ${o.factory_name} من ${daysSince(o.since, data.server_time)}`
                    : `أمر شراء رقم ${String(o.number)} مستني ${o.buyer_name} يأكّد الاستلام من ${daysSince(o.since, data.server_time)}`
                }
                sub={o.title}
              >
                <Link to={`/admin/activity/orders/${o.id}`} className={LINK}>
                  افتحه<span className="sr-only"> (أمر شراء رقم {o.number})</span>
                </Link>
              </Line>
            ))}
            {data.waiting_rfqs.map((r) => (
              <Line
                key={r.number}
                title={`طلب رقم ${String(r.number)} بقاله ${daysSince(r.since, data.server_time)} من غير ولا عرض`}
                sub={`${r.title}، ${r.buyer_name}`}
              >
                <Link to={`/admin/organizations/${r.buyer_org_id}`} className={LINK}>
                  صفحة المشتري<span className="sr-only"> (طلب رقم {r.number})</span>
                </Link>
              </Line>
            ))}
          </ul>
        )}
      </Section>
    </>
  );
}

function Orders({ period }: { period: OwnerPeriod }) {
  const [status, setStatus] = useState<OrderStatus | "">("");
  const [chosen, setChosen] = useState("");
  const orders = useAllOrders(period, status);
  const items = orders.data?.pages.flatMap((p) => p.items) ?? [];
  const current = items.some((o) => o.id === chosen) ? chosen : "";
  const path = useOrderPath(current);
  return (
    <div className={cx("grid items-start gap-6", current && "xl:grid-cols-[minmax(0,1fr)_22rem]")}>
      <Section title="أوامر الشراء">
        <div className="max-w-xs">
          <SelectField label="الحالة" value={status} onChange={(e) => { setStatus(e.target.value as OrderStatus | ""); }}>
            {ORDER_FILTERS.map((f) => (
              <option key={f.value} value={f.value}>
                {f.label}
              </option>
            ))}
          </SelectField>
        </div>
        {orders.isPending ? (
          <LoadingCard label="جارٍ تحميل أوامر الشراء" />
        ) : orders.isError ? (
          <LoadError error={orders.error} onRetry={() => void orders.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState icon={<BoxIcon size={22} />} title="مفيش أوامر شراء هنا." text="جرّب فترة أو حالة تانية." />
        ) : (
          <OrderLines
            orders={items}
            label="كل أوامر الشراء"
            current={current}
            action={(o) => (
              <Button
                variant="secondary"
                className="h-9"
                aria-pressed={o.id === current}
                aria-label={`رحلة أمر الشراء رقم ${String(o.number)}`}
                onClick={() => { setChosen(o.id === current ? "" : o.id); }}
              >
                الرحلة
              </Button>
            )}
          />
        )}
        {orders.hasNextPage && (
          <Button variant="secondary" loading={orders.isFetchingNextPage} onClick={() => void orders.fetchNextPage()}>
            عرض المزيد
          </Button>
        )}
      </Section>
      {current && (
        <div className="xl:sticky xl:top-20">
          {path.data ? (
            <Section title={`رحلة أمر الشراء رقم ${String(path.data.order.number)}`}>
              <OrderPath data={path.data} />
              <Link to={`/admin/activity/orders/${current}`} className={buttonClass("secondary")}>
                التفاصيل والمحادثة
              </Link>
            </Section>
          ) : path.isError ? (
            <LoadError error={path.error} onRetry={() => void path.refetch()} />
          ) : (
            <LoadingCard label="جارٍ تحميل رحلة أمر الشراء" />
          )}
        </div>
      )}
    </div>
  );
}

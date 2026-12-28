import type { ReactNode } from "react";
import { Link } from "react-router";
import type { OwnerOrder, OwnerOrderRow } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { Card, cx } from "../../../components/ui";
import { formatDay } from "../../../features/admin/activity";
import { reasonLabel } from "../../../features/orders/labels";
import { formatMoney } from "../../../features/quotations/money";
import { NotFoundPage } from "../../NotFoundPage";
import { OrderStatusBadge } from "../../orders/common";

/** For the owners of the Packly team; the server answers 403 to anyone else. */
export function PacklyOwnerOnly({ children }: { children: ReactNode }) {
  const me = useCachedMe();
  if (!me) return null;
  if (me.staff?.role !== "owner") return <NotFoundPage />;
  return <>{children}</>;
}

export function Section({ title, note, children }: { title: string; note?: string | undefined; children: ReactNode }) {
  return (
    <Card className="flex flex-col gap-3 p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-title font-semibold">{title}</h2>
        {note && <span className="text-body-sm text-on-surface-variant">{note}</span>}
      </div>
      {children}
    </Card>
  );
}

/** One line of a list: what it is, who and when under it, and its state. */
export function Line({ title, sub, children, current = false }: { title: ReactNode; sub: ReactNode; children?: ReactNode; current?: boolean }) {
  return (
    <li
      className={cx(
        "flex flex-wrap items-center justify-between gap-x-4 gap-y-2 px-3 py-3",
        current && "rounded-control bg-primary-container",
      )}
    >
      <div className="flex min-w-0 flex-1 basis-56 flex-col gap-0.5">
        <span className="[overflow-wrap:anywhere]">{title}</span>
        <span className={cx("text-body-sm [overflow-wrap:anywhere]", current ? "text-on-primary-container" : "text-on-surface-variant")}>{sub}</span>
      </div>
      {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
    </li>
  );
}

export const LINK = "font-semibold text-primary underline-offset-4 hover:underline";

export function OrderLines({ orders, label, current, action }: { orders: OwnerOrderRow[]; label: string; current?: string; action?: (order: OwnerOrderRow) => ReactNode }) {
  return (
    <ul aria-label={label} className="flex flex-col divide-y divide-outline-variant">
      {orders.map((o) => (
        <Line
          key={o.id}
          current={o.id === current}
          title={
            <Link to={`/admin/activity/orders/${o.id}`} className={LINK}>
              أمر شراء رقم {o.number}: {o.title}
            </Link>
          }
          sub={
            <>
              <bdi>{o.buyer_name}</bdi> من <bdi>{o.factory_name}</bdi>، {formatDay(o.created_at)}
            </>
          }
        >
          <span className="font-semibold">{formatMoney(o.total)}</span>
          <OrderStatusBadge status={o.status} />
          {action?.(o)}
        </Line>
      ))}
    </ul>
  );
}

/** From the request to the delivery, with what is still ahead left open. */
export function OrderPath({ data }: { data: OwnerOrder }) {
  const { order, path } = data;
  const ended = order.status === "cancelled" || order.status === "declined";
  const steps: { title: string; detail: string; done: boolean }[] = [
    { title: "الطلب اتبعت", detail: `${formatDay(path.rfq_published_at)}، ${order.buyer_name}`, done: true },
    { title: `مصانع اتدعت: ${String(path.factories_invited)}`, detail: formatDay(path.invited_at), done: path.factories_invited > 0 },
    {
      title: `عروض وصلت: ${String(path.quotations)}`,
      detail:
        path.lowest_total === path.highest_total
          ? formatMoney(path.lowest_total)
          : `من ${formatMoney(path.lowest_total)} لـ ${formatMoney(path.highest_total)}`,
      done: path.quotations > 0,
    },
    { title: `المشتري اختار ${order.factory_name}`, detail: `${formatDay(path.chosen_at)}، ${formatMoney(order.total)}`, done: true },
    ...(
      [
        ["المصنع أكّد", order.confirmed_at],
        ["التنفيذ بدأ", order.started_at],
        ["الاكتمال", order.completed_at],
      ] as const
    )
      // An order that ended has no steps ahead of it.
      .filter(([, at]) => at !== null || !ended)
      .map(([title, at]) => ({ title, detail: at ? formatDay(at) : "لسه", done: at !== null })),
    ...(ended
      ? [
          {
            title: order.status === "declined" ? "المصنع اعتذر" : "أمر الشراء اتلغى",
            detail: [formatDay(order.ended_at), reasonLabel(order.end_reason), order.end_note].filter(Boolean).join("، "),
            done: true,
          },
        ]
      : []),
  ];
  return (
    <ol aria-label={`رحلة أمر الشراء رقم ${String(order.number)}`} className="flex flex-col">
      {steps.map((s, i) => (
        <li key={s.title} className="relative flex gap-3 pb-4 last:pb-0">
          {i < steps.length - 1 && <span aria-hidden="true" className="absolute start-[0.4375rem] top-4 h-full w-px bg-outline-variant" />}
          <span
            aria-hidden="true"
            className={cx("relative mt-1.5 size-3.5 shrink-0 rounded-full border-2", s.done ? "border-primary bg-primary" : "border-outline bg-surface-lowest")}
          />
          <div className="flex min-w-0 flex-col">
            <span className="text-label font-semibold">{s.title}</span>
            <span className="text-body-sm text-on-surface-variant [overflow-wrap:anywhere]">{s.detail}</span>
          </div>
        </li>
      ))}
    </ol>
  );
}

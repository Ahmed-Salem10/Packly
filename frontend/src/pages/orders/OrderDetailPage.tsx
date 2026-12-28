import type { ReactNode } from "react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { Order } from "../../api/http";
import { api } from "../../api/http";
import { FileDownload } from "../../components/FileCard";
import { StatusTimeline } from "../../components/StatusTimeline";
import { OrgLogo } from "../../components/OrgLogo";
import { buttonClass, Card, Notice, cx } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { OrderChatButton, OrderChatPanel, useWide } from "../../features/chat/OrderChat";
import { saveBlob } from "../../features/files/ProtectedImage";
import { ORDER_STATUS, reasonLabel } from "../../features/orders/labels";
import { useOrder } from "../../features/orders/queries";
import { formatMoney, formatUnitPrice } from "../../features/quotations/money";
import {
  CHARGE_KINDS,
  DELIVERY_METHODS,
  labelOf,
  PAYMENT_TERMS,
  unitLabel,
  VAT_TREATMENTS,
} from "../../features/rfq/labels";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { OrderStatusBadge, PartyOnly } from "./common";
import { OrderActions } from "./OrderActions";

/**
 * `/o/:orgId/orders/:orderId` (E35, E41): the agreed terms exactly as
 * recorded at the award, the items the order does not cover, the documents
 * and the history. Both parties read the same order; the values never
 * change (FR-ORD-07). Step 5.4: the lifecycle actions by side and role
 * (`OrderActions`), the completion request and how an order ended.
 */
export function OrderDetailPage() {
  return (
    <PartyOnly>
      <Page />
    </PartyOnly>
  );
}

function Page() {
  const { orderId = "" } = useParams();
  const { organization } = useOrgDetail();
  const order = useOrder(organization.id, orderId);
  if (order.isPending) return <LoadingCard label="جارٍ تحميل أمر الشراء" />;
  if (order.isError) return <LoadError error={order.error} onRetry={() => void order.refetch()} />;
  return <View orgId={organization.id} order={order.data} />;
}

function Row({ label, value, strong = false }: { label: string; value: ReactNode; strong?: boolean }) {
  return (
    <div className="flex justify-between gap-3 border-b border-outline-variant py-1">
      <dt className="text-on-surface-variant">{label}</dt>
      <dd className={strong ? "font-bold" : undefined}>{value}</dd>
    </div>
  );
}

function View({ orgId, order }: { orgId: string; order: Order }) {
  const [error, setError] = useState<string | null>(null);
  const buyer = order.role === "buyer";
  // The two sides talk from the factory's confirmation on.
  const chat = order.confirmed_at !== null;
  const wide = useWide();
  const payment = [
    labelOf(PAYMENT_TERMS, order.payment_terms),
    order.deposit_percent ? `مقدم ${order.deposit_percent}٪` : null,
    order.net_days ? `${String(order.net_days)} يوماً` : null,
    order.payment_note,
  ]
    .filter(Boolean)
    .join(" — ");
  const download = (fileId: string, filename: string) => {
    setError(null);
    void api.orders
      .document(orgId, order.id, fileId)
      .then((blob) => {
        saveBlob(blob, filename);
      })
      .catch((e: unknown) => {
        setError(messageFor(e));
      });
  };
  const details = (
    <div className="flex min-w-0 flex-col gap-6">
      <PageTitle
        icon={
          order.factory_org_id && (
            <OrgLogo
              orgId={order.factory_org_id}
              fileId={order.factory_logo_file_id}
              type="factory"
              viewerOrgId={orgId}
              className="size-12 rounded-control"
            />
          )
        }
        title={`أمر شراء رقم ${String(order.number)}`}
        description={`${order.rfq_title} — طلب تسعير رقم ${String(order.rfq_number)}`}
        action={<OrderStatusBadge status={order.status} />}
      />
      <div className="flex flex-wrap gap-3">
        <Link to={`/o/${orgId}/orders`} className={buttonClass("secondary")}>
          كل أوامر الشراء
        </Link>
        {buyer && order.rfq_id && (
          <Link to={`/o/${orgId}/rfqs/${order.rfq_id}`} className={buttonClass("secondary")}>
            طلب التسعير
          </Link>
        )}
        {chat && !wide && <OrderChatButton orgId={orgId} order={order} />}
      </div>
      {order.status === "pending_confirmation" && (
        <Notice tone="info">
          {buyer
            ? "صدر أمر الشراء بالقيم المعروضة وينتظر تأكيد المصنع. بعد التأكيد تقدر تكلّم المصنع من هنا."
            : "اختار المشتري عرضك، وصدر أمر الشراء بالقيم المعروضة كما هي. بعد ما تأكّده تقدر تكلّم المشتري من هنا."}
        </Notice>
      )}
      {order.completion_requested_at && (order.status === "confirmed" || order.status === "in_progress") && (
        <Notice tone="info">
          {buyer
            ? `طلب المصنع تأكيد اكتمال الأمر في ${formatCairo(order.completion_requested_at)}. راجع الاستلام ثم أكّد الاكتمال.`
            : `طلبت منشأتك من المشتري تأكيد الاكتمال في ${formatCairo(order.completion_requested_at)}.`}
        </Notice>
      )}
      {(order.status === "cancelled" || order.status === "declined") && (
        <Notice tone="warning">
          {order.status === "declined" ? "اعتذر المصنع عن هذا الأمر" : "أُلغي هذا الأمر"}
          {order.end_reason ? `: ${reasonLabel(order.end_reason) ?? ""}` : ""}
          {order.end_note ? ` — ${order.end_note}` : ""}
          {buyer
            ? ". عاد طلب التسعير مغلقاً؛ يمكنك الترسية على عرض مصنع آخر ما زال صالحاً، أو إلغاء الطلب."
            : "."}
        </Notice>
      )}
      <OrderActions orgId={orgId} order={order} />
      {error && <Notice tone="error">{error}</Notice>}

      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-title font-semibold">الطرفان</h2>
        <dl className="grid gap-2 text-body md:grid-cols-2">
          <Row label="المشتري" value={order.buyer_name} />
          <Row label="المصنع" value={order.factory_name} />
          <Row label="تاريخ الإصدار" value={formatCairo(order.created_at)} />
          {order.buyer_contact?.name && <Row label="مسؤول المشتري" value={order.buyer_contact.name} />}
          {order.buyer_contact?.phone && (
            <Row label="موبايل المسؤول" value={<a href={`tel:${order.buyer_contact.phone}`} dir="ltr" className="font-semibold text-primary hover:underline">{order.buyer_contact.phone}</a>} />
          )}
        </dl>
        {order.buyer_contact && (
          <p className="text-body-sm text-on-surface-variant">
            {!buyer
              ? "كلّم المسؤول في اللي يخص أمر الشراء ده بس."
              : order.status === "pending_confirmation"
                ? "بيانات المسؤول بتظهر للمصنع بعد ما يأكّد الأمر."
                : order.status === "declined" || order.status === "cancelled"
                  ? "بيانات المسؤول مش ظاهرة للمصنع."
                  : "بيانات المسؤول ظاهرة للمصنع."}
          </p>
        )}
      </Card>

      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-title font-semibold">البنود المتفق عليها</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-body">
            <caption className="sr-only">بنود أمر الشراء</caption>
            <thead>
              <tr className="text-label">
                <th scope="col" className="p-2 text-start">البند</th>
                <th scope="col" className="p-2 text-start">الكمية</th>
                <th scope="col" className="p-2 text-start">سعر الوحدة</th>
                <th scope="col" className="p-2 text-start">الإجمالي قبل الضريبة</th>
                <th scope="col" className="p-2 text-start">مدة التنفيذ</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((item) => (
                <tr key={item.rfq_item_id} className="border-t border-outline-variant align-top">
                  <td className="p-2">
                    {item.position}. {item.name}
                    <span className="block text-body-sm text-on-surface-variant">
                      {[
                        item.packaging_type_label,
                        item.product_type_label,
                        item.material_label,
                        item.printing_method_label,
                        ...item.finish_labels,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                    {item.deviates && item.deviation_note && (
                      <span className="block whitespace-pre-line text-body-sm text-on-surface-variant">
                        اختلاف عن المطلوب ({item.requested_quantity} {unitLabel(item.requested_unit)}):{" "}
                        {item.deviation_note}
                      </span>
                    )}
                    {item.line_notes && (
                      <span className="block whitespace-pre-line text-body-sm text-on-surface-variant">
                        {item.line_notes}
                      </span>
                    )}
                  </td>
                  <td className="p-2">
                    {item.offered_quantity} {unitLabel(item.offered_unit)}
                  </td>
                  <td className="p-2">{formatUnitPrice(item.unit_price)}</td>
                  <td className="p-2">{formatMoney(item.line_total)}</td>
                  <td className="p-2">{item.lead_days} يوماً</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {order.excluded_items.length > 0 && (
          <div className="flex flex-col gap-1">
            <h3 className="font-semibold">
              بنود من الطلب غير مشمولة في أمر الشراء ({order.excluded_items.length} من {order.rfq_item_count})
            </h3>
            <ul aria-label="بنود غير مشمولة" className="list-inside list-disc text-body">
              {order.excluded_items.map((e) => (
                <li key={e.rfq_item_id}>
                  {e.position}. {e.name} — {e.quantity} {unitLabel(e.unit)}
                </li>
              ))}
            </ul>
          </div>
        )}
        {order.charges.length > 0 && (
          <ul aria-label="رسوم إضافية" className="flex flex-col gap-1 text-body">
            {order.charges.map((c) => (
              <li key={c.position}>
                {labelOf(CHARGE_KINDS, c.kind)}
                {c.description ? ` (${c.description})` : ""}: {formatMoney(c.amount)} قبل الضريبة
              </li>
            ))}
          </ul>
        )}
        <dl className="grid gap-2 text-body md:grid-cols-2">
          <Row label="إجمالي البنود" value={formatMoney(order.items_subtotal)} />
          <Row label="الرسوم الإضافية" value={formatMoney(order.charges_total)} />
          <Row label="الإجمالي قبل الضريبة" value={formatMoney(order.total_excluding_vat)} />
          <Row
            label={`الضريبة كما ذكرها المصنع (${labelOf(VAT_TREATMENTS, order.vat_treatment)}، ${order.tax_rate_percent}٪)`}
            value={formatMoney(order.tax_amount)}
          />
          <Row label="الإجمالي شامل الضريبة" value={formatMoney(order.total)} strong />
          <Row label="شروط الدفع" value={payment} />
          <Row
            label="التسليم"
            value={`${labelOf(DELIVERY_METHODS, order.delivery_method)} خلال ${String(order.delivery_days)} يوماً`}
          />
          <Row
            label="مكان التسليم"
            value={[order.delivery_governorate_label, order.delivery_address].filter(Boolean).join(" — ")}
          />
          <Row label="تاريخ التسليم المطلوب" value={order.target_delivery_date} />
          <Row label="صلاحية العرض المُرسى" value={order.valid_until} />
        </dl>
        {order.commercial_notes && <p className="whitespace-pre-line text-body">{order.commercial_notes}</p>}
      </Card>

      {order.documents.length > 0 && (
        <Card className="flex flex-col gap-2 p-5">
          <h2 className="text-title font-semibold">المستندات</h2>
          <ul className="grid gap-2 md:grid-cols-2">
            {order.documents.map((d) => (
              <li key={d.file_id}>
                <FileDownload
                  filename={d.filename}
                  size={d.size_bytes}
                  note={d.source === "rfq" ? "من طلب التسعير" : "من عرض المصنع"}
                  onDownload={() => {
                    download(d.file_id, d.filename);
                  }}
                />
              </li>
            ))}
          </ul>
        </Card>
      )}

      <Card className="flex flex-col gap-3 p-5">
        <h2 className="text-title font-semibold">سجل الطلب</h2>
        <StatusTimeline
          label="سجل الطلب"
          events={[...order.events].reverse().map((e) => ({
            key: String(e.seq),
            title:
              e.kind === "completion_requested"
                ? "طلب المصنع تأكيد الإتمام"
                : e.from_status === null
                  ? "صدر أمر الشراء"
                  : `${e.actor_side === "buyer" ? "المشتري" : "المصنع"}: ${ORDER_STATUS[e.to_status].label}`,
            status: { text: ORDER_STATUS[e.to_status].label, tone: ORDER_STATUS[e.to_status].tone },
            at: e.at,
            ...(e.reason || e.note
              ? { details: [reasonLabel(e.reason), e.note].filter(Boolean).join(" — ") }
              : {}),
          }))}
        />
      </Card>
    </div>
  );
  const beside = chat && wide;
  return (
    // One tree for both: "تم: …" stays when the conversation appears.
    <div className={cx("grid gap-6", beside ? "grid-cols-[minmax(0,1fr)_24rem]" : "grid-cols-[minmax(0,1fr)]")}>
      {details}
      {beside && (
        <div>
          <OrderChatPanel orgId={orgId} order={order} />
        </div>
      )}
    </div>
  );
}

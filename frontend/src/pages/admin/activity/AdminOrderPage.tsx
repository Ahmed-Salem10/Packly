import { useState } from "react";
import { Link, useParams } from "react-router";
import type { OwnerOrder } from "../../../api/http";
import { api, ApiError } from "../../../api/http";
import { BackIcon, ChatIcon } from "../../../components/icons";
import { Button } from "../../../components/ui";
import { useOrderPath } from "../../../features/admin/activity";
import { MessageList } from "../../../features/chat/MessageList";
import { useReviewedMessages } from "../../../features/chat/messages";
import { formatMoney, formatUnitPrice } from "../../../features/quotations/money";
import { DELIVERY_METHODS, labelOf, PAYMENT_TERMS, unitLabel } from "../../../features/rfq/labels";
import { LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { NotFoundPage } from "../../NotFoundPage";
import { OrderStatusBadge } from "../../orders/common";
import { Line, LINK, OrderPath, PacklyOwnerOnly, Section } from "./parts";

/** `/admin/activity/orders/:orderId`: one order, its path and conversation. */
export function AdminOrderPage() {
  const { orderId = "" } = useParams();
  return (
    <PacklyOwnerOnly>
      <Loaded key={orderId} id={orderId} />
    </PacklyOwnerOnly>
  );
}

function Loaded({ id }: { id: string }) {
  const order = useOrderPath(id);
  if (order.isPending) return <LoadingCard label="جارٍ تحميل أمر الشراء" />;
  if (order.isError) {
    if (order.error instanceof ApiError && [404, 422].includes(order.error.status)) return <NotFoundPage />;
    return <LoadError error={order.error} onRetry={() => void order.refetch()} />;
  }
  return <View data={order.data} />;
}

function View({ data }: { data: OwnerOrder }) {
  const { order } = data;
  return (
    <div className="flex flex-col gap-6">
      <Link to="/admin/activity" className="flex w-fit items-center gap-1 text-label text-primary hover:underline">
        <BackIcon size={16} />
        متابعة العمل
      </Link>
      <PageTitle
        title={`أمر شراء رقم ${String(order.number)}`}
        description={`${order.rfq_title}، طلب تسعير رقم ${String(order.rfq_number)}`}
        action={<OrderStatusBadge status={order.status} />}
      />
      <div className="grid items-start gap-6 xl:grid-cols-[minmax(0,1fr)_22rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <Section title="التفاصيل">
            <dl className="grid gap-4 sm:grid-cols-2">
              <Field label="المشتري">
                <Link to={`/admin/organizations/${data.buyer_org_id}`} className={LINK}>{order.buyer_name}</Link>
              </Field>
              <Field label="المصنع">
                <Link to={`/admin/organizations/${data.factory_org_id}`} className={LINK}>{order.factory_name}</Link>
              </Field>
              <Field label="الإجمالي شامل الضريبة">{formatMoney(order.total)}</Field>
              <Field label="الدفع">{labelOf(PAYMENT_TERMS, order.payment_terms)}</Field>
              <Field label="التسليم">
                {labelOf(DELIVERY_METHODS, order.delivery_method)} خلال {order.delivery_days} يوم
              </Field>
              <Field label="المكان">{[order.delivery_governorate_label, order.delivery_address].filter(Boolean).join("، ")}</Field>
            </dl>
            <ul aria-label="البنود" className="flex flex-col divide-y divide-outline-variant border-t border-outline-variant">
              {order.items.map((i) => (
                <Line
                  key={i.rfq_item_id}
                  title={i.name}
                  sub={`${i.offered_quantity} ${unitLabel(i.offered_unit)}، سعر الوحدة ${formatUnitPrice(i.unit_price)}`}
                >
                  <span className="font-semibold">{formatMoney(i.line_total)}</span>
                </Line>
              ))}
            </ul>
          </Section>
          <Conversation data={data} />
        </div>
        <Section title="رحلة أمر الشراء">
          <OrderPath data={data} />
        </Section>
      </div>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-body-sm text-on-surface-variant">{label}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}

/** Opened on purpose, never with the page: each opening is recorded. */
function Conversation({ data }: { data: OwnerOrder }) {
  const [open, setOpen] = useState(false);
  const n = data.path.messages;
  return (
    <Section title="المحادثة" note={`عدد الرسائل: ${String(n)}`}>
      {n === 0 ? (
        <p className="text-body text-on-surface-variant">المشتري والمصنع لسه ما كتبوش حاجة على أمر الشراء ده.</p>
      ) : open ? (
        <Messages data={data} />
      ) : (
        <>
          <p className="text-body text-on-surface-variant">
            افتحها لو فيه مشكلة أو شكوى. للقراءة بس، وكل مرة بتتسجل باسمك.
          </p>
          <Button variant="secondary" className="w-fit" onClick={() => { setOpen(true); }}>
            <ChatIcon size={20} />
            افتح المحادثة
          </Button>
        </>
      )}
    </Section>
  );
}

function Messages({ data }: { data: OwnerOrder }) {
  const { order } = data;
  const messages = useReviewedMessages(order.id);
  if (messages.isPending) return <LoadingCard label="جارٍ تحميل المحادثة" />;
  if (messages.isError) return <LoadError error={messages.error} onRetry={() => void messages.refetch()} />;
  return (
    <div className="flex flex-col gap-3 rounded-control bg-surface p-4">
      {messages.hasNextPage && (
        <Button variant="ghost" className="self-center" loading={messages.isFetchingNextPage} onClick={() => void messages.fetchNextPage()}>
          الرسائل الأقدم
        </Button>
      )}
      <MessageList
        items={[...messages.data.pages].reverse().flatMap((p) => p.items)}
        mine={null}
        names={{ buyer: order.buyer_name, factory: order.factory_name }}
        load={(fileId) => api.activity.messageFile(order.id, fileId)}
      />
    </div>
  );
}

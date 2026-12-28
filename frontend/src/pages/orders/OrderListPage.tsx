import { useState } from "react";
import { Link } from "react-router";
import type { OrderStatus } from "../../api/http";
import { SelectField } from "../../components/forms";
import { BoxIcon } from "../../components/icons";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, buttonClass, Card, EmptyState } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { useUnreadMessages } from "../../features/chat/messages";
import { ORDER_FILTERS } from "../../features/orders/labels";
import { useOrders } from "../../features/orders/queries";
import { formatMoney } from "../../features/quotations/money";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { OrderStatusBadge, PartyOnly } from "./common";

/** `/o/:orgId/orders`: the organization's orders, newest first (E34). */
export function OrderListPage() {
  return (
    <PartyOnly>
      <List />
    </PartyOnly>
  );
}

function List() {
  const { organization } = useOrgDetail();
  const [status, setStatus] = useState<OrderStatus | "">("");
  const orders = useOrders(organization.id, status);
  const buyer = organization.type === "buyer";
  const unread = new Map(useUnreadMessages(organization.id).data?.orders.map((o) => [o.order_id, o.count]));
  const items = orders.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="أوامر الشراء"
        description={
          buyer
            ? "العروض اللي اخترتها واتفقت عليها مع المصانع."
            : "أوامر الشراء التي صدرت لمصنعك بعد اختيار عروضه."
        }
      />
      <div className="max-w-xs">
        <SelectField
          label="الحالة"
          value={status}
          onChange={(e) => {
            setStatus(e.target.value as OrderStatus | "");
          }}
        >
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
        <Card>
          {status ? (
            <EmptyState icon={<BoxIcon size={22} />} title="لا توجد نتائج" text="اختر حالة أخرى." />
          ) : (
            <EmptyState
              icon={<BoxIcon size={22} />}
              title="لا توجد أوامر شراء بعد."
              text={
                buyer
                  ? "لما تختار عرض مصنع على طلب تسعير، أمر الشراء بيظهر هنا. طلباتك اللي لسه بتستقبل عروض والمسودات في «طلبات التسعير»."
                  : "عندما يختار مشترٍ عرضك، يصدر أمر الشراء ويظهر هنا."
              }
              action={buyer && <Link to={`/o/${organization.id}/rfqs`} className={buttonClass()}>افتح طلبات التسعير</Link>}
            />
          )}
        </Card>
      ) : (
        <>
          <ul aria-label="أوامر الشراء" className="flex flex-col gap-3">
            {items.map((o) => (
              <li key={o.id}>
                <Card className="flex flex-wrap items-center justify-between gap-3 p-5">
                  <div className="flex min-w-0 items-center gap-3">
                    {o.factory_org_id && (
                      <OrgLogo
                        orgId={o.factory_org_id}
                        fileId={o.factory_logo_file_id}
                        type="factory"
                        viewerOrgId={organization.id}
                        className="size-10 rounded-control"
                      />
                    )}
                    <div className="flex min-w-0 flex-col gap-1">
                      <Link
                        to={`/o/${organization.id}/orders/${o.id}`}
                        className="font-semibold text-primary underline-offset-4 hover:underline"
                      >
                        أمر شراء رقم {o.number} — {o.rfq_title}
                      </Link>
                      <span className="text-body-sm text-on-surface-variant">
                        {buyer ? "المصنع" : "المشتري"}: {o.counterparty_name} · {o.item_count} بنود
                        {o.excluded_count > 0 ? ` · ${String(o.excluded_count)} بنود غير مشمولة` : ""} ·{" "}
                        {formatCairo(o.created_at)}
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {unread.has(o.id) && <Badge tone="primary">رسائل جديدة: {unread.get(o.id)}</Badge>}
                    <span className="font-semibold">{formatMoney(o.total)}</span>
                    <OrderStatusBadge status={o.status} />
                  </div>
                </Card>
              </li>
            ))}
          </ul>
          {orders.hasNextPage && (
            <Button
              variant="secondary"
              loading={orders.isFetchingNextPage}
              onClick={() => void orders.fetchNextPage()}
            >
              عرض المزيد
            </Button>
          )}
        </>
      )}
    </div>
  );
}

import type { ReactNode } from "react";
import type { OrderStatus } from "../../api/http";
import { Badge } from "../../components/ui";
import { ORDER_STATUS } from "../../features/orders/labels";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";

/** Orders belong to the two parties: buyer and factory organizations. */
export function PartyOnly({ children }: { children: ReactNode }) {
  const { organization } = useOrgDetail();
  if (organization.type !== "buyer" && organization.type !== "factory") return <NotFoundPage />;
  return <>{children}</>;
}

export function OrderStatusBadge({ status }: { status: OrderStatus }) {
  const s = ORDER_STATUS[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

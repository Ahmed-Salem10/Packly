import type { ReactNode } from "react";
import type { RfqStatus } from "../../api/http";
import { Badge } from "../../components/ui";
import { RFQ_STATUS } from "../../features/rfq/labels";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";

/** RFQ screens exist for buyer organizations only (the server checks too). */
export function BuyerOnly({ children }: { children: ReactNode }) {
  const { organization } = useOrgDetail();
  if (organization.type !== "buyer") return <NotFoundPage />;
  return <>{children}</>;
}

export function RfqStatusBadge({ status }: { status: RfqStatus }) {
  const s = RFQ_STATUS[status];
  return <Badge tone={s.tone}>{s.label}</Badge>;
}

/** A fresh Idempotency-Key, kept by the caller for retries of one action. */
export function newKey(): string {
  return crypto.randomUUID();
}

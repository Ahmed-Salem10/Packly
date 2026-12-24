import { useState } from "react";
import { Link, useParams } from "react-router";
import type { BuyerQuotation, QuotationRevision, Rfq } from "../../api/http";
import { api } from "../../api/http";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, buttonClass, Notice } from "../../components/ui";
import { saveBlob } from "../../features/files/ProtectedImage";
import { useBuyerQuotation } from "../../features/quotations/queries";
import { RevisionView } from "../../features/quotations/RevisionView";
import { labelOf, WITHDRAW_REASONS } from "../../features/rfq/labels";
import { useRfq } from "../../features/rfq/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "./common";

/**
 * `/o/:orgId/rfqs/:rfqId/quotations/:quotationId` (E29, E30, E32): the
 * current revision, and apart from it the negotiation history, each earlier
 * revision labelled "superseded" or "withdrawn" (FR-AWD-08). Drafts never
 * reach the buyer.
 */
export function BuyerQuotationPage() {
  return (
    <BuyerOnly>
      <Page />
    </BuyerOnly>
  );
}

function Page() {
  const { rfqId = "", quotationId = "" } = useParams();
  const { organization } = useOrgDetail();
  const rfq = useRfq(organization.id, rfqId);
  const quotation = useBuyerQuotation(organization.id, rfqId, quotationId);
  if (rfq.isPending || quotation.isPending) return <LoadingCard label="جارٍ تحميل العرض" />;
  if (rfq.isError) return <LoadError error={rfq.error} onRetry={() => void rfq.refetch()} />;
  if (quotation.isError)
    return <LoadError error={quotation.error} onRetry={() => void quotation.refetch()} />;
  return <View orgId={organization.id} rfq={rfq.data} quotation={quotation.data} />;
}

function View({ orgId, rfq, quotation }: { orgId: string; rfq: Rfq; quotation: BuyerQuotation }) {
  const [error, setError] = useState<string | null>(null);
  const download = (revision: QuotationRevision) => (fileId: string, filename: string) => {
    setError(null);
    void api.rfqs
      .quotationAttachment(orgId, rfq.id, quotation.id, revision.id, fileId)
      .then((blob) => {
        saveBlob(blob, filename);
      })
      .catch((e: unknown) => {
        setError(messageFor(e));
      });
  };
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        icon={<OrgLogo orgId={quotation.factory.organization_id} fileId={quotation.factory.logo_file_id} type="factory" viewerOrgId={orgId} className="size-12 rounded-control" />}
        title={`عرض ${quotation.factory.name}`}
        description={`على طلب التسعير «${rfq.title}» رقم ${String(rfq.number)}`}
        action={quotation.factory.verified ? <Badge tone="success">موثّق</Badge> : undefined}
      />
      <div className="flex flex-wrap gap-3">
        <Link to={`/o/${orgId}/rfqs/${rfq.id}`} className={buttonClass("secondary")}>
          العودة إلى الطلب
        </Link>
        <Link to={`/o/${orgId}/rfqs/${rfq.id}/compare`} className={buttonClass("secondary")}>
          مقارنة العروض
        </Link>
      </div>
      {quotation.status === "withdrawn" && (
        <Notice tone="warning">
          سحب المصنع هذا العرض
          {quotation.withdraw_reason ? ` (${labelOf(WITHDRAW_REASONS, quotation.withdraw_reason)})` : ""}. لم يعد
          عرضاً سارياً ولا تمكن ترسيته؛ مراجعاته السابقة معروضة للرجوع إليها فقط.
        </Notice>
      )}
      {error && <Notice tone="error">{error}</Notice>}
      {quotation.current_revision && (
        <section aria-label="العرض الحالي" className="flex flex-col gap-3">
          <h2 id="current-revision" className="text-title font-semibold">
            العرض الحالي
          </h2>
          <RevisionView
            revision={quotation.current_revision}
            rfq={rfq}
            onDownload={download(quotation.current_revision)}
          />
        </section>
      )}
      {quotation.history.length > 0 && (
        <section aria-label="سجل التفاوض (مراجعات سابقة)" className="flex flex-col gap-3">
          <h2 id="revision-history" className="text-title font-semibold">
            سجل التفاوض (مراجعات سابقة)
          </h2>
          {quotation.history.map((revision) => (
            <RevisionView key={revision.id} revision={revision} rfq={rfq} onDownload={download(revision)} />
          ))}
        </section>
      )}
    </div>
  );
}

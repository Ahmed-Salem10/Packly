import { TagIcon } from "../../components/icons";
import { Button, Card, EmptyState } from "../../components/ui";
import { useRfqPages } from "../../features/rfq/queries";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "./common";
import { RfqRows } from "./RfqRows";

/** `/o/:orgId/quotes`: the requests that have quotations, ready to compare. */
export function QuotesPage() {
  return (
    <BuyerOnly>
      <Quotes />
    </BuyerOnly>
  );
}

function Quotes() {
  const { organization } = useOrgDetail();
  const list = useRfqPages(organization.id, { withQuotations: true });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex flex-col gap-6">
      <PageTitle title="عروض الأسعار" description="الطلبات التي وصلت عليها عروض. قارن بينها واختر الأنسب لك." />
      {list.isPending ? (
        <LoadingCard label="جارٍ تحميل عروض الأسعار" />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState icon={<TagIcon size={22} />} title="لم تصل عروض بعد" text="انشر طلب تسعير وادعُ المصانع، وستظهر عروضهم هنا." />
        </Card>
      ) : (
        <RfqRows orgId={organization.id} items={items} label="طلبات عليها عروض" />
      )}
      {list.hasNextPage && (
        <div>
          <Button variant="secondary" loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>عرض المزيد</Button>
        </div>
      )}
    </div>
  );
}

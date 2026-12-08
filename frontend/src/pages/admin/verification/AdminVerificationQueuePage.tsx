import { Link } from "react-router";
import { formatDate } from "../../../components/StatusTimeline";
import { Badge, Card } from "../../../components/ui";
import { REQUEST_KIND_LABEL } from "../../../features/verification/labels";
import { useStaffQueue } from "../../../features/verification/queries";
import { LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { StaffOnly } from "../StaffOnly";

/** `/admin/verification`: open requests, oldest first (J3). */
export function AdminVerificationQueuePage() {
  return (
    <StaffOnly>
      <Queue />
    </StaffOnly>
  );
}

function Queue() {
  const queue = useStaffQueue();
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle title="قائمة التوثيق" description="طلبات التوثيق المفتوحة، الأقدم أولاً." />
      {queue.isPending ? (
        <LoadingCard label="جارٍ تحميل قائمة التوثيق" />
      ) : queue.isError ? (
        <LoadError error={queue.error} onRetry={() => void queue.refetch()} />
      ) : queue.data.items.length === 0 ? (
        <Card className="p-6 text-center">
          <p className="text-body text-on-surface-variant">لا توجد طلبات بانتظار المراجعة.</p>
        </Card>
      ) : (
        <ol className="flex flex-col gap-3" aria-label="طلبات التوثيق المفتوحة">
          {queue.data.items.map((item) => (
            <li key={item.id}>
              <Card className="flex flex-wrap items-center justify-between gap-3 p-5">
                <div className="flex min-w-0 flex-col gap-1">
                  <Link
                    to={`/admin/verification/${item.id}`}
                    className="text-label font-bold break-words text-primary hover:underline"
                  >
                    {item.organization_name}
                  </Link>
                  <span className="text-body-sm text-on-surface-variant">
                    أُرسل في <time dateTime={item.submitted_at}>{formatDate(item.submitted_at)}</time>
                  </span>
                </div>
                <Badge tone={item.kind === "re_review" ? "warning" : "primary"}>{REQUEST_KIND_LABEL[item.kind] ?? item.kind}</Badge>
              </Card>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

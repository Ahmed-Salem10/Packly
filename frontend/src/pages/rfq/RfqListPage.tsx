import { useState } from "react";
import { Link } from "react-router";
import type { RfqStatus } from "../../api/http";
import { FileIcon, PlusIcon } from "../../components/icons";
import { Button, buttonClass, Card, cx, EmptyState, TextField } from "../../components/ui";
import { RFQ_STATUS } from "../../features/rfq/labels";
import { useRfqPages } from "../../features/rfq/queries";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "./common";
import { RfqRows } from "./RfqRows";

const FILTERS: { value: RfqStatus | ""; label: string }[] = [
  { value: "", label: "الكل" },
  ...(Object.keys(RFQ_STATUS) as RfqStatus[]).map((value) => ({ value, label: RFQ_STATUS[value].label })),
];

/** `/o/:orgId/rfqs` (FR-RFQ-13): the buyer's RFQs by effective status. */
export function RfqListPage() {
  return (
    <BuyerOnly>
      <RfqList />
    </BuyerOnly>
  );
}

function RfqList() {
  const { organization, role } = useOrgDetail();
  const [status, setStatus] = useState<RfqStatus | "">("");
  const [q, setQ] = useState("");
  const list = useRfqPages(organization.id, { status, q: q.trim() });
  const items = list.data?.pages.flatMap((p) => p.items) ?? [];
  const canCreate = role !== "viewer";
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="طلبات التسعير"
        description="اطلب عروض أسعار من المصانع الموثقة وقارن بينها."
        action={
          canCreate ? (
            <Link
              to={`/o/${organization.id}/rfqs/new`}
              className={buttonClass()}
            >
              <PlusIcon size={18} />
              طلب تسعير جديد
            </Link>
          ) : undefined
        }
      />
      <div className="flex flex-col gap-4 lg:flex-row lg:items-end lg:justify-between">
        <div role="group" aria-label="الحالة" className="flex flex-wrap gap-2">
          {FILTERS.map(({ value, label }) => (
            <button
              key={value}
              type="button"
              aria-pressed={status === value}
              onClick={() => {
                setStatus(value);
              }}
              className={cx(
                "h-10 rounded-control border px-3.5 text-label font-semibold transition-colors duration-[var(--duration-state)]",
                status === value
                  ? "border-primary bg-primary text-on-primary"
                  : "border-outline-variant bg-surface-lowest text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
              )}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="lg:w-72">
          <TextField
            label="بحث في العنوان"
            type="search"
            maxLength={100}
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
            }}
          />
        </div>
      </div>
      {list.isPending ? (
        <LoadingCard label="جارٍ تحميل طلبات التسعير" />
      ) : list.isError ? (
        <LoadError error={list.error} onRetry={() => void list.refetch()} />
      ) : items.length === 0 ? (
        <Card>
          {status || q.trim() ? (
            <EmptyState icon={<FileIcon size={22} />} title="لا توجد نتائج" text="غيّر الحالة أو كلمة البحث." />
          ) : (
            <EmptyState
              icon={<FileIcon size={22} />}
              title="لا توجد طلبات تسعير بعد."
              text="اكتب مواصفات التغليف مرة واحدة، ثم ادعُ المصانع الموثقة لتقديم عروضها."
            />
          )}
        </Card>
      ) : (
        <RfqRows orgId={organization.id} items={items} label="طلبات التسعير" />
      )}
      {list.hasNextPage && (
        <div>
          <Button variant="secondary" loading={list.isFetchingNextPage} onClick={() => void list.fetchNextPage()}>
            عرض المزيد
          </Button>
        </div>
      )}
    </div>
  );
}

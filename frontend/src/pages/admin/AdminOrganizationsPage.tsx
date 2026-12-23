import { useState } from "react";
import { Link } from "react-router";
import { BadgeCheckIcon, BuildingIcon, FactoryIcon, RefreshIcon } from "../../components/icons";
import { Badge, Button, Card, Notice, Skeleton } from "../../components/ui";
import type { AdminOrganization, ControlFilter } from "../../api/http";
import type { DirectoryFilters } from "../../features/admin/queries";
import { useDirectory } from "../../features/admin/queries";
import { TYPE_LABEL } from "../../features/organizations/labels";
import { messageFor } from "../../lib/messages";
import { StaffOnly } from "./StaffOnly";

const SELECT =
  "h-11 w-full rounded-control border border-outline bg-surface-lowest px-3 text-field hover:border-outline-strong focus:border-primary focus:outline-2 focus:outline-primary/25";

const CONTROLS: { value: ControlFilter; label: string }[] = [
  { value: "subscription_ending", label: "الاشتراك قرب ينتهي" },
  { value: "subscription_ended", label: "الاشتراك انتهى" },
  { value: "subscription_none", label: "مصانع بدون اشتراك" },
  { value: "rfq_blocked", label: "ممنوع عنها الطلبات" },
  { value: "suspended", label: "حسابات موقوفة" },
];

/** `/admin/organizations` (Step 2.7 design 6): the tenant directory. Not audited. */
export function AdminOrganizationsPage() {
  return (
    <StaffOnly>
      <Directory />
    </StaffOnly>
  );
}

function Directory() {
  const [filters, setFilters] = useState<DirectoryFilters>({});
  const directory = useDirectory(filters);
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">المنشآت</h1>
        <p className="text-body text-on-surface-variant">كل منشآت المشترين والمصانع على Packly، الأحدث أولاً.</p>
      </div>
      <Card className="grid gap-4 p-5 sm:grid-cols-3">
        <div className="flex flex-col gap-1.5">
          <label htmlFor="filter-type" className="text-label font-semibold">
            النوع
          </label>
          <select
            id="filter-type"
            className={SELECT}
            value={filters.type ?? ""}
            onChange={(e) => {
              const value = e.target.value;
              setFilters((f) => ({ ...f, type: value === "buyer" || value === "factory" ? value : undefined }));
            }}
          >
            <option value="">الكل</option>
            <option value="buyer">{TYPE_LABEL.buyer}</option>
            <option value="factory">{TYPE_LABEL.factory}</option>
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="filter-verified" className="text-label font-semibold">
            التوثيق
          </label>
          <select
            id="filter-verified"
            className={SELECT}
            value={filters.verified === undefined ? "" : String(filters.verified)}
            onChange={(e) => {
              const value = e.target.value;
              setFilters((f) => ({ ...f, verified: value === "" ? undefined : value === "true" }));
            }}
          >
            <option value="">الكل</option>
            <option value="true">موثقة</option>
            <option value="false">غير موثقة</option>
          </select>
        </div>
        <div className="flex flex-col gap-1.5">
          <label htmlFor="filter-control" className="text-label font-semibold">
            الحساب والاشتراك
          </label>
          <select
            id="filter-control"
            className={SELECT}
            value={filters.control ?? ""}
            onChange={(e) => {
              const control = CONTROLS.find((c) => c.value === e.target.value)?.value;
              setFilters((f) => ({ ...f, control }));
            }}
          >
            <option value="">الكل</option>
            {CONTROLS.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </div>
      </Card>
      {directory.isPending ? (
        <Card className="flex flex-col gap-3 p-6" aria-busy="true" aria-label="جارٍ تحميل المنشآت">
          <Skeleton className="h-5 w-56" />
          <Skeleton className="h-5 w-72" />
        </Card>
      ) : directory.isError ? (
        <Notice
          tone="error"
          action={
            <Button variant="secondary" className="h-9" onClick={() => void directory.refetch()}>
              <RefreshIcon size={16} />
              إعادة المحاولة
            </Button>
          }
        >
          {messageFor(directory.error)}
        </Notice>
      ) : (
        <DirectoryList
          items={directory.data.pages.flatMap((p) => p.items)}
          more={directory.hasNextPage}
          loadingMore={directory.isFetchingNextPage}
          onMore={() => void directory.fetchNextPage()}
        />
      )}
    </div>
  );
}

function DirectoryList({
  items,
  more,
  loadingMore,
  onMore,
}: {
  items: AdminOrganization[];
  more: boolean;
  loadingMore: boolean;
  onMore: () => void;
}) {
  if (items.length === 0) {
    return (
      <Card className="p-6">
        <p className="text-body text-on-surface-variant">لا توجد منشآت مطابقة.</p>
      </Card>
    );
  }
  return (
    <>
      <Card className="overflow-hidden">
        <ul className="divide-y divide-outline-variant" aria-label="المنشآت">
          {items.map((org) => (
            <li key={org.id}>
              <Link to={`/admin/organizations/${org.id}`} className="flex flex-wrap items-center gap-3 px-5 py-4 hover:bg-surface-low">
                <span className="grid size-10 shrink-0 place-items-center rounded-control bg-surface-low text-on-surface-variant">
                  {org.type === "factory" ? <FactoryIcon size={20} /> : <BuildingIcon size={20} />}
                </span>
                <span className="flex min-w-0 flex-1 flex-col gap-0.5">
                  <span className="truncate text-label font-semibold">{org.name}</span>
                  <span className="text-body-sm text-on-surface-variant">
                    {TYPE_LABEL[org.type as "buyer" | "factory"]} · {org.member_count} أعضاء
                  </span>
                </span>
                {org.suspended_at && <Badge tone="error">موقوفة</Badge>}
                {org.rfq_blocked_at && <Badge tone="warning">ممنوع الطلبات</Badge>}
                {org.verified ? (
                  <Badge tone="success">
                    <BadgeCheckIcon size={14} />
                    موثقة
                  </Badge>
                ) : (
                  <Badge>غير موثقة</Badge>
                )}
              </Link>
            </li>
          ))}
        </ul>
      </Card>
      {more && (
        <div>
          <Button variant="secondary" loading={loadingMore} onClick={onMore}>
            عرض المزيد
          </Button>
        </div>
      )}
    </>
  );
}

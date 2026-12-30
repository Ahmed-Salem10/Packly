import { useInfiniteQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { DirectoryEntry } from "../../api/http";
import { api } from "../../api/http";
import { SelectField } from "../../components/forms";
import { BadgeCheckIcon, FactoryIcon } from "../../components/icons";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, Card, EmptyState, TextField, buttonClass, cx } from "../../components/ui";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "./common";

/** `/o/:orgId/factories`: the directory of the factories on Packly (E12), for members. */
export function FactoriesPage() {
  return (
    <BuyerOnly>
      <Directory />
    </BuyerOnly>
  );
}

function Directory() {
  const { organization, role } = useOrgDetail();
  const vocabulary = useVocabulary();
  const [q, setQ] = useState("");
  const [packagingTypeId, setPackagingTypeId] = useState("");
  const [governorateId, setGovernorateId] = useState("");
  const allowed = role !== "viewer";
  const search = useInfiniteQuery({
    queryKey: ["factory-directory", organization.id, "pages", q.trim(), packagingTypeId, governorateId],
    enabled: allowed,
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api.directory(organization.id, {
        ...(q.trim() ? { q: q.trim() } : {}),
        ...(packagingTypeId ? { packagingTypeId } : {}),
        ...(governorateId ? { governorateId } : {}),
        ...(pageParam ? { after: pageParam } : {}),
      }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
  if (!allowed) return <NotFoundPage />;
  const items = search.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title="المصانع"
        description="كل مصانع التغليف على Packly. المصنع الذي راجع فريقنا مستنداته عليه علامة «موثق»، وهو الذي يمكنك دعوته بعد نشر طلب التسعير. اضغط على المصنع لترى منتجاته وصور شغله."
        action={
          <Link to={`/o/${organization.id}/rfqs/new`} className={buttonClass()}>
            اطلب عروض أسعار
          </Link>
        }
      />
      <div className="grid gap-4 sm:grid-cols-3">
        <TextField label="اسم المصنع" type="search" maxLength={100} value={q} onChange={(e) => { setQ(e.target.value); }} />
        <SelectField label="نوع التغليف" value={packagingTypeId} onChange={(e) => { setPackagingTypeId(e.target.value); }}>
          <option value="">الكل</option>
          {valuesOf(vocabulary.data, "packaging_type").map((v) => <option key={v.id} value={v.id}>{v.label_ar}</option>)}
        </SelectField>
        <SelectField label="المحافظة" value={governorateId} onChange={(e) => { setGovernorateId(e.target.value); }}>
          <option value="">الكل</option>
          {valuesOf(vocabulary.data, "governorate").map((v) => <option key={v.id} value={v.id}>{v.label_ar}</option>)}
        </SelectField>
      </div>
      {search.isPending ? (
        <LoadingCard label="جارٍ تحميل المصانع" />
      ) : search.isError ? (
        <LoadError error={search.error} onRetry={() => void search.refetch()} />
      ) : items.length === 0 ? (
        <Card>
          <EmptyState icon={<FactoryIcon size={22} />} title="لا توجد مصانع مطابقة" text="غيّر الاسم أو نوع التغليف أو المحافظة." />
        </Card>
      ) : (
        <ul aria-label="المصانع" className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {items.map((f) => <FactoryCard key={f.organization_id} factory={f} />)}
        </ul>
      )}
      {search.hasNextPage && (
        <div>
          <Button variant="secondary" loading={search.isFetchingNextPage} onClick={() => void search.fetchNextPage()}>عرض المزيد</Button>
        </div>
      )}
    </div>
  );
}

export function FactoryCard({ factory: f, compact = false }: { factory: DirectoryEntry; compact?: boolean }) {
  const { orgId } = useParams();
  const Name = compact ? "h3" : "h2";
  const place = [f.governorate?.label_ar, f.city].filter(Boolean).join(" · ");
  const types = [...new Set(f.capabilities.map((c) => c.packaging_type?.label_ar).filter((t) => t !== undefined))];
  return (
    <li className={cx("relative flex min-w-0 flex-col gap-3 rounded-card border border-outline-variant p-4", compact ? "bg-surface-low" : "bg-surface-lowest shadow-[var(--shadow-card)]", orgId && "hover:border-primary")}>
      <div className="flex items-center gap-3">
        <OrgLogo
          orgId={f.organization_id}
          fileId={f.logo_file_id}
          type="factory"
          viewerOrgId={orgId}
          iconSize={22}
          className="size-11 rounded-control"
        />
        <div className="flex min-w-0 flex-col">
          <Name className="text-label font-bold break-words">
            {orgId ? (
              // The whole card opens the factory's page.
              <Link to={`/o/${orgId}/factories/${f.organization_id}`} className="after:absolute after:inset-0 after:rounded-card hover:underline">
                {f.name}
              </Link>
            ) : (
              f.name
            )}
          </Name>
          {place && <span className="text-body-sm text-on-surface-variant">{place}</span>}
        </div>
      </div>
      {!compact && f.description && <p className="line-clamp-3 text-body text-on-surface-variant">{f.description}</p>}
      <div className="mt-auto flex flex-wrap gap-1.5">
        {f.verified ? <Badge tone="success"><BadgeCheckIcon size={14} />موثق</Badge> : <Badge tone="warning">غير موثق</Badge>}
        {types.slice(0, compact ? 2 : 5).map((t) => <Badge key={t}>{t}</Badge>)}
      </div>
    </li>
  );
}

import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { DirectoryFactory } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { BadgeCheckIcon, FactoryIcon } from "../../components/icons";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, Card, EmptyState, Notice, Skeleton, buttonClass, cx } from "../../components/ui";
import { unitLabel, WORKFORCE_LABEL } from "../../features/factory/labels";
import { useVocabulary } from "../../features/vocabulary/queries";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "./common";

/**
 * `/o/:orgId/factories/:factoryId`: one factory of the directory, for members
 * of a buyer. Its phone and street address are never here (FR-DIR-03).
 */
export function FactoryPage() {
  return (
    <BuyerOnly>
      <Page />
    </BuyerOnly>
  );
}

function Page() {
  const { factoryId = "" } = useParams();
  const { organization, role } = useOrgDetail();
  const allowed = role !== "viewer";
  const factory = useQuery({
    queryKey: ["factory-directory", organization.id, "factory", factoryId],
    enabled: allowed,
    queryFn: () => api.directoryFactory(organization.id, factoryId),
  });
  if (!allowed) return <NotFoundPage />;
  if (factory.isPending) return <LoadingCard label="جارٍ تحميل صفحة المصنع" />;
  if (factory.isError) {
    // Hidden or suspended since the list was loaded, or a wrong address.
    if (factory.error instanceof ApiError && [404, 422].includes(factory.error.status))
      return (
        <Card>
          <EmptyState
            icon={<FactoryIcon size={22} />}
            title="هذا المصنع غير متاح"
            text="ربما أخفى المصنع صفحته أو تغيّر العنوان."
            action={<BackLink orgId={organization.id} />}
          />
        </Card>
      );
    return <LoadError error={factory.error} onRetry={() => void factory.refetch()} />;
  }
  return <View orgId={organization.id} factory={factory.data} />;
}

function BackLink({ orgId }: { orgId: string }) {
  return (
    <Link to={`/o/${orgId}/factories`} className={buttonClass("secondary")}>
      كل المصانع
    </Link>
  );
}

function View({ orgId, factory: f }: { orgId: string; factory: DirectoryFactory }) {
  const place = [f.governorate?.label_ar, f.city].filter(Boolean).join("، ");
  const facts = [
    { label: "سنة التأسيس", value: f.established_year ? String(f.established_year) : null },
    { label: "عدد العاملين", value: f.workforce_band ? (WORKFORCE_LABEL[f.workforce_band] ?? null) : null },
    {
      label: "مناطق التوصيل",
      value: f.coverage.all ? "كل المحافظات" : f.coverage.governorates.map((g) => g.label_ar).join("، "),
    },
    { label: "خدمات إضافية", value: f.services.map((s) => s.label_ar).join("، ") },
  ].filter((fact) => fact.value);
  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        icon={
          <OrgLogo
            orgId={f.organization_id}
            fileId={f.logo_file_id}
            type="factory"
            viewerOrgId={orgId}
            iconSize={32}
            className="size-16 rounded-control sm:size-20"
          />
        }
        title={f.name}
        {...(place ? { description: place } : {})}
        action={
          f.verified ? (
            <Badge tone="success"><BadgeCheckIcon size={14} />موثق</Badge>
          ) : (
            <Badge tone="warning">غير موثق</Badge>
          )
        }
      />
      <div className="flex flex-wrap gap-3">
        {f.verified && (
          <Link to={`/o/${orgId}/rfqs/new`} className={buttonClass()}>
            اطلب عروض أسعار
          </Link>
        )}
        <BackLink orgId={orgId} />
      </div>
      <Notice tone="info">
        {f.verified
          ? "راجع فريق Packly مستندات هذا المصنع. انشر طلب التسعير، ثم ادعُ المصنع من صفحة الطلب."
          : "لم يراجع فريق Packly مستندات هذا المصنع بعد، ولا يمكن دعوته لطلب تسعير قبل توثيقه."}
      </Notice>
      {(f.description || facts.length > 0) && (
        <Section title="عن المصنع">
          <Card className="flex flex-col gap-5 p-5">
            {f.description && <p className="max-w-prose text-body whitespace-pre-line break-words">{f.description}</p>}
            {facts.length > 0 && (
              <dl className="grid gap-4 text-body-sm sm:grid-cols-2">
                {facts.map((fact) => (
                  <div key={fact.label}>
                    <dt className="text-on-surface-variant">{fact.label}</dt>
                    <dd className="font-semibold">{fact.value}</dd>
                  </div>
                ))}
              </dl>
            )}
          </Card>
        </Section>
      )}
      <Section title="صور من شغل المصنع">
        {f.photos.length === 0 ? (
          <Empty>لم يضف المصنع صوراً بعد.</Empty>
        ) : (
          <Photos orgId={orgId} factory={f} />
        )}
      </Section>
      <Section title="المنتجات والخدمات">
        {f.capabilities.length === 0 ? <Empty>لم يضف المصنع منتجات بعد.</Empty> : <Products factory={f} />}
      </Section>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-3">
      <h2 className="text-title font-bold">{title}</h2>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <Card className="p-5"><p className="text-body text-on-surface-variant">{children}</p></Card>;
}

function Products({ factory }: { factory: DirectoryFactory }) {
  const units = useVocabulary().data?.units ?? {};
  return (
    <ul aria-label="المنتجات والخدمات" className="grid gap-4 lg:grid-cols-2">
      {factory.capabilities.map((c, i) => {
        const extras = [...c.materials, ...c.printing_methods, ...c.finishes].map((v) => v.label_ar);
        const size =
          c.size_min_mm && c.size_max_mm
            ? `من ${String(c.size_min_mm)} إلى ${String(c.size_max_mm)} مم`
            : c.size_max_mm
              ? `حتى ${String(c.size_max_mm)} مم`
              : c.size_min_mm
                ? `من ${String(c.size_min_mm)} مم`
                : null;
        return (
          <li key={i} className="flex min-w-0 flex-col gap-3 rounded-card border border-outline-variant bg-surface-lowest p-5">
            <h3 className="text-label font-bold break-words">{c.summary}</h3>
            <div className="flex flex-wrap gap-1.5">
              {c.packaging_type && <Badge>{c.packaging_type.label_ar}</Badge>}
              {c.product_type && <Badge>{c.product_type.label_ar}</Badge>}
            </div>
            <dl className="grid grid-cols-2 gap-3 text-body-sm">
              <Fact label="أقل كمية">{c.moq.toLocaleString("en")} {unitLabel(units, "moq", c.moq_unit)}</Fact>
              <Fact label="مدة التنفيذ">{c.lead_days} يوم</Fact>
              {size && <Fact label="المقاسات">{size}</Fact>}
              {extras.length > 0 && <Fact label="الخامات والطباعة والتشطيب" wide>{extras.join("، ")}</Fact>}
            </dl>
          </li>
        );
      })}
    </ul>
  );
}

function Fact({ label, wide = false, children }: { label: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className={cx(wide && "col-span-2")}>
      <dt className="text-on-surface-variant">{label}</dt>
      <dd className="font-semibold">{children}</dd>
    </div>
  );
}

function Photos({ orgId, factory }: { orgId: string; factory: DirectoryFactory }) {
  const [open, setOpen] = useState<number | null>(null);
  const photos = factory.photos;
  const alt = (i: number) => `صورة ${String(i + 1)} من شغل ${factory.name}`;
  const show = (i: number) => { setOpen((i + photos.length) % photos.length); };
  const current = open === null ? undefined : photos[open];
  return (
    <>
      <ul aria-label="صور من شغل المصنع" className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-4">
        {photos.map((id, i) => (
          <li key={id}>
            <button
              type="button"
              aria-label={`تكبير ${alt(i)}`}
              className="block w-full cursor-pointer overflow-hidden rounded-card border border-outline-variant"
              onClick={() => { show(i); }}
            >
              <Photo orgId={orgId} factoryId={factory.organization_id} fileId={id} alt="" className="aspect-[4/3] w-full object-cover" />
            </button>
          </li>
        ))}
      </ul>
      <Dialog.Root open={current !== undefined} onOpenChange={(next) => { if (!next) setOpen(null); }}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/70" />
          <Dialog.Content
            aria-describedby={undefined}
            className="fixed inset-x-0 top-1/2 z-50 mx-auto flex max-h-[94dvh] w-[calc(100%-2rem)] max-w-4xl -translate-y-1/2 flex-col gap-3 overflow-y-auto rounded-card bg-surface-lowest p-4"
          >
            <Dialog.Title className="text-label font-semibold">{open === null ? "" : alt(open)}</Dialog.Title>
            {current !== undefined && open !== null && (
              <Photo
                key={current}
                orgId={orgId}
                factoryId={factory.organization_id}
                fileId={current}
                alt={alt(open)}
                className="h-[70dvh] w-full rounded-control object-contain"
              />
            )}
            <div className="flex flex-wrap justify-between gap-2">
              {photos.length > 1 && open !== null && (
                <div className="flex gap-2">
                  <Button variant="secondary" onClick={() => { show(open - 1); }}>السابقة</Button>
                  <Button variant="secondary" onClick={() => { show(open + 1); }}>التالية</Button>
                </div>
              )}
              <Dialog.Close asChild><Button variant="secondary">إغلاق</Button></Dialog.Close>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}

/** The bytes stay in the query cache for a while; the object URL lives as long as the image. */
function Photo({ orgId, factoryId, fileId, alt, className }: { orgId: string; factoryId: string; fileId: string; alt: string; className: string }) {
  const image = useQuery({
    queryKey: ["factory-photo", orgId, factoryId, fileId],
    queryFn: () => api.directoryPhoto(orgId, factoryId, fileId),
    staleTime: Infinity,
  });
  if (image.isError)
    return (
      <span className={cx("grid place-items-center bg-surface-low p-3 text-body-sm text-on-surface-variant", className)}>
        تعذر تحميل الصورة
      </span>
    );
  if (!image.data) return <Skeleton className={className} />;
  const blob = image.data;
  return (
    <img
      alt={alt}
      className={className}
      ref={(el) => {
        if (!el) return;
        const url = URL.createObjectURL(blob);
        el.src = url;
        return () => { URL.revokeObjectURL(url); };
      }}
    />
  );
}

import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import type { Design } from "../../api/http";
import { api } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { BrushIcon, CopyIcon, TrashIcon } from "../../components/icons";
import { PackagingArt } from "../../components/PackagingArt";
import { Button, Card, EmptyState, Notice, Spinner } from "../../components/ui";
import type { Images } from "../../features/designs/draw";
import type { Doc, Product } from "../../features/designs/model";
import { PRODUCTS, PRODUCT_CODES, newDoc, starter } from "../../features/designs/model";
import { designsKey, useDesignImages, useDesignStats, useDesigns } from "../../features/designs/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";
import { dayOf } from "../invitations/MyInvitations";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "../rfq/common";
import { Choices, IconButton } from "./controls";
import { DielineDialog } from "./DielineDialog";
import { UploadIcon } from "./icons";
import { ModelPicture } from "./Model";

/** `/o/:orgId/tools`: the packaging designer and the organization's designs. */
export function ToolsPage() {
  return (
    <BuyerOnly>
      <Tools />
    </BuyerOnly>
  );
}

const NO_IMAGES: Images = new Map();

function Tools() {
  const { organization, role } = useOrgDetail();
  const orgId = organization.id;
  const canEdit = role !== "viewer";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const designs = useDesigns(orgId);
  const [samples] = useState(() => PRODUCT_CODES.map((p): [Product, Doc] => [p, starter(p, organization.name.slice(0, 40))]));
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Design | null>(null);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [start, setStart] = useState<"sample" | "blank">("sample");
  const [importing, setImporting] = useState(false);
  const templates = useDesigns(orgId, "template");
  const saved = templates.data?.pages.flatMap((p) => p.items) ?? [];
  const returnFocus = useRef<HTMLElement | null>(null);
  const items = designs.data?.pages.flatMap((p) => p.items) ?? [];
  const refresh = () => queryClient.invalidateQueries({ queryKey: designsKey(orgId), predicate: (q) => q.queryKey[2] !== "one" });

  const create = async (key: string, name: string, document: Doc) => {
    setBusy(key);
    setFailure(null);
    try {
      const made = await api.designs.create(orgId, name.slice(0, 100), document);
      void refresh();
      await navigate(`/o/${orgId}/tools/designs/${made.id}`);
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setBusy(null);
    }
  };
  const remove = async () => {
    if (!deleting) return;
    setBusy("delete");
    setDeleteError(null);
    try {
      await api.designs.remove(orgId, deleting.id);
      setDeleting(null);
      await refresh();
    } catch (e) {
      setDeleteError(messageFor(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="banner flex items-end justify-between gap-6 overflow-hidden rounded-card px-5 py-6 sm:px-8">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-headline font-bold sm:text-display">الأدوات</h1>
          <p className="max-w-xl text-body sm:text-title">
            صمّم تغليفك بنفسك: اختر المنتج والألوان، أضف اللوجو، وشاهده مجسماً، ثم أرسله للمصانع مع طلب التسعير.
          </p>
        </div>
        <PackagingArt className="-mb-3 hidden w-72 shrink-0 md:block" />
      </div>
      {failure && <Notice tone="error">{failure}</Notice>}

      {canEdit && (
        <section aria-label="ابدأ تصميماً جديداً" className="flex flex-col gap-3">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-title font-bold">ابدأ تصميماً جديداً</h2>
            <Choices label="طريقة البدء" value={start} options={[["sample", "بتصميم جاهز"], ["blank", "من الصفر"]]} onChange={setStart} />
          </div>
          <ul className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-4">
            {samples.map(([product, sample]) => [product, start === "blank" ? newDoc(product) : sample] as const).map(([product, doc]) => (
              <li key={product}>
                <button
                  type="button"
                  disabled={busy !== null}
                  onClick={() => void create(product, `${PRODUCTS[product].name} ${organization.name}`, doc)}
                  className="flex h-full w-full flex-col items-center gap-2 rounded-card border border-outline-variant bg-surface-lowest p-4 text-label font-semibold shadow-[var(--shadow-card)] transition-colors hover:border-primary hover:bg-surface-low disabled:cursor-wait"
                >
                  <ModelPicture doc={doc} images={NO_IMAGES} label="" className="h-36 w-full" />
                  <span className="flex items-center gap-2">
                    {busy === product && <Spinner />}
                    {PRODUCTS[product].name}
                  </span>
                </button>
              </li>
            ))}
            <li>
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => { setImporting(true); }}
                className="flex h-full min-h-44 w-full flex-col items-center justify-center gap-2 rounded-card border border-dashed border-outline bg-surface-lowest p-4 text-center transition-colors hover:border-primary hover:bg-surface-low"
              >
                <UploadIcon size={28} className="text-primary" />
                <span className="text-label font-semibold">عندي قالب من المصنع</span>
                <span className="text-body-sm text-on-surface-variant">ارفع ملف القص SVG وصمّم عليه بمقاسه الحقيقي</span>
              </button>
            </li>
          </ul>
          {saved.length > 0 && (
            <>
              <h3 className="mt-2 text-label font-bold">قوالب منشأتك</h3>
              <ul aria-label="قوالب منشأتك" className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-6">
                {saved.map((t) => (
                  <li key={t.id}>
                    <button type="button" disabled={busy !== null} onClick={() => void create(t.id, t.name, t.document)} className="flex w-full flex-col items-center gap-2 rounded-card border border-outline-variant bg-surface-lowest p-3 text-body-sm font-semibold hover:border-primary hover:bg-surface-low disabled:cursor-wait">
                      <Thumbnail orgId={orgId} design={t} />
                      <span className="flex max-w-full items-center gap-2">{busy === t.id && <Spinner />}<span className="truncate">{t.name}</span></span>
                    </button>
                  </li>
                ))}
              </ul>
              {templates.hasNextPage && <div><Button variant="secondary" loading={templates.isFetchingNextPage} onClick={() => void templates.fetchNextPage()}>عرض المزيد من القوالب</Button></div>}
            </>
          )}
        </section>
      )}

      <Stats orgId={orgId} />

      <section aria-label="تصميماتك" className="flex flex-col gap-3">
        <h2 className="text-title font-bold">تصميماتك</h2>
        {designs.isPending ? (
          <LoadingCard label="جارٍ تحميل التصميمات" />
        ) : designs.isError ? (
          <LoadError error={designs.error} onRetry={() => void designs.refetch()} />
        ) : items.length === 0 ? (
          <Card>
            <EmptyState icon={<BrushIcon size={22} />} title="لا توجد تصميمات بعد" text={canEdit ? "اختر منتجاً من فوق وابدأ. كل تعديل يُحفظ وحده." : "تظهر هنا التصميمات التي يصنعها فريقك."} />
          </Card>
        ) : (
          <ul aria-label="التصميمات المحفوظة" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
            {items.map((design) => (
              <li key={design.id} className="relative flex flex-col gap-3 rounded-card border border-outline-variant bg-surface-lowest p-4 shadow-[var(--shadow-card)] hover:border-primary">
                <Thumbnail orgId={orgId} design={design} />
                <div className="flex items-end justify-between gap-2">
                  <div className="flex min-w-0 flex-col">
                    <Link to={`/o/${orgId}/tools/designs/${design.id}`} className="truncate text-label font-semibold after:absolute after:inset-0">
                      {design.name}
                    </Link>
                    <span className="text-body-sm text-on-surface-variant">
                      {PRODUCTS[design.document.product].name} · <bdi dir="ltr">{dayOf(design.updated_at)}</bdi>
                    </span>
                  </div>
                  {canEdit && (
                    <span className="relative z-10 flex shrink-0">
                      <IconButton label={`نسخة من ${design.name}`} disabled={busy !== null} onClick={() => void create(design.id, `نسخة من ${design.name}`, design.document)}>
                        <CopyIcon size={18} />
                      </IconButton>
                      <IconButton
                        label={`حذف ${design.name}`}
                        disabled={busy !== null}
                        onClick={() => {
                          returnFocus.current = document.activeElement as HTMLElement | null;
                          setDeleteError(null);
                          setDeleting(design);
                        }}
                      >
                        <TrashIcon size={18} />
                      </IconButton>
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
        {designs.hasNextPage && (
          <div>
            <Button variant="secondary" loading={designs.isFetchingNextPage} onClick={() => void designs.fetchNextPage()}>عرض المزيد</Button>
          </div>
        )}
      </section>
      {importing && <DielineDialog onClose={() => { setImporting(false); }} onReady={(doc) => { setImporting(false); void create("dieline", doc.dieline?.name ?? "قالب مصنع", doc); }} />}
      <ConfirmDialog
        open={deleting !== null}
        onOpenChange={(open) => { if (!open) setDeleting(null); }}
        title="حذف التصميم"
        description={deleting ? `سيُحذف «${deleting.name}» نهائياً. الملفات التي أرسلتها للمصانع من قبل لن تتأثر.` : ""}
        confirmLabel="حذف التصميم"
        pending={busy === "delete"}
        error={deleteError}
        onConfirm={() => void remove()}
        returnFocusRef={returnFocus}
      />
    </div>
  );
}

/** Counted from the organization's own designs and requests; nothing is tracked. */
function Stats({ orgId }: { orgId: string }) {
  const { data } = useDesignStats(orgId);
  if (!data || data.designs === 0) return null;
  const top = Object.entries(data.products).sort(([, a], [, b]) => b - a)[0];
  const cards: [string, number][] = [
    ["تصميمات", data.designs], ["عُدّلت آخر 30 يوماً", data.edited_last_30_days], ["نسخ أُرسلت", data.sent],
    ["طلبات فيها تصميم", data.rfqs_with_design], ["عروض وصلت عليها", data.offers_on_designs],
  ];
  return (
    <section aria-label="نشاط التصميم" className="flex flex-col gap-3">
      <h2 className="text-title font-bold">نشاط التصميم</h2>
      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5">
        {cards.map(([label, value]) => (
          <div key={label} className="flex flex-col-reverse gap-1 rounded-card border border-outline-variant bg-surface-lowest p-4">
            <dt className="text-body-sm text-on-surface-variant">{label}</dt>
            <dd className="text-headline font-bold tabular-nums">{value}</dd>
          </div>
        ))}
      </dl>
      {top && <p className="text-body-sm text-on-surface-variant">أكثر منتج تصممه: {PRODUCTS[top[0] as Product].name} ({top[1]}).</p>}
    </section>
  );
}

function Thumbnail({ orgId, design }: { orgId: string; design: Design }) {
  const { images } = useDesignImages(orgId, design.document);
  return <ModelPicture doc={design.document} images={images} label="" className="h-36 w-full" />;
}

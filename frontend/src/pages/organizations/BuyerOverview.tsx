import { useQuery } from "@tanstack/react-query";
import type { ComponentType, ReactNode } from "react";
import { Link } from "react-router";
import type { BuyerDashboard, OrganizationDetail } from "../../api/http";
import { api } from "../../api/http";
import { newRequestPath } from "../../app/nav";
import { useMe } from "../../app/useMe";
import {
  BoxIcon,
  BuildingIcon,
  ChartIcon,
  ClockIcon,
  FactoryIcon,
  FileIcon,
  ListIcon,
  PlusIcon,
  ScaleIcon,
  SettingsIcon,
  TagIcon,
} from "../../components/icons";
import { HowItWorks } from "../../components/HowItWorks";
import { PackagingArt } from "../../components/PackagingArt";
import { Badge, EmptyState, Notice, Skeleton, buttonClass, cx } from "../../components/ui";
import { TYPE_LABEL } from "../../features/organizations/labels";
import { ORDER_STATUS } from "../../features/orders/labels";
import { useBuyerDashboard, useRfqList, useRfqPages } from "../../features/rfq/queries";
import { LoadError } from "../factory/common";
import { FactoryCard } from "../rfq/FactoriesPage";
import { VerifiedBadge } from "./VerifiedBadge";

type Icon = ComponentType<{ size?: number }>;

/** The buyer's home. Every figure is counted from this organization's own records. */
export function BuyerOverview({ detail, created }: { detail: OrganizationDetail; created: boolean }) {
  const { organization: org, role } = detail;
  const dashboard = useBuyerDashboard(org.id);
  return (
    <div className="flex flex-col gap-4">
      {created && <Notice tone="success">تم إنشاء المنشأة، وأنت مالكها.</Notice>}
      <Welcome detail={detail} />
      {dashboard.isError ? (
        <LoadError error={dashboard.error} onRetry={() => void dashboard.refetch()} />
      ) : (
        <>
          <Stats orgId={org.id} data={dashboard.data} />
          <div className="grid gap-4 xl:grid-cols-[2fr_3fr]">
            <Activity orgId={org.id} data={dashboard.data} />
            <Performance data={dashboard.data} />
          </div>
        </>
      )}
      <div className={cx("grid gap-4", role !== "viewer" && "xl:grid-cols-[3fr_2fr]")}>
        {role !== "viewer" && <Factories orgId={org.id} />}
        <Actions detail={detail} orders={dashboard.data?.active_orders ?? 0} />
      </div>
    </div>
  );
}

function Welcome({ detail: { organization: org, role } }: { detail: OrganizationDetail }) {
  const { data: me } = useMe();
  const create = newRequestPath(org.id, role, "buyer");
  return (
    <div className="banner relative flex items-end justify-between gap-6 overflow-hidden rounded-card px-5 py-6 sm:px-8 sm:py-7">
      <div className="flex min-w-0 flex-col items-start gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-title font-semibold break-words">{org.name}</h1>
          <Badge tone="primary">{TYPE_LABEL[org.type]}</Badge>
          <VerifiedBadge verified={org.verified} />
        </div>
        <p className="text-headline font-bold break-words sm:text-display">مرحباً بك{me ? `، ${me.user.name}` : ""}</p>
        <p className="max-w-xl text-body sm:text-title">كل مصانع التغليف في مكان واحد. ابعت طلبك واستقبل عروض أسعار من مصانع متخصصة واختار العرض الأنسب لنشاطك.</p>
        <div className="mt-1 flex flex-wrap gap-3">
          {create && (
            <Link to={create} className="inline-flex h-11 items-center gap-2 rounded-control bg-white px-5 text-label font-bold text-[#084a82] hover:bg-[#eaf5ff]">
              <PlusIcon size={18} />
              إنشاء طلب جديد
            </Link>
          )}
          <HowItWorks side="buyer" className="inline-flex h-11 items-center gap-2 rounded-control border border-white/50 px-4 text-label font-semibold hover:bg-white/10" />
          <Link to={`/o/${org.id}/settings`} className="inline-flex h-11 items-center gap-2 rounded-control border border-white/50 px-4 text-label font-semibold hover:bg-white/10">
            <SettingsIcon size={18} />
            ملف المنشأة
          </Link>
        </div>
      </div>
      <PackagingArt className="-mb-4 hidden w-[min(24rem,38%)] shrink-0 md:block" />
    </div>
  );
}

/** This month against the last; no figure when there is nothing to compare with. */
export function monthChange(values: number[]): number | null {
  const [before = 0, now = 0] = values.slice(-2);
  return before === 0 ? null : Math.round(((now - before) / before) * 100);
}

export function waitLabel(hours: number | null): string {
  if (hours === null) return "—";
  return hours < 48 ? `${String(Math.max(1, Math.round(hours)))} ساعة` : `${(hours / 24).toFixed(1)} يوم`;
}

function Stats({ orgId, data }: { orgId: string; data: BuyerDashboard | undefined }) {
  const rfqs = data?.months.map((m) => m.rfqs) ?? [];
  const quotations = data?.months.map((m) => m.quotations) ?? [];
  return (
    <ul aria-label="أرقام المنشأة" className="grid grid-cols-2 gap-3 sm:gap-4 xl:grid-cols-4">
      <Stat Icon={BoxIcon} tone="primary" to={`/o/${orgId}/rfqs`} label="كل طلباتك" value={data?.rfqs} trend={rfqs} />
      <Stat Icon={TagIcon} tone="success" to={`/o/${orgId}/quotes`} label="عروض أسعار مستلمة" value={data?.quotations} trend={quotations} />
      <Stat Icon={ListIcon} tone="primary" to={`/o/${orgId}/orders`} label="أوامر شراء نشطة" value={data?.active_orders} />
      <Stat Icon={ClockIcon} tone="warning" label="متوسط انتظار أول عرض" value={data && waitLabel(data.first_quotation_hours)} />
    </ul>
  );
}

const TONE = {
  primary: "bg-primary-container text-on-primary-container",
  success: "bg-success-container text-on-success-container",
  warning: "bg-warning-container text-on-warning-container",
};

function Stat({
  Icon,
  tone,
  label,
  value,
  trend,
  to,
}: {
  Icon: Icon;
  tone: keyof typeof TONE;
  label: string;
  value: number | string | undefined;
  trend?: number[];
  /** The page with what is counted; the whole card opens it. */
  to?: string;
}) {
  const change = trend ? monthChange(trend) : null;
  return (
    <li className={cx("relative flex flex-col gap-2 rounded-card border border-outline-variant bg-surface-lowest p-4 shadow-[var(--shadow-card)]", to && "transition-colors hover:border-primary has-[a:focus-visible]:outline-2 has-[a:focus-visible]:outline-offset-2 has-[a:focus-visible]:outline-primary")}>
      <div className="flex items-start justify-between gap-2">
        <div className="flex min-w-0 flex-col">
          {value === undefined ? (
            <Skeleton className="h-8 w-14" />
          ) : (
            <span className="text-headline font-bold tabular-nums">{value}</span>
          )}
          {to ? (
            <Link to={to} className="text-body-sm text-on-surface-variant outline-none after:absolute after:inset-0">{label}</Link>
          ) : (
            <span className="text-body-sm text-on-surface-variant">{label}</span>
          )}
        </div>
        <span className={cx("grid size-10 shrink-0 place-items-center rounded-full sm:size-11", TONE[tone])}>
          <Icon size={22} />
        </span>
      </div>
      {trend && trend.some((v) => v > 0) && (
        <div className="mt-auto flex items-end justify-between gap-3">
          <Sparkline values={trend} />
          {change !== null && (
            <span className="shrink-0 text-body-sm text-on-surface-variant tabular-nums">
              <bdi dir="ltr" className={cx("font-semibold", change >= 0 ? "text-success" : "text-error")}>
                {change > 0 ? `+${String(change)}` : change}%
              </bdi>{" "}
              هذا الشهر
            </span>
          )}
        </div>
      )}
    </li>
  );
}

/** Oldest month on the right, as Arabic reads. */
function Sparkline({ values }: { values: number[] }) {
  const max = Math.max(...values, 1);
  const points = values.map((v, i) => `${String(100 - (i * 100) / (values.length - 1))},${String(26 - (v / max) * 22)}`);
  return (
    <svg viewBox="0 0 100 28" preserveAspectRatio="none" aria-hidden="true" className="h-7 min-w-0 flex-1 text-primary">
      <polyline points={points.join(" ")} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />
    </svg>
  );
}

function Panel({
  title,
  Icon,
  action,
  children,
}: {
  title: string;
  Icon: Icon;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    // Named by `aria-label`, not `aria-labelledby`: see src/test/regions.ts.
    <section aria-label={title} className="flex min-w-0 flex-col rounded-card border border-outline-variant bg-surface-lowest p-4 shadow-[var(--shadow-card)] sm:p-5">
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span className="text-primary">
            <Icon size={20} />
          </span>
          <h2 className="text-title font-bold">{title}</h2>
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

const Loading = () => (
  <div aria-busy="true" className="flex flex-col gap-3">
    <Skeleton className="h-5 w-3/4" />
    <Skeleton className="h-5 w-full" />
    <Skeleton className="h-5 w-2/3" />
  </div>
);

const ago = new Intl.RelativeTimeFormat("ar-EG-u-nu-latn", { numeric: "auto" });
export function timeAgo(iso: string, now = Date.now()): string {
  const minutes = Math.round((new Date(iso).getTime() - now) / 60_000);
  if (minutes > -60) return ago.format(Math.min(minutes, 0), "minute");
  if (minutes > -60 * 24) return ago.format(Math.round(minutes / 60), "hour");
  return ago.format(Math.round(minutes / 1440), "day");
}

type Event = BuyerDashboard["activity"][number];

function describe(event: Event): { text: string; Icon: Icon; path: string } {
  if (event.kind === "quotation_received")
    return { text: `عرض سعر من ${event.factory_name ?? "مصنع"} على «${event.title}»`, Icon: TagIcon, path: "rfqs" };
  if (event.kind === "rfq_published") return { text: `نُشر الطلب «${event.title}»`, Icon: FileIcon, path: "rfqs" };
  const status = ORDER_STATUS[event.order_status as keyof typeof ORDER_STATUS].label;
  return { text: `أمر الشراء رقم ${String(event.number)}: ${status}`, Icon: BoxIcon, path: "orders" };
}

function Activity({ orgId, data }: { orgId: string; data: BuyerDashboard | undefined }) {
  return (
    <Panel title="النشاط الأخير" Icon={ClockIcon}>
      {!data ? (
        <Loading />
      ) : data.activity.length === 0 ? (
        <EmptyState icon={<ClockIcon size={22} />} title="لا يوجد نشاط بعد" text="يظهر هنا نشر الطلبات والعروض الجديدة وتحديثات أوامر الشراء." />
      ) : (
        <ol className="flex flex-col">
          {data.activity.map((event) => {
            const { text, Icon, path } = describe(event);
            return (
              <li key={`${event.kind}-${event.id}-${event.at}`} className="group relative flex gap-3 pb-4 last:pb-0">
                <span aria-hidden="true" className="absolute start-[0.9375rem] top-8 bottom-0 w-px bg-outline-variant group-last:hidden" />
                <span className="grid size-8 shrink-0 place-items-center rounded-full bg-primary-container text-on-primary-container">
                  <Icon size={16} />
                </span>
                <span className="flex min-w-0 flex-col">
                  <Link to={`/o/${orgId}/${path}/${event.id}`} className="text-label break-words hover:text-primary hover:underline">
                    {text}
                  </Link>
                  <time dateTime={event.at} className="text-body-sm text-on-surface-variant">
                    {timeAgo(event.at)}
                  </time>
                </span>
              </li>
            );
          })}
        </ol>
      )}
    </Panel>
  );
}

const monthName = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { month: "long", timeZone: "UTC" });

function Performance({ data }: { data: BuyerDashboard | undefined }) {
  const months = data?.months ?? [];
  const max = Math.max(4, ...months.flatMap((m) => [m.rfqs, m.quotations]));
  const top = Math.ceil(max / 4) * 4;
  const ticks = [4, 3, 2, 1, 0].map((n) => (top / 4) * n);
  const share = (v: number) => `${String((v / top) * 100)}%`;
  return (
    <Panel
      title="الطلبات والعروض خلال آخر 6 أشهر"
      Icon={ChartIcon}
      action={
        <div aria-hidden="true" className="flex gap-4 text-body-sm text-on-surface-variant">
          <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-primary" />طلبات</span>
          <span className="flex items-center gap-1.5"><span className="size-2.5 rounded-sm bg-success" />عروض</span>
        </div>
      }
    >
      {!data ? (
        <Loading />
      ) : (
        <>
          <div aria-hidden="true" className="flex min-h-52 flex-1 gap-3">
            <div className="flex flex-col justify-between pb-6 text-label-sm text-on-surface-variant tabular-nums">
              {ticks.map((t) => <span key={t} className="-my-2">{t}</span>)}
            </div>
            <div className="relative flex min-w-0 flex-1">
              <div className="absolute inset-x-0 top-0 bottom-6 flex flex-col justify-between">
                {ticks.map((t) => <span key={t} className="h-px bg-outline-variant" />)}
              </div>
              {months.map((m) => (
                <div key={m.month} className="relative flex min-w-0 flex-1 flex-col">
                  <div className="flex flex-1 items-end justify-center gap-1">
                    <span className="w-[min(1.5rem,32%)] rounded-t-sm bg-primary" style={{ height: share(m.rfqs) }} />
                    <span className="w-[min(1.5rem,32%)] rounded-t-sm bg-success" style={{ height: share(m.quotations) }} />
                  </div>
                  <span className="h-6 truncate pt-1.5 text-center text-label-sm text-on-surface-variant">
                    {monthName.format(new Date(`${m.month}-01T00:00:00Z`))}
                  </span>
                </div>
              ))}
            </div>
          </div>
          <table className="sr-only">
            <caption>الطلبات والعروض في كل شهر</caption>
            <thead><tr><th scope="col">الشهر</th><th scope="col">طلبات</th><th scope="col">عروض</th></tr></thead>
            <tbody>
              {months.map((m) => (
                <tr key={m.month}><th scope="row">{m.month}</th><td>{m.rfqs}</td><td>{m.quotations}</td></tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </Panel>
  );
}

function Factories({ orgId }: { orgId: string }) {
  const directory = useQuery({
    queryKey: ["factory-directory", orgId, "", "", ""],
    queryFn: () => api.directory(orgId),
  });
  const items = directory.data?.items.slice(0, 3) ?? [];
  return (
    <Panel
      title="مصانع على Packly"
      Icon={FactoryIcon}
      action={items.length > 0 && <Link to={`/o/${orgId}/factories`} className="text-label font-semibold text-primary hover:underline">عرض الدليل كاملاً</Link>}
    >
      {directory.isPending ? (
        <Loading />
      ) : directory.isError ? (
        <LoadError error={directory.error} onRetry={() => void directory.refetch()} />
      ) : items.length === 0 ? (
        <EmptyState icon={<FactoryIcon size={22} />} title="لا توجد مصانع في الدليل بعد" text="تظهر هنا المصانع بعد أن تكمل ملفها." />
      ) : (
        <ul className="grid gap-3 sm:grid-cols-3">
          {items.map((f) => <FactoryCard key={f.organization_id} factory={f} compact />)}
        </ul>
      )}
    </Panel>
  );
}

function Actions({ detail: { organization: org, role }, orders }: { detail: OrganizationDetail; orders: number }) {
  const offers = useRfqPages(org.id, { withQuotations: true });
  const drafts = useRfqList(org.id, "draft", "");
  const base = `/o/${org.id}`;
  const compare = offers.data?.pages[0]?.items.find((r) => r.effective_status === "published" || r.effective_status === "closed");
  const draft = drafts.data?.items[0];
  const rows: { Icon: Icon; title: string; text: string; to: string; label: string }[] = [];
  if (compare)
    rows.push({ Icon: ScaleIcon, title: "قارن العروض المستلمة", text: `«${compare.title}» عليه ${String(compare.quotation_count)} من العروض`, to: `${base}/rfqs/${compare.id}/compare`, label: "قارن الآن" });
  if (draft && role !== "viewer")
    rows.push({ Icon: FileIcon, title: "أكمل المسودة", text: `«${draft.title}» لم يُنشر بعد`, to: `${base}/rfqs/${draft.id}`, label: "أكمل" });
  if (orders > 0)
    rows.push({ Icon: BoxIcon, title: "تابع أوامر الشراء", text: `لديك ${String(orders)} قيد المتابعة`, to: `${base}/orders`, label: "متابعة" });
  if (org.address === null && role === "owner")
    rows.push({ Icon: BuildingIcon, title: "أضف عنوان منشأتك", text: "يظهر في بيانات المنشأة", to: `${base}/settings`, label: "إضافة" });
  return (
    <Panel title="إجراءات مهمة لك" Icon={ListIcon}>
      {offers.isPending || drafts.isPending ? (
        <Loading />
      ) : rows.length === 0 ? (
        <p className="text-body text-on-surface-variant">لا يوجد ما يحتاج إلى إجراء منك الآن.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-outline-variant">
          {rows.map(({ Icon, title, text, to, label }) => (
            <li key={title} className="flex items-center gap-3 py-3 first:pt-0 last:pb-0">
              <span className="grid size-10 shrink-0 place-items-center rounded-control bg-primary-container text-on-primary-container">
                <Icon size={20} />
              </span>
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="text-label font-semibold">{title}</span>
                <span className="text-body-sm break-words text-on-surface-variant">{text}</span>
              </span>
              <Link to={to} aria-label={`${label}: ${title}`} className={buttonClass("secondary")}>{label}</Link>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

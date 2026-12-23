import { Badge, buttonClass, Card, Notice } from "../../components/ui";
import { useSubscription } from "../../features/accounts/queries";
import { formatDay, money, PLANS, STATE } from "../../features/accounts/subscription";
import { whatsappUrl } from "../../lib/contact";
import { LoadError, LoadingCard } from "./common";

/** At the top of the factory's dashboard, only when new RFQs stopped or will. */
export function SubscriptionNotice({ orgId }: { orgId: string }) {
  const { data } = useSubscription(orgId);
  if (!data) return null;
  if (data.rfq_blocked) {
    return (
      <Notice tone="error">
        أوقف فريق Packly وصول الطلبات الجديدة لمصنعك. الأوردرات الحالية مستمرة.
        {data.rfq_block_reason && <span className="block whitespace-pre-wrap break-words">السبب: {data.rfq_block_reason}</span>}
      </Notice>
    );
  }
  if (data.state === "ended") {
    return <Notice tone="error">انتهى اشتراك مصنعك، فتوقفت الطلبات الجديدة. الأوردرات الحالية مستمرة. جدّد الاشتراك لتستقبل طلبات جديدة.</Notice>;
  }
  if (data.state === "ending" && data.ends_at) {
    return <Notice tone="warning">اشتراك مصنعك ينتهي في {formatDay(data.ends_at)}. جدّده حتى لا تتوقف الطلبات الجديدة.</Notice>;
  }
  return null;
}

export function SubscriptionCard({ orgId, name }: { orgId: string; name: string }) {
  const subscription = useSubscription(orgId);
  if (subscription.isPending) return <LoadingCard label="جارٍ تحميل الاشتراك" />;
  if (subscription.isError) return <LoadError error={subscription.error} onRetry={() => void subscription.refetch()} />;
  const data = subscription.data;
  const state = STATE[data.state];
  return (
    <Card className="flex h-full flex-col gap-4 p-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id="card-subscription" className="text-title font-bold">
          الاشتراك
        </h2>
        <Badge tone={state.tone}>{state.text}</Badge>
      </div>
      <p className="text-body text-on-surface-variant">
        {data.ends_at
          ? `${data.state === "ended" ? "انتهى في" : "ساري حتى"} ${formatDay(data.ends_at)}`
          : "لا يوجد اشتراك مسجّل لمصنعك."}
      </p>
      <dl aria-label="أسعار الاشتراك" className="grid grid-cols-3 gap-2">
        {PLANS.map((p) => (
          <div key={p.period} className="flex flex-col gap-0.5 rounded-control bg-surface-low px-3 py-2.5">
            <dt className="text-body-sm text-on-surface-variant">{p.label}</dt>
            <dd className="text-label font-semibold tabular-nums">{money(p.price)}</dd>
          </div>
        ))}
      </dl>
      <a
        href={whatsappUrl(`أهلًا، عايز ${data.ends_at ? "أجدد" : "أفعّل"} اشتراك مصنع ${name} على Packly`)}
        target="_blank"
        rel="noopener noreferrer"
        className={buttonClass("secondary") + " self-start"}
      >
        {data.ends_at ? "تجديد الاشتراك على واتساب" : "الاشتراك على واتساب"}
      </a>
    </Card>
  );
}

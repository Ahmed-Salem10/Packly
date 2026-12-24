import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router";
import type { AccountControls, SubscriptionPeriod } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { useCachedMe } from "../../app/useMe";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { TextAreaField } from "../../components/forms";
import { Badge, Button, Card, Notice, RadioCard, TextField } from "../../components/ui";
import { controlsKey, useControls } from "../../features/accounts/queries";
import { formatDay, money, periodLabel, PLANS, STATE } from "../../features/accounts/subscription";
import { ADMIN_KEY, adminOrgKey } from "../../features/admin/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";

type Props = { orgId: string; name: string; type: string };

const BLOCKER: Record<AccountControls["delete_blockers"][number], string> = {
  rfqs: "طلبات تسعير",
  invitations: "دعوات أو عروض أسعار",
  files: "ملفات مرفوعة",
  verification: "سجل توثيق",
  payments: "اشتراكات مدفوعة",
};

/** Suspend, block RFQs, subscriptions and delete, on a tenant's staff page. */
export function AccountControlsPanel({ orgId, name, type }: Props) {
  const controls = useControls(orgId);
  const role = useCachedMe()?.staff?.role ?? "viewer";
  if (controls.isPending) return <LoadingCard label="جارٍ تحميل حالة الحساب" />;
  if (controls.isError) return <LoadError error={controls.error} onRetry={() => void controls.refetch()} />;
  const data = controls.data;
  return (
    <>
      {type === "factory" && <Subscription orgId={orgId} data={data} canWrite={role !== "viewer"} />}
      <Card className="flex flex-col gap-5 p-6">
        <h2 className="text-title font-bold">التحكم في الحساب</h2>
        <Control
          label="حالة الحساب"
          closed={data.suspended_at !== null}
          closedText="موقوف"
          openText="شغال"
          since={data.suspended_at}
          reason={data.suspension_reason}
          description="الإيقاف يقفل المنشأة على أعضائها ويخفيها من الطلبات الجديدة. لا يُحذف شيء، وتقدر ترجّعها في أي وقت."
          closeLabel="إيقاف الحساب"
          openLabel="إعادة تشغيل الحساب"
          dialog={`سيظهر السبب لأعضاء «${name}» بدل صفحاتهم، ويوصلهم إشعار وبريد.`}
          canWrite={role !== "viewer"}
          orgId={orgId}
          save={(reason) => api.accounts.setSuspension(orgId, reason)}
        />
        {type === "factory" && (
          <Control
            label="وصول الطلبات الجديدة"
            closed={data.rfq_blocked_at !== null}
            closedText="ممنوع"
            openText="مسموح"
            since={data.rfq_blocked_at}
            reason={data.rfq_block_reason}
            description="المنع يوقف الدعوات والاقتراحات الجديدة فقط. المصنع يفضل يدخل حسابه ويكمّل الشغل الحالي."
            closeLabel="منع الطلبات"
            openLabel="السماح بالطلبات"
            dialog={`سيظهر السبب لأعضاء «${name}» في لوحة المصنع، ويوصلهم إشعار وبريد.`}
            canWrite={role !== "viewer"}
            orgId={orgId}
            save={(reason) => api.accounts.setRfqBlock(orgId, reason)}
          />
        )}
        {role === "owner" && <Delete orgId={orgId} name={name} blockers={data.delete_blockers} />}
      </Card>
    </>
  );
}

/** Keep the server's answer, and refresh the events and the directory. */
function useSaved(orgId: string) {
  const queryClient = useQueryClient();
  return async (data: AccountControls) => {
    queryClient.setQueryData(controlsKey(orgId), data);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: [...adminOrgKey(orgId), "events"] }),
      queryClient.invalidateQueries({ queryKey: [...ADMIN_KEY, "organizations"] }),
    ]);
  };
}

function Control({
  label,
  closed,
  closedText,
  openText,
  since,
  reason,
  description,
  closeLabel,
  openLabel,
  dialog,
  canWrite,
  orgId,
  save,
}: {
  label: string;
  closed: boolean;
  closedText: string;
  openText: string;
  since: string | null;
  reason: string | null;
  description: string;
  closeLabel: string;
  openLabel: string;
  dialog: string;
  canWrite: boolean;
  orgId: string;
  save: (reason: string | null) => Promise<AccountControls>;
}) {
  const saved = useSaved(orgId);
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setPending(true);
    setError(null);
    try {
      await saved(await save(closed ? null : text.trim()));
      setOpen(false);
      setText("");
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <section aria-label={label} className="flex flex-col gap-3 border-t border-outline-variant pt-5 first-of-type:border-t-0 first-of-type:pt-0">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-label font-bold">{label}</h3>
        <Badge tone={closed ? "error" : "success"}>{closed ? closedText : openText}</Badge>
        {since && <span className="text-body-sm text-on-surface-variant">منذ {formatDay(since)}</span>}
      </div>
      {reason && <p className="text-body-sm whitespace-pre-wrap break-words">السبب: {reason}</p>}
      <p className="text-body-sm text-on-surface-variant">{description}</p>
      {canWrite && (
        <Button variant={closed ? "secondary" : "danger"} className="self-start" onClick={() => { setOpen(true); }}>
          {closed ? openLabel : closeLabel}
        </Button>
      )}
      <ConfirmDialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setError(null);
        }}
        title={closed ? openLabel : closeLabel}
        description={closed ? "سيصل إشعار وبريد لأعضاء المنشأة." : dialog}
        confirmLabel={closed ? openLabel : closeLabel}
        tone={closed ? "primary" : "danger"}
        pending={pending}
        error={error}
        confirmDisabled={!closed && text.trim() === ""}
        onConfirm={() => void run()}
      >
        {!closed && (
          <TextAreaField label="السبب" value={text} maxLength={500} rows={3} onChange={(e) => { setText(e.target.value); }} />
        )}
      </ConfirmDialog>
    </section>
  );
}

function Subscription({ orgId, data, canWrite }: { orgId: string; data: AccountControls; canWrite: boolean }) {
  const state = STATE[data.subscription_state];
  const last = data.subscriptions
    .filter((s) => s.cancelled_at === null)
    .reduce<string | null>((id, s, _, all) => (all.every((o) => o.ends_at <= s.ends_at) ? s.id : id), null);
  return (
    <Card className="flex flex-col gap-4 p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-title font-bold">الاشتراك</h2>
        <Badge tone={state.tone}>{state.text}</Badge>
        {data.subscription_ends_at && (
          <span className="text-body-sm text-on-surface-variant">
            {data.subscription_state === "ended" ? "انتهى في" : "حتى"} {formatDay(data.subscription_ends_at)}
          </span>
        )}
      </div>
      <p className="text-body-sm text-on-surface-variant">
        {data.subscription_state === "none"
          ? "المصنع يستقبل الطلبات من غير اشتراك. أول ما تسجّل له فترة، استقباله للطلبات الجديدة يبقى مرتبط بها."
          : "بعد نهاية الفترة تقف الطلبات الجديدة فقط، ويكمّل المصنع شغله الحالي. يوصله تنبيه قبلها بأسبوع وقبلها بيوم."}
      </p>
      {canWrite && <Activate orgId={orgId} data={data} />}
      {data.subscriptions.length > 0 && (
        <ul aria-label="سجل الاشتراكات" className="divide-y divide-outline-variant border-t border-outline-variant">
          {data.subscriptions.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-3">
              <span className="text-label font-semibold">
                {periodLabel(s.period)} · {money(s.amount_egp)}
              </span>
              <span className="flex-1 text-body-sm text-on-surface-variant">
                من {formatDay(s.starts_at)} إلى {formatDay(s.ends_at)}
                {s.note && <span className="block break-words">{s.note}</span>}
              </span>
              {s.cancelled_at !== null ? (
                <Badge>ملغاة</Badge>
              ) : (
                canWrite && s.id === last && <CancelPeriod orgId={orgId} id={s.id} />
              )}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Activate({ orgId, data }: { orgId: string; data: AccountControls }) {
  const saved = useSaved(orgId);
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [period, setPeriod] = useState<SubscriptionPeriod>("month");
  const [amount, setAmount] = useState(String(PLANS[0]?.price ?? ""));
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const valid = /^\d{1,7}$/.test(amount) && Number(amount) <= 1_000_000;
  const renew = data.subscription_state === "active" || data.subscription_state === "ending";
  const run = async () => {
    setPending(true);
    setError(null);
    try {
      await saved(
        await api.accounts.activate(orgId, {
          period,
          amount_egp: Number(amount),
          note: note.trim() === "" ? null : note.trim(),
          current_ends_at: data.subscription_ends_at,
        }),
      );
      setOpen(false);
      setNote("");
    } catch (e) {
      setError(messageFor(e));
      if (e instanceof ApiError && e.code === "subscription_changed") {
        await queryClient.invalidateQueries({ queryKey: controlsKey(orgId) });
      }
    } finally {
      setPending(false);
    }
  };
  const label = renew ? "إضافة فترة" : "تفعيل اشتراك";
  return (
    <>
      <Button className="self-start" onClick={() => { setOpen(true); }}>
        {label}
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={(next) => {
          setOpen(next);
          if (!next) setError(null);
        }}
        title={label}
        description={
          renew && data.subscription_ends_at
            ? `الفترة الجديدة تبدأ بعد نهاية الحالية (${formatDay(data.subscription_ends_at)}).`
            : "الفترة تبدأ من دلوقتي. سجّلها بعد ما توصلك الفلوس."
        }
        confirmLabel={label}
        tone="primary"
        pending={pending}
        error={error}
        confirmDisabled={!valid}
        onConfirm={() => void run()}
      >
        <fieldset className="flex flex-col gap-2">
          <legend className="pb-1.5 text-label font-semibold">المدة</legend>
          <div className="grid gap-2 sm:grid-cols-3">
            {PLANS.map((p) => (
              <RadioCard
                key={p.period}
                name="period"
                title={p.label}
                description={money(p.price)}
                checked={period === p.period}
                onChange={() => {
                  setPeriod(p.period);
                  setAmount(String(p.price));
                }}
              />
            ))}
          </div>
        </fieldset>
        <TextField
          label="المبلغ المدفوع (جنيه)"
          hint="غيّره لو في سعر خاص. اكتب 0 لفترة مجانية."
          inputMode="numeric"
          value={amount}
          error={valid ? undefined : "اكتب رقم صحيح من غير كسور."}
          onChange={(e) => { setAmount(e.target.value.trim()); }}
        />
        <TextField
          label="ملاحظة لفريق Packly (اختياري)"
          hint="مثلًا رقم التحويل. لا تظهر للمصنع."
          maxLength={200}
          value={note}
          onChange={(e) => { setNote(e.target.value); }}
        />
      </ConfirmDialog>
    </>
  );
}

function CancelPeriod({ orgId, id }: { orgId: string; id: string }) {
  const saved = useSaved(orgId);
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async () => {
    setPending(true);
    setError(null);
    try {
      await saved(await api.accounts.cancelSubscription(orgId, id));
      setOpen(false);
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <>
      <Button variant="ghost" onClick={() => { setOpen(true); }}>
        إلغاء الفترة
      </Button>
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title="إلغاء الفترة"
        description="استخدمه لو الفترة اتسجلت بالغلط. تفضل ظاهرة في السجل كملغاة، ويرجع تاريخ النهاية للي قبلها."
        confirmLabel="إلغاء الفترة"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        onConfirm={() => void run()}
      />
    </>
  );
}

function Delete({ orgId, name, blockers }: { orgId: string; name: string; blockers: AccountControls["delete_blockers"] }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);
  const [test, setTest] = useState(false);
  const [typed, setTyped] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Files alone do not make an account real; anything else does.
  const kept = blockers.filter((b) => b !== "files");
  const ask = (testAccount: boolean) => {
    setTest(testAccount);
    setTyped("");
    setError(null);
    setOpen(true);
  };
  const run = async () => {
    setPending(true);
    setError(null);
    try {
      await api.accounts.deleteOrganization(orgId, test);
      await queryClient.invalidateQueries({ queryKey: [...ADMIN_KEY, "organizations"] });
      void navigate("/admin/organizations", { replace: true });
    } catch (e) {
      setError(messageFor(e));
      setPending(false);
    }
  };
  return (
    <section aria-label="الحذف النهائي" className="flex flex-col gap-3 border-t border-outline-variant pt-5">
      <h3 className="text-label font-bold">الحذف النهائي</h3>
      {blockers.length > 0 ? (
        <p className="text-body-sm text-on-surface-variant">
          غير متاح لأن على المنشأة: {blockers.map((b) => BLOCKER[b]).join("، ")}.{kept.length > 0 && " استخدم الإيقاف بدلًا منه."}
        </p>
      ) : (
        <>
          <p className="text-body-sm text-on-surface-variant">
            يحذف المنشأة وملفها نهائيًا. حسابات الأشخاص نفسها تفضل موجودة.
          </p>
          <Button variant="danger" className="self-start" onClick={() => { ask(false); }}>
            حذف المنشأة نهائيًا
          </Button>
        </>
      )}
      {kept.length === 0 && (
        <>
          <h4 className="pt-2 text-label font-bold">حساب تجريبي؟</h4>
          <p className="text-body-sm text-on-surface-variant">
            يمسح المنشأة وملفاتها وتصميماتها، وحسابات أعضائها اللي مالهمش منشأة تانية.
          </p>
          <Button variant="danger" className="self-start" onClick={() => { ask(true); }}>
            مسح الحساب التجريبي
          </Button>
        </>
      )}
      <ConfirmDialog
        open={open}
        onOpenChange={setOpen}
        title={test ? "مسح الحساب التجريبي" : "حذف المنشأة نهائيًا"}
        description={
          test
            ? "هتتمسح المنشأة وملفاتها وتصميماتها، وإيميلات أعضائها اللي مالهمش منشأة تانية. لا يمكن التراجع. اكتب اسم المنشأة للتأكيد."
            : "لا يمكن التراجع عن الحذف. اكتب اسم المنشأة للتأكيد."
        }
        confirmLabel={test ? "مسح نهائي" : "حذف نهائي"}
        pending={pending}
        error={error}
        confirmDisabled={typed.trim() !== name}
        onConfirm={() => void run()}
      >
        <Notice tone="warning">{name}</Notice>
        <TextField label="اسم المنشأة" value={typed} onChange={(e) => { setTyped(e.target.value); }} />
      </ConfirmDialog>
    </section>
  );
}

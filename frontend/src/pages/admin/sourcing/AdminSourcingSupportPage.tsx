import { useState } from "react";
import type { SyntheticEvent } from "react";
import type { StaffOrder, StaffQuotation, StaffRfq, SupportReason } from "../../../api/http";
import { api } from "../../../api/http";
import { Badge, Button, Card, Notice } from "../../../components/ui";
import { formatCairo } from "../../../features/cairoTime";
import { saveBlob } from "../../../features/files/ProtectedImage";
import { ORDER_STATUS, reasonLabel } from "../../../features/orders/labels";
import { formatMoney } from "../../../features/quotations/money";
import { INVITATION_STATUS, QUOTATION_STATUS, RFQ_STATUS } from "../../../features/rfq/labels";
import { messageFor } from "../../../lib/messages";
import { StaffOnly } from "../StaffOnly";

const SELECT =
  "h-11 w-full rounded-control border border-outline bg-surface-lowest px-3 text-field hover:border-outline-strong focus:border-primary focus:outline-2 focus:outline-primary/25";

export const SUPPORT_REASONS: { value: SupportReason; label: string }[] = [
  { value: "customer_request", label: "طلب من العميل" },
  { value: "incident", label: "متابعة عطل أو حادثة" },
  { value: "abuse_review", label: "مراجعة إساءة استخدام" },
  { value: "other", label: "سبب آخر" },
];

type View =
  | { kind: "none" }
  | { kind: "rfq"; data: StaffRfq }
  | { kind: "quotation"; data: StaffQuotation }
  | { kind: "order"; data: StaffOrder };

/**
 * `/admin/sourcing` (Step 5.5, PD5-14, PD5-56): audited, read-only support
 * reads. Every read names a reason and is recorded by the server before any
 * data is returned, so reads run only on an explicit click: nothing here is
 * cached, refetched on focus or prefetched.
 */
export function AdminSourcingSupportPage() {
  return (
    <StaffOnly>
      <Support />
    </StaffOnly>
  );
}

function Support() {
  const [reason, setReason] = useState<SupportReason | "">("");
  const [by, setBy] = useState<"rfq" | "order">("rfq");
  const [number, setNumber] = useState("");
  const [view, setView] = useState<View>({ kind: "none" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [empty, setEmpty] = useState(false);

  async function read(load: (r: SupportReason) => Promise<View>) {
    if (reason === "") {
      setError("اختر سبب الاطلاع قبل عرض البيانات.");
      return;
    }
    setBusy(true);
    setError(null);
    setEmpty(false);
    try {
      setView(await load(reason));
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setBusy(false);
    }
  }

  function search(e: SyntheticEvent) {
    e.preventDefault();
    const value = Number(number);
    if (!Number.isInteger(value) || value < 1) {
      setError("أدخل رقماً صحيحاً.");
      return;
    }
    void read(async (r) => {
      const found = await api.staffSourcing.search(r, by === "rfq" ? { rfq_number: value } : { order_number: value });
      if (found.rfq_id) return { kind: "rfq", data: await api.staffSourcing.rfq(r, found.rfq_id) };
      if (found.order_id) return { kind: "order", data: await api.staffSourcing.order(r, found.order_id) };
      setEmpty(true);
      return { kind: "none" };
    });
  }

  async function download(rfqId: string, fileId: string, filename: string) {
    if (reason === "") {
      setError("اختر سبب الاطلاع قبل عرض البيانات.");
      return;
    }
    try {
      saveBlob(await api.staffSourcing.file(reason, rfqId, fileId), filename);
    } catch (e) {
      setError(messageFor(e));
    }
  }

  const open = {
    rfq: (id: string) => void read(async (r) => ({ kind: "rfq", data: await api.staffSourcing.rfq(r, id) })),
    order: (id: string) => void read(async (r) => ({ kind: "order", data: await api.staffSourcing.order(r, id) })),
    quotation: (rfqId: string, id: string) =>
      void read(async (r) => ({ kind: "quotation", data: await api.staffSourcing.quotation(r, rfqId, id) })),
  };

  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">دعم طلبات التسعير والأوامر</h1>
        <p className="text-body text-on-surface-variant">
          اطلاع للقراءة فقط. تُسجَّل كل قراءة في سجل التدقيق مع السبب المختار، ولا يُبلَّغ العميل بها.
        </p>
      </div>
      <Card className="p-5">
        <form noValidate className="grid gap-4 sm:grid-cols-[1fr_1fr_1fr_auto] sm:items-end" onSubmit={search} aria-label="بحث الدعم">
          <div className="flex flex-col gap-1.5">
            <label htmlFor="support-reason" className="text-label font-semibold">
              سبب الاطلاع
            </label>
            <select
              id="support-reason"
              className={SELECT}
              value={reason}
              required
              onChange={(e) => { setReason(e.target.value as SupportReason | ""); }}
            >
              <option value="">اختر السبب</option>
              {SUPPORT_REASONS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.label}
                </option>
              ))}
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="support-by" className="text-label font-semibold">
              البحث برقم
            </label>
            <select id="support-by" className={SELECT} value={by} onChange={(e) => { setBy(e.target.value as "rfq" | "order"); }}>
              <option value="rfq">طلب تسعير</option>
              <option value="order">أمر شراء</option>
            </select>
          </div>
          <div className="flex flex-col gap-1.5">
            <label htmlFor="support-number" className="text-label font-semibold">
              الرقم
            </label>
            <input
              id="support-number"
              inputMode="numeric"
              dir="ltr"
              className={SELECT}
              value={number}
              onChange={(e) => { setNumber(e.target.value.trim()); }}
            />
          </div>
          <Button type="submit" loading={busy}>
            بحث
          </Button>
        </form>
      </Card>
      {error && <Notice tone="error">{error}</Notice>}
      {empty && <Notice tone="info">لا يوجد طلب أو أمر بهذا الرقم. المسودات لا تظهر هنا.</Notice>}
      {view.kind === "rfq" && <RfqView rfq={view.data} open={open} download={download} />}
      {view.kind === "quotation" && <QuotationView q={view.data} open={open} download={download} />}
      {view.kind === "order" && <OrderView order={view.data} open={open} download={download} />}
    </div>
  );
}

interface Nav {
  open: {
    rfq: (id: string) => void;
    order: (id: string) => void;
    quotation: (rfqId: string, id: string) => void;
  };
  download: (rfqId: string, fileId: string, filename: string) => Promise<void>;
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-body-sm text-on-surface-variant">{label}</dt>
      <dd className="text-body">{children}</dd>
    </div>
  );
}

function Files({ rfqId, files, download }: { rfqId: string; files: { file_id: string; filename: string }[] } & Pick<Nav, "download">) {
  if (files.length === 0) return null;
  return (
    <ul className="flex flex-wrap gap-2" aria-label="الملفات">
      {files.map((f) => (
        <li key={f.file_id}>
          <Button variant="secondary" className="h-9" onClick={() => void download(rfqId, f.file_id, f.filename)}>
            {`تنزيل ${f.filename}`}
          </Button>
        </li>
      ))}
    </ul>
  );
}

function RfqView({ rfq, open, download }: { rfq: StaffRfq } & Nav) {
  const status = RFQ_STATUS[rfq.effective_status];
  return (
    <Card className="flex flex-col gap-5 p-6">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-title font-bold">{`طلب تسعير رقم ${String(rfq.number)}: ${rfq.title}`}</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
      </div>
      <dl className="grid gap-4 sm:grid-cols-3">
        <Row label="المشتري">{rfq.buyer.name}</Row>
        <Row label="آخر موعد للعروض">{formatCairo(rfq.quote_deadline)}</Row>
        <Row label="عدد البنود">{rfq.items.length}</Row>
      </dl>
      <Files rfqId={rfq.id} files={rfq.attachments} download={download} />
      <section className="flex flex-col gap-2" aria-label="الدعوات">
        <h3 id="support-invitations" className="text-label font-semibold">
          الدعوات
        </h3>
        {rfq.invitations.length === 0 ? (
          <p className="text-body text-on-surface-variant">لا توجد دعوات.</p>
        ) : (
          <ul className="divide-y divide-outline-variant rounded-control border border-outline-variant" aria-label="الدعوات">
            {rfq.invitations.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <span className="flex-1 text-label font-semibold">{i.factory.name}</span>
                <Badge tone={INVITATION_STATUS[i.effective_status]?.tone ?? "neutral"}>
                  {INVITATION_STATUS[i.effective_status]?.label ?? i.effective_status}
                </Badge>
                {i.quotation ? (
                  <Button variant="secondary" className="h-9" onClick={() => {
                      if (i.quotation) open.quotation(rfq.id, i.quotation.id);
                    }}>
                    {`${QUOTATION_STATUS[i.quotation.status]?.label ?? i.quotation.status}: عرض`}
                  </Button>
                ) : (
                  <span className="text-body-sm text-on-surface-variant">بلا عرض مُرسل</span>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
      {rfq.orders.length > 0 && (
        <section className="flex flex-col gap-2" aria-label="أوامر الشراء">
          <h3 id="support-orders" className="text-label font-semibold">
            أوامر الشراء
          </h3>
          <ul className="flex flex-wrap gap-2">
            {rfq.orders.map((o) => (
              <li key={o.id}>
                <Button variant="secondary" className="h-9" onClick={() => { open.order(o.id); }}>
                  {`أمر رقم ${String(o.number)} (${ORDER_STATUS[o.status].label})`}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Card>
  );
}

function QuotationView({ q, open, download }: { q: StaffQuotation } & Nav) {
  const revisions = [...(q.current_revision ? [q.current_revision] : []), ...q.history];
  return (
    <Card className="flex flex-col gap-5 p-6">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-title font-bold">{`عرض ${q.factory.name}`}</h2>
        <Badge tone={QUOTATION_STATUS[q.status]?.tone ?? "neutral"}>{QUOTATION_STATUS[q.status]?.label ?? q.status}</Badge>
        <Button variant="ghost" className="h-9" onClick={() => { open.rfq(q.rfq_id); }}>
          العودة إلى طلب التسعير
        </Button>
      </div>
      <ul className="flex flex-col gap-3" aria-label="مراجعات العرض">
        {revisions.map((r) => (
          <li key={r.id} className="flex flex-col gap-2 rounded-control border border-outline-variant p-4">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-label font-semibold">{`المراجعة ${String(r.revision_no)}`}</span>
              <Badge tone={r.offer_state === "current" ? "success" : "neutral"}>
                {{ current: "الحالية", superseded: "سابقة", withdrawn: "مسحوبة", draft: "مسودة" }[r.offer_state]}
              </Badge>
              <span className="text-body-sm text-on-surface-variant">{formatCairo(r.submitted_at)}</span>
            </div>
            <p className="text-body">{`الإجمالي: ${formatMoney(r.total)}`}</p>
            <Files rfqId={q.rfq_id} files={r.attachments} download={download} />
          </li>
        ))}
      </ul>
    </Card>
  );
}

function OrderView({ order, open, download }: { order: StaffOrder } & Nav) {
  const status = ORDER_STATUS[order.status];
  return (
    <Card className="flex flex-col gap-5 p-6">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-title font-bold">{`أمر شراء رقم ${String(order.number)}`}</h2>
        <Badge tone={status.tone}>{status.label}</Badge>
        {order.rfq_id && (
          <Button variant="ghost" className="h-9" onClick={() => {
              if (order.rfq_id) open.rfq(order.rfq_id);
            }}>
            {`طلب التسعير رقم ${String(order.rfq_number)}`}
          </Button>
        )}
      </div>
      <dl className="grid gap-4 sm:grid-cols-3">
        <Row label="المشتري">{order.buyer_name}</Row>
        <Row label="المصنع">{order.factory_name}</Row>
        <Row label="الإجمالي">{formatMoney(order.total)}</Row>
      </dl>
      {order.rfq_id && <Files rfqId={order.rfq_id} files={order.documents} download={download} />}
      <section className="flex flex-col gap-2" aria-label="سجل الأمر">
        <h3 id="support-events" className="text-label font-semibold">
          سجل الأمر
        </h3>
        <ol className="flex flex-col gap-2" aria-label="سجل الأمر">
          {order.events.map((e) => (
            <li key={e.seq} className="text-body">
              {`${formatCairo(e.at)} · ${e.actor_side === "buyer" ? "المشتري" : e.actor_side === "factory" ? "المصنع" : "النظام"}: ${ORDER_STATUS[e.to_status].label}`}
              {e.reason ? ` · ${reasonLabel(e.reason) ?? e.reason}` : ""}
            </li>
          ))}
        </ol>
      </section>
    </Card>
  );
}

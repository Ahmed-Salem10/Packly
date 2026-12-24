import type { QuotationRevision, Rfq } from "../../api/http";
import { FileDownload } from "../../components/FileCard";
import { Badge, Card } from "../../components/ui";
import { formatCairo } from "../cairoTime";
import {
  CHARGE_KINDS,
  DELIVERY_METHODS,
  labelOf,
  PAYMENT_TERMS,
  unitLabel,
  VAT_TREATMENTS,
} from "../rfq/labels";
import { formatMoney, formatUnitPrice } from "./money";

const OFFER_STATE: Record<string, { label: string; tone: "success" | "neutral" | "warning" }> = {
  current: { label: "العرض الحالي", tone: "success" },
  // Product spec section 7 wording (FR-AWD-08).
  superseded: { label: "سابقة — ليست العرض الحالي", tone: "neutral" },
  withdrawn: { label: "مسحوب — ليس عرضاً سارياً", tone: "warning" },
  draft: { label: "مسودة", tone: "neutral" },
};

/**
 * One revision as stored: every amount comes from the server. Items the
 * revision does not quote are listed as "not quoted", never as zero
 * (PD5-20). Free text renders as text (F-07).
 */
export function RevisionView({
  revision,
  rfq,
  onDownload,
}: {
  revision: QuotationRevision;
  rfq: Rfq;
  onDownload?: (fileId: string, filename: string) => void;
}) {
  const state = OFFER_STATE[revision.offer_state] ?? OFFER_STATE.draft;
  const missing = rfq.items.filter((i) => revision.not_quoted.includes(i.id));
  const payment = [
    labelOf(PAYMENT_TERMS, revision.payment_terms),
    revision.deposit_percent ? `مقدم ${revision.deposit_percent}٪` : null,
    revision.net_days ? `${String(revision.net_days)} يوماً` : null,
    revision.payment_note,
  ]
    .filter(Boolean)
    .join(" — ");
  return (
    <Card className="flex flex-col gap-4 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-title font-semibold">المراجعة {revision.revision_no}</h3>
        {state && <Badge tone={state.tone}>{state.label}</Badge>}
        {revision.expired && <Badge tone="warning">انتهت صلاحيته</Badge>}
        {revision.submitted_at && (
          <span className="text-body-sm text-on-surface-variant">
            أُرسلت {formatCairo(revision.submitted_at)}
          </span>
        )}
      </div>

      <div className="overflow-x-auto">
        <table className="w-full text-body">
          <caption className="sr-only">أسعار البنود</caption>
          <thead>
            <tr className="text-label">
              <th scope="col" className="p-2 text-start">البند</th>
              <th scope="col" className="p-2 text-start">الكمية المعروضة</th>
              <th scope="col" className="p-2 text-start">سعر الوحدة</th>
              <th scope="col" className="p-2 text-start">الإجمالي</th>
              <th scope="col" className="p-2 text-start">مدة التنفيذ</th>
            </tr>
          </thead>
          <tbody>
            {revision.lines.map((line) => (
              <tr key={line.rfq_item_id} className="border-t border-outline-variant align-top">
                <td className="p-2">
                  {line.position}. {line.name}
                  {line.deviates && (
                    <span className="block text-body-sm text-on-surface-variant">
                      اختلاف عن المطلوب ({line.requested_quantity} {unitLabel(line.requested_unit)}):{" "}
                      {line.deviation_note}
                    </span>
                  )}
                  {line.notes && (
                    <span className="block whitespace-pre-line text-body-sm text-on-surface-variant">
                      {line.notes}
                    </span>
                  )}
                </td>
                <td className="p-2">
                  {line.offered_quantity} {unitLabel(line.unit)}
                  {line.moq && (
                    <span className="block text-body-sm text-on-surface-variant">
                      الحد الأدنى {line.moq}
                    </span>
                  )}
                </td>
                <td className="p-2">{formatUnitPrice(line.unit_price)}</td>
                <td className="p-2">{formatMoney(line.line_total)}</td>
                <td className="p-2">{line.lead_days} يوماً</td>
              </tr>
            ))}
            {missing.map((item) => (
              <tr key={item.id} className="border-t border-outline-variant text-on-surface-variant">
                <td className="p-2">
                  {item.position}. {item.name}
                </td>
                <td className="p-2" colSpan={4}>
                  غير مُسعَّر
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {revision.charges.length > 0 && (
        <ul className="flex flex-col gap-1 text-body" aria-label="رسوم إضافية">
          {revision.charges.map((c) => (
            <li key={c.position}>
              {labelOf(CHARGE_KINDS, c.kind)}
              {c.description ? ` (${c.description})` : ""}: {formatMoney(c.amount)}
            </li>
          ))}
        </ul>
      )}

      <dl className="grid gap-2 text-body md:grid-cols-2">
        <Row label="إجمالي البنود" value={formatMoney(revision.items_subtotal)} />
        <Row label="الرسوم الإضافية" value={formatMoney(revision.charges_total)} />
        <Row label="الإجمالي قبل الضريبة" value={formatMoney(revision.total_excluding_vat)} />
        <Row
          label={`ضريبة القيمة المضافة (${labelOf(VAT_TREATMENTS, revision.vat_treatment)}، ${revision.tax_rate_percent}٪)`}
          value={formatMoney(revision.tax_amount)}
        />
        <Row label="الإجمالي" value={formatMoney(revision.total)} strong />
        <Row label="صالح حتى" value={revision.valid_until} />
        <Row label="شروط الدفع" value={payment} />
        <Row
          label="التسليم"
          value={`${labelOf(DELIVERY_METHODS, revision.delivery_method)} خلال ${String(revision.delivery_days)} يوماً`}
        />
      </dl>
      {revision.commercial_notes && (
        <p className="whitespace-pre-line text-body">{revision.commercial_notes}</p>
      )}
      {revision.attachments.length > 0 && onDownload && (
        <ul className="grid gap-2 md:grid-cols-2">
          {revision.attachments.map((a) => (
            <li key={a.file_id}>
              <FileDownload
                filename={a.filename}
                size={a.size_bytes}
                onDownload={() => {
                  onDownload(a.file_id, a.filename);
                }}
              />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function Row({ label, value, strong = false }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="flex justify-between gap-3 border-b border-outline-variant py-1">
      <dt className="text-on-surface-variant">{label}</dt>
      <dd className={strong ? "font-bold" : undefined}>{value}</dd>
    </div>
  );
}

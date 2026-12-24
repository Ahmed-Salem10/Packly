import type { SyntheticEvent } from "react";
import { useState } from "react";
import type {
  FactoryQuotation,
  QuotationChargeWrite,
  QuotationDraftWrite,
  QuotationRevision,
  Rfq,
} from "../../api/http";
import { api } from "../../api/http";
import { FileDropzone } from "../../components/FileDropzone";
import { DateField, cairoToday } from "../../components/DateField";
import { SelectField, TextAreaField } from "../../components/forms";
import { Button, Card, Notice, TextField } from "../../components/ui";
import { messageFor } from "../../lib/messages";
import {
  CHARGE_KINDS,
  DELIVERY_METHODS,
  PAYMENT_TERMS,
  unitLabel,
  UNITS,
  VAT_TREATMENTS,
} from "../rfq/labels";
import { formatMoney, previewLineTotal, previewSum } from "./money";

interface LineForm {
  quoted: boolean;
  offered_quantity: string;
  unit: string;
  unit_price: string;
  moq: string;
  lead_days: string;
  deviation_note: string;
  notes: string;
}

interface ChargeForm {
  kind: QuotationChargeWrite["kind"];
  description: string;
  amount: string;
}

export interface QuotationForm {
  valid_until: string;
  payment_terms: QuotationDraftWrite["payment_terms"];
  deposit_percent: string;
  net_days: string;
  payment_note: string;
  delivery_method: QuotationDraftWrite["delivery_method"];
  delivery_days: string;
  /** Empty until the factory states it (PD5-42: never prefilled). */
  vat_treatment: QuotationDraftWrite["vat_treatment"] | "";
  tax_rate_percent: string;
  commercial_notes: string;
  lines: Record<string, LineForm>;
  charges: ChargeForm[];
  attachments: { file_id: string; filename: string }[];
}

/** The form for a new draft, or one loaded from an existing draft. */
export function initialForm(rfq: Rfq, draft: QuotationRevision | null): QuotationForm {
  const lines: Record<string, LineForm> = {};
  for (const item of rfq.items) {
    const line = draft?.lines.find((l) => l.rfq_item_id === item.id);
    lines[item.id] = line
      ? {
          quoted: true,
          offered_quantity: line.offered_quantity,
          unit: line.unit,
          unit_price: line.unit_price,
          moq: line.moq ?? "",
          lead_days: String(line.lead_days),
          deviation_note: line.deviation_note ?? "",
          notes: line.notes ?? "",
        }
      : {
          quoted: draft === null,
          offered_quantity: item.quantity,
          unit: item.unit,
          unit_price: "",
          moq: "",
          lead_days: "",
          deviation_note: "",
          notes: "",
        };
  }
  return {
    valid_until: draft?.valid_until ?? "",
    payment_terms: draft?.payment_terms ?? "advance",
    deposit_percent: draft?.deposit_percent ?? "",
    net_days: draft?.net_days ? String(draft.net_days) : "",
    payment_note: draft?.payment_note ?? "",
    delivery_method: draft?.delivery_method ?? "delivered",
    delivery_days: draft ? String(draft.delivery_days) : "",
    vat_treatment: draft?.vat_treatment ?? "",
    tax_rate_percent: draft?.tax_rate_percent ?? "",
    commercial_notes: draft?.commercial_notes ?? "",
    lines,
    charges: (draft?.charges ?? []).map((c) => ({
      kind: c.kind,
      description: c.description ?? "",
      amount: c.amount,
    })),
    attachments: (draft?.attachments ?? []).map((a) => ({ file_id: a.file_id, filename: a.filename })),
  };
}

/** Whether a line differs from the request and so needs a deviation note. */
export function lineDiffers(rfq: Rfq, itemId: string, line: LineForm): boolean {
  const item = rfq.items.find((i) => i.id === itemId);
  if (!item) return false;
  return Number(line.offered_quantity) !== Number(item.quantity) || line.unit !== item.unit;
}

/** Client checks before saving; the server checks everything again. */
export function validate(rfq: Rfq, form: QuotationForm): string | null {
  if (!form.valid_until) return "حدد تاريخ صلاحية العرض.";
  if (!form.vat_treatment) return "حدد معاملة ضريبة القيمة المضافة لأسعارك.";
  if (form.vat_treatment === "vat_added" && !(Number(form.tax_rate_percent) > 0))
    return "اكتب نسبة الضريبة.";
  if (!form.delivery_days) return "حدد مدة التسليم بالأيام.";
  for (const item of rfq.items) {
    const line = form.lines[item.id];
    if (!line?.quoted) continue;
    if (!line.unit_price || !line.lead_days)
      return `أكمل سعر الوحدة ومدة التنفيذ للبند ${String(item.position)} أو ألغِ تسعيره.`;
    if (lineDiffers(rfq, item.id, line) && !line.deviation_note.trim())
      return `البند ${String(item.position)} يختلف عن المطلوب: اكتب توضيحاً للاختلاف.`;
  }
  for (const c of form.charges) {
    if (!c.amount) return "اكتب مبلغ كل رسم إضافي.";
    if (c.kind === "other" && !c.description.trim()) return "اكتب وصفاً للرسم من نوع «أخرى».";
  }
  return null;
}

export function toWrite(rfq: Rfq, form: QuotationForm, version: number | null): QuotationDraftWrite {
  const opt = (s: string) => (s.trim() ? s.trim() : null);
  return {
    version,
    currency: rfq.currency,
    valid_until: form.valid_until,
    payment_terms: form.payment_terms,
    deposit_percent: form.payment_terms === "deposit_balance" ? opt(form.deposit_percent) : null,
    net_days: form.payment_terms === "net_days" && form.net_days ? Number(form.net_days) : null,
    payment_note: form.payment_terms === "other" ? opt(form.payment_note) : null,
    delivery_method: form.delivery_method,
    delivery_days: Number(form.delivery_days),
    vat_treatment: form.vat_treatment || "vat_added",
    tax_rate_percent: form.vat_treatment === "no_vat" ? "0" : form.tax_rate_percent,
    commercial_notes: form.commercial_notes.trim(),
    lines: rfq.items.flatMap((item) => {
      const line = form.lines[item.id];
      if (!line?.quoted) return [];
      const deviates = lineDiffers(rfq, item.id, line);
      return [
        {
          rfq_item_id: item.id,
          offered_quantity: line.offered_quantity,
          unit: line.unit as (typeof UNITS)[number]["value"],
          unit_price: line.unit_price,
          moq: opt(line.moq),
          lead_days: Number(line.lead_days),
          deviates,
          deviation_note: deviates ? opt(line.deviation_note) : null,
          notes: opt(line.notes),
        },
      ];
    }),
    charges: form.charges.map((c) => ({
      kind: c.kind,
      description: c.kind === "other" ? opt(c.description) : null,
      amount: c.amount,
    })),
    attachments: form.attachments.map((a) => ({ file_id: a.file_id })),
  };
}

/**
 * The draft editor (Q1, Q2): members and owners save; items may be left
 * unquoted; the totals shown while typing are a labelled preview, and the
 * saved draft below shows the server's totals.
 */
export function QuotationEditor({
  orgId,
  invitationId,
  rfq,
  quotation,
  onSaved,
  onCancel,
}: {
  orgId: string;
  invitationId: string;
  rfq: Rfq;
  quotation: FactoryQuotation | null;
  onSaved: (q: FactoryQuotation) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState(() => initialForm(rfq, quotation?.draft ?? null));
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);

  const setLine = (id: string, patch: Partial<LineForm>) => {
    setForm((f) => {
      const current = f.lines[id];
      if (!current) return f;
      return { ...f, lines: { ...f.lines, [id]: { ...current, ...patch } } };
    });
  };

  const lineTotals = rfq.items.flatMap((item) => {
    const line = form.lines[item.id];
    if (!line?.quoted) return [];
    const t = previewLineTotal(line.offered_quantity, line.unit_price);
    return t === null ? [] : [t];
  });
  const preview = previewSum([...lineTotals, ...form.charges.map((c) => c.amount || "0")]);

  const upload = async (files: File[]) => {
    setUploading(true);
    setFailure(null);
    try {
      for (const file of files) {
        const stored = await api.files.upload(orgId, file, "quotation");
        setForm((f) => ({
          ...f,
          attachments: [...f.attachments, { file_id: stored.id, filename: stored.filename }],
        }));
      }
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setUploading(false);
    }
  };

  const save = async (event: SyntheticEvent) => {
    event.preventDefault();
    if (saving) return;
    const problem = validate(rfq, form);
    if (problem) {
      setFailure(problem);
      return;
    }
    setSaving(true);
    setFailure(null);
    try {
      const saved = await api.rfqInvitations.saveDraft(
        orgId,
        invitationId,
        toWrite(rfq, form, quotation?.version ?? null),
      );
      onSaved(saved);
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={(e) => void save(e)} className="flex flex-col gap-4" aria-label="مسودة العرض">
      <Card className="flex flex-col gap-4 p-5">
        <h3 className="text-title font-semibold">أسعار البنود</h3>
        <p className="text-body-sm text-on-surface-variant">
          الأسعار بدون ضريبة القيمة المضافة. يمكنك ترك بنود دون تسعير؛ ستظهر للمشتري «غير مُسعَّرة».
        </p>
        {rfq.items.map((item) => {
          const line = form.lines[item.id];
          if (!line) return null;
          const differs = line.quoted && lineDiffers(rfq, item.id, line);
          return (
            <fieldset key={item.id} className="flex flex-col gap-3 rounded-card border border-outline-variant p-3">
              <legend className="px-1 font-semibold">
                البند {item.position}: {item.name} — المطلوب {item.quantity} {unitLabel(item.unit)}
              </legend>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={line.quoted}
                  onChange={(e) => {
                    setLine(item.id, { quoted: e.target.checked });
                  }}
                />
                تسعير هذا البند
              </label>
              {line.quoted && (
                <div className="grid gap-3 md:grid-cols-3">
                  <TextField
                    label="الكمية المعروضة"
                    inputMode="decimal"
                    value={line.offered_quantity}
                    onChange={(e) => {
                      setLine(item.id, { offered_quantity: e.target.value });
                    }}
                  />
                  <SelectField
                    label="الوحدة"
                    value={line.unit}
                    onChange={(e) => {
                      setLine(item.id, { unit: e.target.value });
                    }}
                  >
                    {UNITS.map((u) => (
                      <option key={u.value} value={u.value}>
                        {u.label}
                      </option>
                    ))}
                  </SelectField>
                  <TextField
                    label="سعر الوحدة (ج.م، بدون ضريبة)"
                    inputMode="decimal"
                    value={line.unit_price}
                    onChange={(e) => {
                      setLine(item.id, { unit_price: e.target.value });
                    }}
                  />
                  <TextField
                    label="الحد الأدنى للطلب (اختياري)"
                    inputMode="decimal"
                    value={line.moq}
                    onChange={(e) => {
                      setLine(item.id, { moq: e.target.value });
                    }}
                  />
                  <TextField
                    label="مدة التنفيذ (أيام)"
                    inputMode="numeric"
                    value={line.lead_days}
                    onChange={(e) => {
                      setLine(item.id, { lead_days: e.target.value });
                    }}
                  />
                  <p className="self-end text-body-sm text-on-surface-variant">
                    معاينة إجمالي البند:{" "}
                    {formatMoney(previewLineTotal(line.offered_quantity, line.unit_price))}
                  </p>
                  {differs && (
                    <div className="md:col-span-3">
                      <TextAreaField
                        label="توضيح الاختلاف عن المطلوب (مطلوب)"
                        maxLength={1000}
                        value={line.deviation_note}
                        onChange={(e) => {
                          setLine(item.id, { deviation_note: e.target.value });
                        }}
                      />
                    </div>
                  )}
                  <div className="md:col-span-3">
                    <TextAreaField
                      label="ملاحظات البند (اختيارية)"
                      maxLength={1000}
                      value={line.notes}
                      onChange={(e) => {
                        setLine(item.id, { notes: e.target.value });
                      }}
                    />
                  </div>
                </div>
              )}
            </fieldset>
          );
        })}
      </Card>

      <Card className="flex flex-col gap-4 p-5">
        <h3 className="text-title font-semibold">رسوم إضافية</h3>
        {form.charges.map((c, i) => (
          <div key={i} className="grid gap-3 md:grid-cols-4">
            <SelectField
              label={`نوع الرسم ${String(i + 1)}`}
              value={c.kind}
              onChange={(e) => {
                const kind = e.target.value as ChargeForm["kind"];
                setForm((f) => ({
                  ...f,
                  charges: f.charges.map((x, j) => (j === i ? { ...x, kind } : x)),
                }));
              }}
            >
              {CHARGE_KINDS.map((k) => (
                <option key={k.value} value={k.value}>
                  {k.label}
                </option>
              ))}
            </SelectField>
            {c.kind === "other" ? (
              <TextField
                label="الوصف"
                maxLength={200}
                value={c.description}
                onChange={(e) => {
                  const description = e.target.value;
                  setForm((f) => ({
                    ...f,
                    charges: f.charges.map((x, j) => (j === i ? { ...x, description } : x)),
                  }));
                }}
              />
            ) : (
              <span />
            )}
            <TextField
              label="المبلغ (ج.م، بدون ضريبة)"
              inputMode="decimal"
              value={c.amount}
              onChange={(e) => {
                const amount = e.target.value;
                setForm((f) => ({
                  ...f,
                  charges: f.charges.map((x, j) => (j === i ? { ...x, amount } : x)),
                }));
              }}
            />
            <Button
              variant="ghost"
              className="self-end"
              onClick={() => {
                setForm((f) => ({ ...f, charges: f.charges.filter((_, j) => j !== i) }));
              }}
            >
              حذف الرسم {i + 1}
            </Button>
          </div>
        ))}
        {form.charges.length < 10 && (
          <Button
            variant="secondary"
            className="self-start"
            onClick={() => {
              setForm((f) => ({ ...f, charges: [...f.charges, { kind: "tooling", description: "", amount: "" }] }));
            }}
          >
            إضافة رسم
          </Button>
        )}
      </Card>

      <Card className="flex flex-col gap-4 p-5">
        <h3 className="text-title font-semibold">الشروط</h3>
        <div className="grid gap-3 md:grid-cols-2">
          <DateField
            label="العرض صالح حتى"
            min={cairoToday()}
            value={form.valid_until}
            onChange={(valid_until) => {
              setForm({ ...form, valid_until });
            }}
          />
          <SelectField
            label="شروط الدفع"
            value={form.payment_terms}
            onChange={(e) => {
              setForm({ ...form, payment_terms: e.target.value as QuotationForm["payment_terms"] });
            }}
          >
            {PAYMENT_TERMS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </SelectField>
          {form.payment_terms === "deposit_balance" && (
            <TextField
              label="نسبة الدفعة المقدمة (٪)"
              inputMode="decimal"
              value={form.deposit_percent}
              onChange={(e) => {
                setForm({ ...form, deposit_percent: e.target.value });
              }}
            />
          )}
          {form.payment_terms === "net_days" && (
            <TextField
              label="عدد أيام السداد"
              inputMode="numeric"
              value={form.net_days}
              onChange={(e) => {
                setForm({ ...form, net_days: e.target.value });
              }}
            />
          )}
          {form.payment_terms === "other" && (
            <TextField
              label="شروط الدفع"
              maxLength={500}
              value={form.payment_note}
              onChange={(e) => {
                setForm({ ...form, payment_note: e.target.value });
              }}
            />
          )}
          <SelectField
            label="طريقة التسليم"
            value={form.delivery_method}
            onChange={(e) => {
              setForm({ ...form, delivery_method: e.target.value as QuotationForm["delivery_method"] });
            }}
          >
            {DELIVERY_METHODS.map((d) => (
              <option key={d.value} value={d.value}>
                {d.label}
              </option>
            ))}
          </SelectField>
          <TextField
            label="مدة التسليم (أيام)"
            inputMode="numeric"
            value={form.delivery_days}
            onChange={(e) => {
              setForm({ ...form, delivery_days: e.target.value });
            }}
          />
        </div>
        <fieldset className="flex flex-col gap-2">
          <legend className="font-semibold">ضريبة القيمة المضافة (حسب ما تقرره منشأتك)</legend>
          {VAT_TREATMENTS.map((v) => (
            <label key={v.value} className="flex items-center gap-2">
              <input
                type="radio"
                name="vat_treatment"
                value={v.value}
                checked={form.vat_treatment === v.value}
                onChange={() => {
                  setForm({ ...form, vat_treatment: v.value });
                }}
              />
              {v.label}
            </label>
          ))}
          {form.vat_treatment === "vat_added" && (
            <TextField
              label="نسبة الضريبة (٪)"
              inputMode="decimal"
              value={form.tax_rate_percent}
              onChange={(e) => {
                setForm({ ...form, tax_rate_percent: e.target.value });
              }}
            />
          )}
        </fieldset>
        <TextAreaField
          label="ملاحظات تجارية (اختيارية)"
          maxLength={2000}
          value={form.commercial_notes}
          onChange={(e) => {
            setForm({ ...form, commercial_notes: e.target.value });
          }}
        />
        <FileDropzone
          label="أرفق ملفات العرض"
          hint="PDF أو صور PNG وJPEG، حتى 10 ملفات."
          types={["application/pdf", "image/png", "image/jpeg"]}
          multiple
          busy={uploading}
          disabled={form.attachments.length >= 10}
          onFiles={(files) => void upload(files.slice(0, 10 - form.attachments.length))}
          onRejected={setFailure}
        />
        {form.attachments.length > 0 && (
          <ul className="flex flex-col gap-2">
            {form.attachments.map((a) => (
              <li key={a.file_id} className="flex items-center justify-between gap-2">
                <span>{a.filename}</span>
                <Button
                  variant="ghost"
                  onClick={() => {
                    setForm((f) => ({ ...f, attachments: f.attachments.filter((x) => x.file_id !== a.file_id) }));
                  }}
                >
                  إزالة {a.filename}
                </Button>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <p className="text-body text-on-surface-variant" aria-live="polite">
        معاينة الإجمالي قبل الضريبة: {formatMoney(preview)} — يحسب الخادم الإجماليات النهائية عند الحفظ.
      </p>
      {failure && <Notice tone="error">{failure}</Notice>}
      <div className="flex flex-wrap gap-3">
        <Button type="submit" loading={saving}>
          حفظ المسودة
        </Button>
        <Button variant="secondary" disabled={saving} onClick={onCancel}>
          إلغاء
        </Button>
      </div>
    </form>
  );
}

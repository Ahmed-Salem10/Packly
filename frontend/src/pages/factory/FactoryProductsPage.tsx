import { useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useRef, useState } from "react";
import type { Capability, CapabilityWrite, Vocabulary } from "../../api/http";
import { api } from "../../api/http";
import { ChipSelect } from "../../components/ChipSelect";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField } from "../../components/forms";
import { PlusIcon, TrashIcon } from "../../components/icons";
import { Badge, Button, Card, Notice, TextField } from "../../components/ui";
import { OFFERING_LABEL, unitLabel } from "../../features/factory/labels";
import { factoryKey, useCapabilities, useFactoryProfile } from "../../features/factory/queries";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "../organizations/OrgLayout";
import { FactoryOnly, isStale, LoadError, LoadingCard, PageTitle } from "./common";

/**
 * Phase 6A.6 (decision D6, A-9.12): why stating the product type helps. The
 * field stays optional. The wording awaits the founder's review.
 */
export const PRODUCT_TYPE_NOTE =
  "تحديد نوع المنتج يساعد على مطابقة منتجك مع طلبات المشترين بدقة. إن تركته فارغاً، تُعرض المطابقة على أنها «لم يحدد المصنع نوع المنتج»، وتأتي عادةً بعد المصانع التي حددته.";

interface Form {
  offering: "product" | "service";
  packaging_type: string;
  product_type: string;
  summary: string;
  moq: string;
  moq_unit: string;
  lead_time: string;
  lead_time_unit: string;
  materials: string[];
  printing_methods: string[];
  finishes: string[];
  size_min_mm: string;
  size_max_mm: string;
}

const EMPTY: Form = {
  offering: "product",
  packaging_type: "",
  product_type: "",
  summary: "",
  moq: "",
  moq_unit: "piece",
  lead_time: "",
  lead_time_unit: "day",
  materials: [],
  printing_methods: [],
  finishes: [],
  size_min_mm: "",
  size_max_mm: "",
};

function toForm(c: Capability): Form {
  return {
    offering: c.offering === "service" ? "service" : "product",
    packaging_type: c.packaging_type?.code ?? "",
    product_type: c.product_type?.code ?? "",
    summary: c.summary,
    moq: String(c.moq),
    moq_unit: c.moq_unit,
    lead_time: String(c.lead_time),
    lead_time_unit: c.lead_time_unit,
    materials: c.materials.map((v) => v.code),
    printing_methods: c.printing_methods.map((v) => v.code),
    finishes: c.finishes.map((v) => v.code),
    size_min_mm: c.size_min_mm ? String(c.size_min_mm) : "",
    size_max_mm: c.size_max_mm ? String(c.size_max_mm) : "",
  };
}

const num = (v: string) => (v.trim() === "" ? null : Number(v));

export function toWrite(f: Form, sortOrder = 0): CapabilityWrite {
  return {
    sort_order: sortOrder,
    offering: f.offering,
    packaging_type: f.packaging_type,
    product_type: f.product_type || null,
    summary: f.summary.trim(),
    moq: Number(f.moq),
    moq_unit: f.moq_unit as CapabilityWrite["moq_unit"],
    lead_time: Number(f.lead_time),
    lead_time_unit: f.lead_time_unit as CapabilityWrite["lead_time_unit"],
    materials: f.materials,
    printing_methods: f.printing_methods,
    finishes: f.finishes,
    size_min_mm: num(f.size_min_mm),
    size_max_mm: num(f.size_max_mm),
  };
}

export function FactoryProductsPage() {
  return (
    <FactoryOnly>
      <Products />
    </FactoryOnly>
  );
}

function Products() {
  const { organization: org, role } = useOrgDetail();
  const profile = useFactoryProfile(org.id);
  const capabilities = useCapabilities(org.id, profile.data != null);
  const vocabulary = useVocabulary();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const canEdit = role !== "viewer";
  if (profile.isPending || vocabulary.isPending) return <LoadingCard label="جارٍ تحميل المنتجات" />;
  if (profile.isError || vocabulary.isError) {
    return (
      <LoadError
        error={profile.error ?? vocabulary.error}
        onRetry={() => {
          void profile.refetch();
          void vocabulary.refetch();
        }}
      />
    );
  }
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle
        title="المنتجات والخدمات"
        description="ما يصنعه مصنعك أو يقدمه، بحدود الطلب ومدد التنفيذ."
        action={
          canEdit && profile.data && !adding ? (
            <Button
              onClick={() => {
                setAdding(true);
                setEditing(null);
              }}
            >
              <PlusIcon size={18} />
              إضافة منتج أو خدمة
            </Button>
          ) : undefined
        }
      />
      {!profile.data ? (
        <Notice tone="info">احفظ البيانات الأساسية في ملف المصنع أولاً، ثم أضف منتجاتك.</Notice>
      ) : capabilities.isPending ? (
        <LoadingCard label="جارٍ تحميل المنتجات" />
      ) : capabilities.isError ? (
        <LoadError error={capabilities.error} onRetry={() => void capabilities.refetch()} />
      ) : (
        <>
          {adding && (
            <CapabilityForm
              orgId={org.id}
              vocabulary={vocabulary.data}
              current={null}
              onDone={() => {
                setAdding(false);
              }}
            />
          )}
          {capabilities.data.items.length === 0 && !adding ? (
            <Card className="p-6 text-center">
              <p className="text-body text-on-surface-variant">لم تضف أي منتج أو خدمة بعد.</p>
            </Card>
          ) : (
            <ul className="flex flex-col gap-3" aria-label="المنتجات والخدمات">
              {capabilities.data.items.map((c) => (
                <li key={c.id}>
                  {editing === c.id ? (
                    <CapabilityForm
                      orgId={org.id}
                      vocabulary={vocabulary.data}
                      current={c}
                      onDone={() => {
                        setEditing(null);
                      }}
                    />
                  ) : (
                    <CapabilityCard
                      orgId={org.id}
                      capability={c}
                      units={vocabulary.data.units}
                      canEdit={canEdit}
                      onEdit={() => {
                        setEditing(c.id);
                        setAdding(false);
                      }}
                    />
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

function CapabilityCard({
  orgId,
  capability: c,
  units,
  canEdit,
  onEdit,
}: {
  orgId: string;
  capability: Capability;
  units: Vocabulary["units"];
  canEdit: boolean;
  onEdit: () => void;
}) {
  const queryClient = useQueryClient();
  const [confirm, setConfirm] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inactive = [c.packaging_type, c.product_type, ...c.materials, ...c.printing_methods, ...c.finishes].filter(
    (v) => v !== null && !v.active,
  );
  const remove = async () => {
    setPending(true);
    setError(null);
    try {
      await api.factory.deleteCapability(orgId, c.id, c.version);
      setConfirm(false);
      await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } finally {
      setPending(false);
    }
  };
  const extras = [...c.materials, ...c.printing_methods, ...c.finishes];
  return (
    <Card className="flex flex-col gap-3 p-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-1">
          <h2 className="text-label font-bold break-words">{c.summary}</h2>
          <div className="flex flex-wrap gap-2">
            <Badge tone="primary">{OFFERING_LABEL[c.offering] ?? c.offering}</Badge>
            {c.packaging_type && <Badge>{c.packaging_type.label_ar}</Badge>}
            {c.product_type && <Badge>{c.product_type.label_ar}</Badge>}
          </div>
        </div>
        {canEdit && (
          <div className="flex gap-2">
            <Button variant="secondary" className="h-9" onClick={onEdit}>
              تعديل<span className="sr-only">: {c.summary}</span>
            </Button>
            <Button
              variant="danger"
              className="h-9"
              onClick={() => {
                setConfirm(true);
              }}
            >
              <TrashIcon size={16} />
              حذف<span className="sr-only">: {c.summary}</span>
            </Button>
          </div>
        )}
      </div>
      <dl className="grid gap-3 text-body-sm sm:grid-cols-3">
        <div>
          <dt className="text-on-surface-variant">الحد الأدنى للطلب</dt>
          <dd className="font-semibold">
            {c.moq} {unitLabel(units, "moq", c.moq_unit)}
          </dd>
        </div>
        <div>
          <dt className="text-on-surface-variant">مدة التنفيذ</dt>
          <dd className="font-semibold">
            {c.lead_time} {unitLabel(units, "lead_time", c.lead_time_unit)}
          </dd>
        </div>
        {extras.length > 0 && (
          <div>
            <dt className="text-on-surface-variant">الخامات والطباعة والتشطيب</dt>
            <dd className="font-semibold">{extras.map((v) => v.label_ar).join("، ")}</dd>
          </div>
        )}
      </dl>
      {inactive.length > 0 && (
        <Notice tone="warning">{`قيم لم تعد متاحة: ${inactive.map((v) => v?.label_ar ?? "").join("، ")}. عدّل المنتج واختر بديلاً.`}</Notice>
      )}
      {c.needs_mapping && <Notice tone="info">هذا المنتج منقول من النظام السابق ويحتاج مراجعة بياناته.</Notice>}
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        title="حذف هذا المنتج؟"
        description={`سيُحذف «${c.summary}» من ملف المصنع.`}
        confirmLabel="حذف"
        pending={pending}
        error={error}
        onConfirm={() => void remove()}
      />
    </Card>
  );
}

function CapabilityForm({
  orgId,
  vocabulary,
  current,
  onDone,
}: {
  orgId: string;
  vocabulary: Vocabulary;
  current: Capability | null;
  onDone: () => void;
}) {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<Form>(current ? toForm(current) : EMPTY);
  const [errors, setErrors] = useState<Partial<Record<keyof Form, string>>>({});
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // One key per form: a retried submission cannot create a second entry.
  const key = useRef(crypto.randomUUID());
  const set = <K extends keyof Form>(k: K, v: Form[K]) => {
    setForm((f) => ({ ...f, [k]: v }));
  };
  // The capability's own values stay choosable even if deactivated since.
  const options = (list: string, own: { code: string; label_ar: string; active: boolean }[]) => {
    const values = valuesOf(vocabulary, list).map((v) => ({ code: v.code, label: v.label_ar, active: v.active, parent: v.parent_code }));
    for (const o of own) if (!values.some((v) => v.code === o.code)) values.push({ code: o.code, label: o.label_ar, active: o.active, parent: null });
    return values;
  };
  const packaging = options("packaging_type", current?.packaging_type ? [current.packaging_type] : []);
  const products = options("product_type", current?.product_type ? [current.product_type] : []).filter(
    (p) => p.parent === null || p.parent === form.packaging_type,
  );
  const validate = () => {
    const next: typeof errors = {};
    if (!form.packaging_type) next.packaging_type = "اختر نوع التغليف.";
    if (!form.summary.trim()) next.summary = "اكتب وصفاً مختصراً.";
    if (!(Number(form.moq) >= 1)) next.moq = "اكتب رقماً أكبر من صفر.";
    if (!(Number(form.lead_time) >= 1)) next.lead_time = "اكتب رقماً أكبر من صفر.";
    const lo = num(form.size_min_mm);
    const hi = num(form.size_max_mm);
    if (lo !== null && hi !== null && lo > hi) next.size_max_mm = "الحد الأقصى أصغر من الحد الأدنى.";
    setErrors(next);
    return Object.keys(next).length === 0;
  };
  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    if (!validate()) return;
    setSaving(true);
    setError(null);
    try {
      const body = toWrite(form, current?.sort_order ?? 0);
      if (current) await api.factory.updateCapability(orgId, current.id, { ...body, version: current.version });
      else await api.factory.addCapability(orgId, body, key.current);
      await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
      onDone();
    } catch (err) {
      setError(messageFor(err));
      if (isStale(err)) await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
    } finally {
      setSaving(false);
    }
  };
  // "Not sure" is an answer of buyers, not something a factory offers.
  const chips = (list: string, field: "materials" | "printing_methods" | "finishes", legend: string) => (
    <ChipSelect
      legend={legend}
      max={30}
      options={options(list, current?.[field] ?? []).filter((o) => o.code !== "not_sure")}
      value={form[field]}
      onChange={(v) => {
        set(field, v);
      }}
    />
  );
  return (
    <Card className="p-5">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-4" aria-label={current ? "تعديل منتج" : "إضافة منتج"}>
        <h2 className="text-title font-bold">{current ? "تعديل المنتج" : "منتج أو خدمة جديدة"}</h2>
        {error && <Notice tone="error">{error}</Notice>}
        <fieldset disabled={saving} className="flex flex-col gap-4">
          <legend className="sr-only">بيانات المنتج</legend>
          <div className="grid gap-4 sm:grid-cols-2">
            <SelectField
              label="النوع"
              value={form.offering}
              onChange={(e) => {
                set("offering", e.currentTarget.value as Form["offering"]);
              }}
            >
              <option value="product">منتج</option>
              <option value="service">خدمة</option>
            </SelectField>
            <SelectField
              label="نوع التغليف"
              value={form.packaging_type}
              error={errors.packaging_type}
              onChange={(e) => {
                // Read the value now: React clears currentTarget before a deferred updater runs.
                const packagingType = e.currentTarget.value;
                setForm((f) => ({ ...f, packaging_type: packagingType, product_type: "" }));
              }}
            >
              <option value="">اختر</option>
              {packaging.map((p) => (
                <option key={p.code} value={p.code} disabled={!p.active && p.code !== form.packaging_type}>
                  {p.active ? p.label : `${p.label} (لم تعد متاحة)`}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="نوع المنتج (اختياري)"
              hint={PRODUCT_TYPE_NOTE}
              value={form.product_type}
              disabled={!form.packaging_type}
              onChange={(e) => {
                set("product_type", e.currentTarget.value);
              }}
            >
              <option value="">غير محدد</option>
              {products.map((p) => (
                <option key={p.code} value={p.code} disabled={!p.active && p.code !== form.product_type}>
                  {p.active ? p.label : `${p.label} (لم تعد متاحة)`}
                </option>
              ))}
            </SelectField>
            <TextField
              label="وصف مختصر"
              maxLength={200}
              value={form.summary}
              error={errors.summary}
              onChange={(e) => {
                set("summary", e.currentTarget.value);
              }}
            />
            <TextField
              label="الحد الأدنى للطلب"
              inputMode="numeric"
              dir="ltr"
              value={form.moq}
              error={errors.moq}
              onChange={(e) => {
                set("moq", e.currentTarget.value);
              }}
            />
            <SelectField
              label="وحدة الحد الأدنى"
              value={form.moq_unit}
              onChange={(e) => {
                set("moq_unit", e.currentTarget.value);
              }}
            >
              {(vocabulary.units.moq ?? []).map((u) => (
                <option key={u.code} value={u.code}>
                  {u.label_ar}
                </option>
              ))}
            </SelectField>
            <TextField
              label="مدة التنفيذ"
              inputMode="numeric"
              dir="ltr"
              value={form.lead_time}
              error={errors.lead_time}
              onChange={(e) => {
                set("lead_time", e.currentTarget.value);
              }}
            />
            <SelectField
              label="وحدة المدة"
              value={form.lead_time_unit}
              onChange={(e) => {
                set("lead_time_unit", e.currentTarget.value);
              }}
            >
              {(vocabulary.units.lead_time ?? []).map((u) => (
                <option key={u.code} value={u.code}>
                  {u.label_ar}
                </option>
              ))}
            </SelectField>
            <TextField
              label="أصغر مقاس بالملليمتر (اختياري)"
              inputMode="numeric"
              dir="ltr"
              value={form.size_min_mm}
              onChange={(e) => {
                set("size_min_mm", e.currentTarget.value);
              }}
            />
            <TextField
              label="أكبر مقاس بالملليمتر (اختياري)"
              inputMode="numeric"
              dir="ltr"
              value={form.size_max_mm}
              error={errors.size_max_mm}
              onChange={(e) => {
                set("size_max_mm", e.currentTarget.value);
              }}
            />
          </div>
          {chips("material", "materials", "الخامات (اختياري)")}
          {chips("printing_method", "printing_methods", "طرق الطباعة (اختياري)")}
          {chips("finish", "finishes", "التشطيبات (اختياري)")}
        </fieldset>
        <div className="flex flex-wrap gap-2">
          <Button type="submit" loading={saving}>
            {current ? "حفظ التعديل" : "إضافة"}
          </Button>
          <Button variant="secondary" disabled={saving} onClick={onDone}>
            إلغاء
          </Button>
        </div>
      </form>
    </Card>
  );
}

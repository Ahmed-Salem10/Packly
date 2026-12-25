import { useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useRef, useState } from "react";
import { useLocation, useNavigate, useParams } from "react-router";
import type { Rfq, RfqItemWrite, RfqWrite, Vocabulary } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { DateField, TimeField, cairoToday } from "../../components/DateField";
import { FileCard, isImageName } from "../../components/FileCard";
import { FileDropzone } from "../../components/FileDropzone";
import { SelectField, TextAreaField } from "../../components/forms";
import { BagIcon, BoxIcon, CupIcon, LayersIcon, PlusIcon, TrashIcon, WrapIcon } from "../../components/icons";
import { PackagingArt } from "../../components/PackagingArt";
import { Button, Card, cx, Notice, TextField } from "../../components/ui";
import {
  cairoInputs,
  cairoWallToInstant,
  toCairoIso,
} from "../../features/cairoTime";
import { ProtectedImage } from "../../features/files/ProtectedImage";
import type { Handoff } from "../../features/designs/handoff";
import { readHandoff } from "../../features/designs/handoff";
import { UNITS } from "../../features/rfq/labels";
import { rfqKey, rfqsKey, useRfq } from "../../features/rfq/queries";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly, newKey } from "./common";

/** Pictures for the packaging types Packly ships with; a type added later gets the box. */
const TYPE_ICON: Partial<Record<string, typeof BoxIcon>> = {
  box: BoxIcon,
  bag: BagIcon,
  cup: CupIcon,
  food_wrap: WrapIcon,
  flexible_packaging: LayersIcon,
};

/** `/o/:orgId/rfqs/new` and `/o/:orgId/rfqs/:rfqId/edit` (FR-RFQ-02–04, 06). */
export function RfqEditorPage() {
  return (
    <BuyerOnly>
      <Editor />
    </BuyerOnly>
  );
}

interface ItemForm {
  key: string;
  name: string;
  packaging_type_id: string;
  product_type_id: string;
  quantity: string;
  unit: RfqItemWrite["unit"];
  length_mm: string;
  width_mm: string;
  height_mm: string;
  material_id: string;
  printing_method_id: string;
  colors_count: string;
  finish_ids: string[];
  quality_requirements: string;
  notes: string;
  attributes: { name: string; value: string }[];
}

interface Attachment {
  file_id: string;
  filename: string;
  item_position: number | null;
  size_bytes?: number;
}

/** The frozen design behind one of the attachments. */
interface DesignLink {
  version_id: string;
  file_id: string;
  name: string;
  number: number;
}

interface Form {
  title: string;
  description: string;
  packaging_type_id: string;
  delivery_governorate_id: string;
  delivery_address: string;
  target_delivery_date: string;
  deadline_date: string;
  deadline_time: string;
  items: ItemForm[];
  attachments: Attachment[];
  designs: DesignLink[];
}

let counter = 0;
const nextKey = () => `item-${String((counter += 1))}`;

function emptyItem(): ItemForm {
  return {
    key: nextKey(),
    name: "",
    packaging_type_id: "",
    product_type_id: "",
    quantity: "",
    unit: "piece",
    length_mm: "",
    width_mm: "",
    height_mm: "",
    material_id: "",
    printing_method_id: "",
    colors_count: "",
    finish_ids: [],
    quality_requirements: "",
    notes: "",
    attributes: [],
  };
}

function fromRfq(rfq: Rfq | undefined): Form {
  const deadline = cairoInputs(rfq?.quote_deadline);
  return {
    title: rfq?.title ?? "",
    description: rfq?.description ?? "",
    packaging_type_id: rfq?.packaging_type?.id ?? "",
    delivery_governorate_id: rfq?.delivery_governorate?.id ?? "",
    delivery_address: rfq?.delivery_address ?? "",
    target_delivery_date: rfq?.target_delivery_date ?? "",
    deadline_date: deadline.date,
    deadline_time: deadline.time,
    items: (rfq?.items ?? []).map((i) => ({
      key: nextKey(),
      name: i.name,
      packaging_type_id: i.packaging_type.id,
      product_type_id: i.product_type?.id ?? "",
      quantity: i.quantity,
      unit: i.unit as RfqItemWrite["unit"],
      length_mm: i.length_mm?.toString() ?? "",
      width_mm: i.width_mm?.toString() ?? "",
      height_mm: i.height_mm?.toString() ?? "",
      material_id: i.material.id,
      printing_method_id: i.printing_method?.id ?? "",
      colors_count: i.colors_count?.toString() ?? "",
      finish_ids: i.finishes.map((f) => f.id),
      quality_requirements: i.quality_requirements ?? "",
      notes: i.notes ?? "",
      attributes: i.attributes.map((a) => ({ ...a })),
    })),
    attachments: (rfq?.attachments ?? []).map((a) => ({
      file_id: a.file_id,
      filename: a.filename,
      size_bytes: a.size_bytes,
      item_position: a.item_position,
    })),
    designs: (rfq?.designs ?? []).map(({ version_id, file_id, name, number }) => ({ version_id, file_id, name, number })),
  };
}

/** A new request started from a design: its file, type and size are filled in. */
export function fromDesign(design: Handoff, packagingTypeId: string): Form {
  return {
    ...fromRfq(undefined),
    title: design.name.length < 3 ? `تصميم ${design.name}` : design.name.slice(0, 150),
    packaging_type_id: packagingTypeId,
    items: [
      {
        ...emptyItem(),
        name: design.name,
        packaging_type_id: packagingTypeId,
        length_mm: String(design.length_mm),
        width_mm: String(design.width_mm),
        height_mm: design.height_mm?.toString() ?? "",
        quantity: design.quantity?.toString() ?? "",
        colors_count: design.colors?.toString() ?? "",
        notes: design.notes,
      },
    ],
    attachments: design.files.map((f) => ({ file_id: f.id, filename: f.filename, size_bytes: f.size, item_position: null })),
    designs: design.files.slice(0, 1).map((f) => ({ version_id: design.version.id, file_id: f.id, name: design.name, number: design.version.number })),
  };
}

const QUANTITY = /^\d{1,11}(\.\d{1,3})?$/;
const optionalInt = (v: string) => (v.trim() === "" ? null : Number(v));

type Errors = Record<string, string>;

/** Client checks mirror the server (it validates again); returns per-field errors. */
export function validate(form: Form): Errors {
  const errors: Errors = {};
  const title = form.title.trim();
  if (title.length < 3 || title.length > 150)
    errors.title = "العنوان من 3 إلى 150 حرفاً.";
  if (form.description.length > 4000)
    errors.description = "الوصف 4000 حرف على الأكثر.";
  if ((form.deadline_date === "") !== (form.deadline_time === "")) {
    errors.deadline = "أدخل تاريخ ووقت آخر موعد معاً.";
  } else if (
    form.deadline_date &&
    !cairoWallToInstant(form.deadline_date, form.deadline_time)
  ) {
    errors.deadline =
      "هذا الوقت غير موجود في توقيت القاهرة (تغيير التوقيت الصيفي). اختر وقتاً آخر.";
  }
  if (form.items.length > 50) errors.items = "50 بنداً على الأكثر.";
  form.items.forEach((item, i) => {
    const p = `items.${String(i)}`;
    if (!item.name.trim()) errors[`${p}.name`] = "اكتب اسم البند.";
    if (!item.packaging_type_id)
      errors[`${p}.packaging_type_id`] = "اختر نوع التغليف.";
    if (!item.material_id) errors[`${p}.material_id`] = "اختر الخامة.";
    if (!QUANTITY.test(item.quantity) || Number(item.quantity) <= 0) {
      errors[`${p}.quantity`] =
        "الكمية رقم أكبر من صفر، بثلاث خانات عشرية على الأكثر.";
    }
    const colors = optionalInt(item.colors_count);
    if (
      colors !== null &&
      (!Number.isInteger(colors) || colors < 0 || colors > 12)
    ) {
      errors[`${p}.colors_count`] = "عدد الألوان من 0 إلى 12.";
    }
    for (const dim of ["length_mm", "width_mm", "height_mm"] as const) {
      const v = optionalInt(item[dim]);
      if (v !== null && (!Number.isInteger(v) || v < 1 || v > 100000)) {
        errors[`${p}.${dim}`] = "المقاس بالمليمتر من 1 إلى 100000.";
      }
    }
    const names = item.attributes.map((a) => a.name.trim().toLowerCase());
    if (new Set(names).size !== names.length || names.some((n) => !n)) {
      errors[`${p}.attributes`] = "لكل خاصية اسم مختلف.";
    }
  });
  return errors;
}

export function toWrite(form: Form): RfqWrite {
  const instant = form.deadline_date
    ? cairoWallToInstant(form.deadline_date, form.deadline_time)
    : null;
  const trimOrNull = (v: string) => (v.trim() ? v.trim() : null);
  return {
    title: form.title.trim(),
    description: form.description,
    packaging_type_id: form.packaging_type_id || null,
    delivery_governorate_id: form.delivery_governorate_id || null,
    delivery_address: trimOrNull(form.delivery_address),
    target_delivery_date: form.target_delivery_date || null,
    quote_deadline: instant ? toCairoIso(instant) : null,
    items: form.items.map((i) => ({
      name: i.name.trim(),
      packaging_type_id: i.packaging_type_id,
      product_type_id: i.product_type_id || null,
      quantity: i.quantity,
      unit: i.unit,
      length_mm: optionalInt(i.length_mm),
      width_mm: optionalInt(i.width_mm),
      height_mm: optionalInt(i.height_mm),
      material_id: i.material_id,
      printing_method_id: i.printing_method_id || null,
      colors_count: optionalInt(i.colors_count),
      finish_ids: i.finish_ids,
      quality_requirements: trimOrNull(i.quality_requirements),
      notes: trimOrNull(i.notes),
      attributes: i.attributes.map((a) => ({
        name: a.name.trim(),
        value: a.value.trim(),
      })),
    })),
    attachments: form.attachments.map((a) => ({
      file_id: a.file_id,
      ...(a.item_position ? { item_position: a.item_position } : {}),
    })),
    // A design goes with its file: removing the file removes the link.
    designs: form.designs
      .filter((d) => form.attachments.some((a) => a.file_id === d.file_id))
      .map(({ version_id, file_id }) => ({ version_id, file_id })),
  };
}

function Editor() {
  const { rfqId } = useParams();
  const { organization } = useOrgDetail();
  const existing = useRfq(organization.id, rfqId);
  const vocabulary = useVocabulary();
  if (rfqId && existing.isPending)
    return <LoadingCard label="جارٍ تحميل طلب التسعير" />;
  if (existing.isError)
    return (
      <LoadError
        error={existing.error}
        onRetry={() => void existing.refetch()}
      />
    );
  if (vocabulary.isPending)
    return <LoadingCard label="جارٍ تحميل طلب التسعير" />;
  if (vocabulary.isError)
    return (
      <LoadError
        error={vocabulary.error}
        onRetry={() => void vocabulary.refetch()}
      />
    );
  return (
    <EditorForm
      key={existing.data?.version ?? "new"}
      orgId={organization.id}
      rfq={existing.data}
      vocabulary={vocabulary.data}
    />
  );
}

function EditorForm({
  orgId,
  rfq,
  vocabulary,
}: {
  orgId: string;
  rfq: Rfq | undefined;
  vocabulary: Vocabulary;
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const location = useLocation();
  const design = rfq ? null : readHandoff(location.state);
  const [form, setForm] = useState<Form>(() =>
    design
      ? fromDesign(design, valuesOf(vocabulary, "packaging_type").find((v) => v.code === design.packaging)?.id ?? "")
      : fromRfq(rfq),
  );
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  // One key per create attempt: a retry after a lost response is replayed.
  const createKey = useRef(newKey());
  const editable = rfq === undefined || rfq.status === "draft";

  const packaging = valuesOf(vocabulary, "packaging_type");
  const products = valuesOf(vocabulary, "product_type");
  const materials = valuesOf(vocabulary, "material");
  const printing = valuesOf(vocabulary, "printing_method");
  const finishes = valuesOf(vocabulary, "finish");
  const governorates = valuesOf(vocabulary, "governorate");
  const codeOf = (id: string) => packaging.find((v) => v.id === id)?.code;

  const set = (patch: Partial<Form>) => {
    setForm((f) => ({ ...f, ...patch }));
  };
  const setItem = (index: number, patch: Partial<ItemForm>) => {
    setForm((f) => ({
      ...f,
      items: f.items.map((it, i) => (i === index ? { ...it, ...patch } : it)),
    }));
  };
  const moveItem = (index: number, delta: number) => {
    setForm((f) => {
      const items = [...f.items];
      const target = index + delta;
      if (target < 0 || target >= items.length) return f;
      [items[index], items[target]] = [
        items[target] as ItemForm,
        items[index] as ItemForm,
      ];
      return { ...f, items };
    });
  };

  const upload = async (files: File[]) => {
    setUploading(true);
    setFailure(null);
    try {
      for (const file of files) {
        const stored = await api.files.upload(orgId, file, "rfq");
        setForm((f) => ({
          ...f,
          attachments: [
            ...f.attachments,
            {
              file_id: stored.id,
              filename: stored.filename,
              size_bytes: stored.size_bytes,
              item_position: null,
            },
          ],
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
    const found = validate(form);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    setSaving(true);
    setFailure(null);
    try {
      const body = toWrite(form);
      const saved = rfq
        ? await api.rfqs.replace(orgId, rfq.id, body, rfq.version)
        : await api.rfqs.create(orgId, body, createKey.current);
      queryClient.setQueryData(rfqKey(orgId, saved.id), saved);
      await queryClient.invalidateQueries({
        queryKey: [...rfqsKey(orgId), "list"],
      });
      void navigate(`/o/${orgId}/rfqs/${saved.id}`);
    } catch (e) {
      if (e instanceof ApiError && e.code === "version_mismatch" && rfq) {
        await queryClient.invalidateQueries({
          queryKey: rfqKey(orgId, rfq.id),
        });
      }
      setFailure(messageFor(e));
    } finally {
      setSaving(false);
    }
  };

  if (!editable) {
    return (
      <Notice tone="info">
        نُشر هذا الطلب ولا يمكن تعديله. يمكنك تمديد آخر موعد من صفحة الطلب.
      </Notice>
    );
  }

  return (
    <form
      className="flex flex-col gap-6"
      onSubmit={(e) => void save(e)}
      noValidate
    >
      <div className="banner flex items-end justify-between gap-6 overflow-hidden rounded-card px-5 py-6 sm:px-8">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-headline font-bold sm:text-display">
            {rfq ? "تعديل مسودة طلب التسعير" : "طلب تسعير جديد"}
          </h1>
          <p className="max-w-2xl text-body">
            المسودة تُحفظ دون نشر. يكتمل الطلب للنشر عند تعبئة نوع التغليف ومحافظة التسليم والمواعيد وبند واحد على الأقل.
          </p>
          <ol aria-label="خطوات الطلب" className="mt-3 flex flex-wrap gap-x-6 gap-y-2">
            {["تفاصيل الطلب", "المراجعة والنشر", "دعوة المصانع"].map((step, i) => (
              <li key={step} aria-current={i === 0 ? "step" : undefined} className="flex items-center gap-2 text-label font-semibold">
                <span
                  aria-hidden="true"
                  className={cx(
                    "grid size-7 place-items-center rounded-full border border-white/70 tabular-nums",
                    i === 0 && "bg-white text-[#084a82]",
                  )}
                >
                  {i + 1}
                </span>
                {step}
              </li>
            ))}
          </ol>
        </div>
        <PackagingArt only="box" className="-mb-3 hidden w-44 shrink-0 md:block" />
      </div>
      {design && (
        <Notice tone="success">
          أضفنا النسخة {design.version.number} من تصميمك «{design.name}» كملف PDF مع مقاسه إلى الطلب. هذه النسخة ثابتة: أي تعديل لاحق على التصميم لن يغيّرها. أكمل الكمية والخامة وبيانات التسليم، ثم احفظ وانشر.
        </Notice>
      )}
      {failure && <Notice tone="error">{failure}</Notice>}
      <Card className="p-5">
        <fieldset>
          <legend className="mb-3 text-title font-bold">نوع التغليف</legend>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            {packaging.map((v) => {
              const Icon = TYPE_ICON[v.code] ?? BoxIcon;
              return (
                <label
                  key={v.id}
                  className="relative flex min-h-28 cursor-pointer flex-col items-center justify-center gap-2 rounded-card border border-outline bg-surface-low p-3 text-center text-label font-semibold hover:border-outline-strong has-[:checked]:border-primary has-[:checked]:bg-primary-container has-[:checked]:text-on-primary-container has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary"
                >
                  <input
                    type="radio"
                    name="packaging-type"
                    value={v.id}
                    checked={form.packaging_type_id === v.id}
                    onChange={() => {
                      set({ packaging_type_id: v.id });
                    }}
                    className="absolute inset-0 size-full cursor-pointer appearance-none rounded-card opacity-0"
                  />
                  <Icon size={30} />
                  {v.label_ar}
                </label>
              );
            })}
          </div>
        </fieldset>
      </Card>
      <Card className="p-5">
        <div className="grid gap-4 md:grid-cols-2">
          <TextField
            label="عنوان الطلب"
            value={form.title}
            maxLength={150}
            error={errors.title}
            onChange={(e) => {
              set({ title: e.target.value });
            }}
          />
          <TextAreaField
            label="الوصف"
            className="md:col-span-2"
            value={form.description}
            maxLength={4000}
            error={errors.description}
            onChange={(e) => {
              set({ description: e.target.value });
            }}
          />
          <SelectField
            label="محافظة التسليم"
            value={form.delivery_governorate_id}
            onChange={(e) => {
              set({ delivery_governorate_id: e.target.value });
            }}
          >
            <option value="">اختر</option>
            {governorates.map((v) => (
              <option key={v.id} value={v.id}>
                {v.label_ar}
              </option>
            ))}
          </SelectField>
          <TextField
            label="عنوان التسليم"
            value={form.delivery_address}
            maxLength={200}
            onChange={(e) => {
              set({ delivery_address: e.target.value });
            }}
          />
          <DateField
            label="تاريخ التسليم المطلوب"
            min={cairoToday()}
            value={form.target_delivery_date}
            onChange={(date) => {
              set({ target_delivery_date: date });
            }}
          />
          <fieldset className="flex flex-col gap-2">
            <legend className="text-label font-semibold">
              آخر موعد لاستلام العروض (بتوقيت القاهرة)
            </legend>
            <div className="flex gap-2">
              <DateField
                label="التاريخ"
                className="flex-1"
                min={cairoToday()}
                value={form.deadline_date}
                error={errors.deadline}
                onChange={(date) => {
                  set({ deadline_date: date });
                }}
              />
              <TimeField
                label="الوقت"
                className="w-32"
                value={form.deadline_time}
                onChange={(time) => {
                  set({ deadline_time: time });
                }}
              />
            </div>
          </fieldset>
        </div>
      </Card>

      <section className="flex flex-col gap-3" aria-label={`البنود (${form.items.length})`}>
        <div className="flex items-center justify-between">
          <h2 id="rfq-items" className="text-title font-semibold">
            البنود ({form.items.length})
          </h2>
          <Button
            variant="secondary"
            disabled={form.items.length >= 50}
            onClick={() => {
              set({ items: [...form.items, emptyItem()] });
            }}
          >
            <PlusIcon size={18} />
            إضافة بند
          </Button>
        </div>
        {errors.items && <Notice tone="error">{errors.items}</Notice>}
        {form.items.map((item, index) => {
          const p = `items.${String(index)}`;
          const parent = codeOf(item.packaging_type_id);
          return (
            <Card key={item.key} className="p-5">
              <fieldset className="grid gap-4 md:grid-cols-3">
                <legend className="mb-2 flex w-full items-center justify-between gap-2 text-label font-semibold">
                  <span>البند {index + 1}</span>
                  <span className="flex gap-1">
                    <Button
                      variant="ghost"
                      aria-label={`تحريك البند ${String(index + 1)} لأعلى`}
                      disabled={index === 0}
                      onClick={() => {
                        moveItem(index, -1);
                      }}
                    >
                      ↑
                    </Button>
                    <Button
                      variant="ghost"
                      aria-label={`تحريك البند ${String(index + 1)} لأسفل`}
                      disabled={index === form.items.length - 1}
                      onClick={() => {
                        moveItem(index, 1);
                      }}
                    >
                      ↓
                    </Button>
                    <Button
                      variant="danger"
                      aria-label={`حذف البند ${String(index + 1)}`}
                      onClick={() => {
                        set({
                          items: form.items.filter((_, i) => i !== index),
                          attachments: form.attachments.map((a) =>
                            a.item_position === index + 1
                              ? { ...a, item_position: null }
                              : a.item_position && a.item_position > index + 1
                                ? { ...a, item_position: a.item_position - 1 }
                                : a,
                          ),
                        });
                      }}
                    >
                      <TrashIcon size={16} />
                    </Button>
                  </span>
                </legend>
                <TextField
                  label="اسم البند"
                  value={item.name}
                  maxLength={150}
                  error={errors[`${p}.name`]}
                  onChange={(e) => {
                    setItem(index, { name: e.target.value });
                  }}
                />
                <SelectField
                  label="نوع التغليف"
                  value={item.packaging_type_id}
                  error={errors[`${p}.packaging_type_id`]}
                  onChange={(e) => {
                    setItem(index, {
                      packaging_type_id: e.target.value,
                      product_type_id: "",
                    });
                  }}
                >
                  <option value="">اختر</option>
                  {packaging.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label_ar}
                    </option>
                  ))}
                </SelectField>
                <SelectField
                  label="نوع المنتج (اختياري)"
                  value={item.product_type_id}
                  onChange={(e) => {
                    setItem(index, { product_type_id: e.target.value });
                  }}
                >
                  <option value="">—</option>
                  {products
                    .filter((v) => v.parent_code === parent)
                    .map((v) => (
                      <option key={v.id} value={v.id}>
                        {v.label_ar}
                      </option>
                    ))}
                </SelectField>
                <TextField
                  label="الكمية"
                  inputMode="decimal"
                  value={item.quantity}
                  error={errors[`${p}.quantity`]}
                  onChange={(e) => {
                    setItem(index, { quantity: e.target.value });
                  }}
                />
                <SelectField
                  label="الوحدة"
                  value={item.unit}
                  onChange={(e) => {
                    setItem(index, {
                      unit: e.target.value as ItemForm["unit"],
                    });
                  }}
                >
                  {UNITS.map((u) => (
                    <option key={u.value} value={u.value}>
                      {u.label}
                    </option>
                  ))}
                </SelectField>
                <SelectField
                  label="الخامة"
                  value={item.material_id}
                  error={errors[`${p}.material_id`]}
                  onChange={(e) => {
                    setItem(index, { material_id: e.target.value });
                  }}
                >
                  <option value="">اختر</option>
                  {materials.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label_ar}
                    </option>
                  ))}
                </SelectField>
                <TextField
                  label="الطول (مم)"
                  inputMode="numeric"
                  value={item.length_mm}
                  error={errors[`${p}.length_mm`]}
                  onChange={(e) => {
                    setItem(index, { length_mm: e.target.value });
                  }}
                />
                <TextField
                  label="العرض (مم)"
                  inputMode="numeric"
                  value={item.width_mm}
                  error={errors[`${p}.width_mm`]}
                  onChange={(e) => {
                    setItem(index, { width_mm: e.target.value });
                  }}
                />
                <TextField
                  label="الارتفاع (مم)"
                  inputMode="numeric"
                  value={item.height_mm}
                  error={errors[`${p}.height_mm`]}
                  onChange={(e) => {
                    setItem(index, { height_mm: e.target.value });
                  }}
                />
                <SelectField
                  label="طريقة الطباعة (اختياري)"
                  value={item.printing_method_id}
                  onChange={(e) => {
                    setItem(index, { printing_method_id: e.target.value });
                  }}
                >
                  <option value="">—</option>
                  {printing.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label_ar}
                    </option>
                  ))}
                </SelectField>
                <TextField
                  label="عدد الألوان"
                  inputMode="numeric"
                  value={item.colors_count}
                  error={errors[`${p}.colors_count`]}
                  onChange={(e) => {
                    setItem(index, { colors_count: e.target.value });
                  }}
                />
                <fieldset className="flex flex-col gap-1">
                  <legend className="text-label font-semibold">
                    التشطيبات
                  </legend>
                  {finishes.map((v) => (
                    <label
                      key={v.id}
                      className="flex items-center gap-2 text-body"
                    >
                      <input
                        type="checkbox"
                        checked={item.finish_ids.includes(v.id)}
                        disabled={
                          !item.finish_ids.includes(v.id) &&
                          item.finish_ids.length >= 10
                        }
                        onChange={(e) => {
                          setItem(index, {
                            finish_ids: e.target.checked
                              ? [...item.finish_ids, v.id]
                              : item.finish_ids.filter((f) => f !== v.id),
                          });
                        }}
                      />
                      {v.label_ar}
                    </label>
                  ))}
                </fieldset>
                <TextAreaField
                  label="متطلبات الجودة"
                  className="md:col-span-3"
                  maxLength={1000}
                  value={item.quality_requirements}
                  onChange={(e) => {
                    setItem(index, { quality_requirements: e.target.value });
                  }}
                />
                <TextAreaField
                  label="ملاحظات"
                  className="md:col-span-3"
                  maxLength={1000}
                  value={item.notes}
                  onChange={(e) => {
                    setItem(index, { notes: e.target.value });
                  }}
                />
                <div className="flex flex-col gap-2 md:col-span-3">
                  <span className="text-label font-semibold">خصائص إضافية</span>
                  {errors[`${p}.attributes`] && (
                    <Notice tone="error">{errors[`${p}.attributes`]}</Notice>
                  )}
                  {item.attributes.map((attr, ai) => (
                    <div key={ai} className="flex flex-wrap items-end gap-2">
                      <TextField
                        label="الاسم"
                        maxLength={60}
                        value={attr.name}
                        onChange={(e) => {
                          setItem(index, {
                            attributes: item.attributes.map((a, j) =>
                              j === ai ? { ...a, name: e.target.value } : a,
                            ),
                          });
                        }}
                      />
                      <TextField
                        label="القيمة"
                        maxLength={200}
                        value={attr.value}
                        onChange={(e) => {
                          setItem(index, {
                            attributes: item.attributes.map((a, j) =>
                              j === ai ? { ...a, value: e.target.value } : a,
                            ),
                          });
                        }}
                      />
                      <Button
                        variant="ghost"
                        aria-label="حذف الخاصية"
                        onClick={() => {
                          setItem(index, {
                            attributes: item.attributes.filter(
                              (_, j) => j !== ai,
                            ),
                          });
                        }}
                      >
                        <TrashIcon size={16} />
                      </Button>
                    </div>
                  ))}
                  <Button
                    variant="ghost"
                    className="self-start"
                    disabled={item.attributes.length >= 20}
                    onClick={() => {
                      setItem(index, {
                        attributes: [
                          ...item.attributes,
                          { name: "", value: "" },
                        ],
                      });
                    }}
                  >
                    <PlusIcon size={16} />
                    إضافة خاصية
                  </Button>
                </div>
              </fieldset>
            </Card>
          );
        })}
      </section>

      <section className="flex flex-col gap-3" aria-label={`المرفقات (${form.attachments.length}/10)`}>
        <h2 id="rfq-files" className="text-title font-semibold">
          المرفقات ({form.attachments.length}/10)
        </h2>
        <FileDropzone
          label="أرفق ملفات المواصفات"
          hint="PDF أو صور PNG وJPEG، حتى 10 ملفات."
          types={["application/pdf", "image/png", "image/jpeg"]}
          multiple
          busy={uploading}
          disabled={form.attachments.length >= 10}
          onFiles={(files) =>
            void upload(files.slice(0, 10 - form.attachments.length))
          }
          onRejected={setFailure}
        />
        <ul className="flex flex-col gap-2">
          {form.attachments.map((a, ai) => (
            <li key={a.file_id}>
              <FileCard
                filename={a.filename}
                size={a.size_bytes}
                thumbnail={
                  isImageName(a.filename) ? (
                    <ProtectedImage orgId={orgId} fileId={a.file_id} alt="" className="size-full object-cover" />
                  ) : undefined
                }
              >
                <SelectField
                  label="مرتبط بالبند"
                  className="min-w-32"
                  value={a.item_position?.toString() ?? ""}
                  onChange={(e) => {
                    set({
                      attachments: form.attachments.map((x, j) =>
                        j === ai
                          ? {
                              ...x,
                              item_position: e.target.value
                                ? Number(e.target.value)
                                : null,
                            }
                          : x,
                      ),
                    });
                  }}
                >
                  <option value="">الطلب كله</option>
                  {form.items.map((_, i) => (
                    <option key={i} value={i + 1}>
                      البند {i + 1}
                    </option>
                  ))}
                </SelectField>
                <Button
                  variant="ghost"
                  aria-label={`إزالة ${a.filename}`}
                  onClick={() => {
                    set({
                      attachments: form.attachments.filter((_, j) => j !== ai),
                    });
                  }}
                >
                  <TrashIcon size={16} />
                </Button>
              </FileCard>
            </li>
          ))}
        </ul>
      </section>

      <div className="flex gap-3">
        <Button type="submit" loading={saving} disabled={uploading}>
          حفظ المسودة
        </Button>
        <Button
          variant="secondary"
          onClick={() =>
            void navigate(
              rfq ? `/o/${orgId}/rfqs/${rfq.id}` : `/o/${orgId}/rfqs`,
            )
          }
        >
          إلغاء
        </Button>
      </div>
    </form>
  );
}

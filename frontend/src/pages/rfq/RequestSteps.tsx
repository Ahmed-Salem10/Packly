import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { lazy, Suspense } from "react";
import { Link } from "react-router";
import type { Vocabulary } from "../../api/http";
import { DateField, TimeField, cairoToday } from "../../components/DateField";
import { FileCard, isImageName } from "../../components/FileCard";
import { FileDropzone } from "../../components/FileDropzone";
import { SelectField, TextAreaField } from "../../components/forms";
import { BagIcon, BoxIcon, CupIcon, LayersIcon, PaletteIcon, PlusIcon, TrashIcon, WrapIcon } from "../../components/icons";
import { Button, Card, Notice, TextField } from "../../components/ui";
import { designsKey } from "../../features/designs/queries";
import { ProtectedImage } from "../../features/files/ProtectedImage";
import { UNITS, unitLabel } from "../../features/rfq/labels";
import { valuesOf } from "../../features/vocabulary/queries";
import { longDate } from "../../lib/dates";
import { api } from "../../api/http";
import type { Errors, Form, ItemForm } from "./requestForm";
import { emptyItem, latinDigits, sizeText } from "./requestForm";
import type { Shape } from "./ShapePicker";

// The drawings come after the form, which works without them.
const ShapePicker = lazy(async () => ({ default: (await import("./ShapePicker")).ShapePicker }));

/** Pictures for the packaging types Packly ships with; a type added later gets the box. */
const TYPE_ICON: Partial<Record<string, typeof BoxIcon>> = {
  box: BoxIcon,
  bag: BagIcon,
  cup: CupIcon,
  food_wrap: WrapIcon,
  flexible_packaging: LayersIcon,
};

export interface StepProps {
  form: Form;
  errors: Errors;
  vocabulary: Vocabulary;
  set: (patch: Partial<Form>) => void;
  setItem: (index: number, patch: Partial<ItemForm>) => void;
}

const labelIn = (vocabulary: Vocabulary, list: string, id: string) =>
  valuesOf(vocabulary, list).find((v) => v.id === id)?.label_ar;

/** Step 1: what is being packed. One product to begin with; more can follow. */
export function ProductStep({ form, errors, vocabulary, set, setItem }: StepProps) {
  const packaging = valuesOf(vocabulary, "packaging_type");
  const products = valuesOf(vocabulary, "product_type");
  const several = form.items.length > 1;
  const pick = (index: number, item: ItemForm, shape: Shape) => {
    const type = packaging.find((v) => v.code === shape.packaging)?.id;
    // Only what the buyer has not written: a name or a size of their own stays.
    const named = item.name.trim() && item.name !== item.shape;
    const sized = sizeText(item) !== "××" && sizeText(item) !== item.usual_size;
    const [length_mm, width_mm, height_mm] = shape.size;
    const size = { length_mm, width_mm, height_mm };
    setItem(index, {
      shape: shape.name,
      ...(type ? { packaging_type_id: type } : {}),
      product_type_id: products.find((v) => v.code === shape.kind)?.id ?? "",
      ...(named ? {} : { name: shape.name }),
      ...(sized ? {} : { ...size, usual_size: length_mm ? sizeText(size) : "" }),
    });
  };
  const move = (index: number, delta: number) => {
    const items = [...form.items];
    const [item] = items.splice(index, 1);
    if (item) items.splice(index + delta, 0, item);
    // A file follows the product it was linked to.
    const at = (p: number) => (p === index + 1 ? p + delta : p === index + 1 + delta ? index + 1 : p);
    set({ items, attachments: form.attachments.map((a) => (a.item_position ? { ...a, item_position: at(a.item_position) } : a)) });
  };
  const remove = (index: number) => {
    set({
      items: form.items.filter((_, i) => i !== index),
      attachments: form.attachments.map((a) =>
        !a.item_position || a.item_position <= index
          ? a
          : { ...a, item_position: a.item_position === index + 1 ? null : a.item_position - 1 },
      ),
    });
  };
  return (
    <>
      {errors.items && <Notice tone="error">{errors.items}</Notice>}
      {form.items.map((item, index) => {
        const p = `items.${String(index)}`;
        const n = String(index + 1);
        const parent = packaging.find((v) => v.id === item.packaging_type_id)?.code;
        const typeError = errors[`${p}.packaging_type_id`];
        return (
          <Card key={item.key} className="p-5">
            <div role="group" aria-label={`المنتج ${n}`} className="flex flex-col gap-5">
              {several && (
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-title font-bold">المنتج {n}</h3>
                  <span className="flex gap-1">
                    <Button variant="ghost" aria-label={`تحريك المنتج ${n} لأعلى`} disabled={index === 0} onClick={() => { move(index, -1); }}>↑</Button>
                    <Button variant="ghost" aria-label={`تحريك المنتج ${n} لأسفل`} disabled={index === form.items.length - 1} onClick={() => { move(index, 1); }}>↓</Button>
                    <Button variant="danger" aria-label={`حذف المنتج ${n}`} onClick={() => { remove(index); }}><TrashIcon size={16} /></Button>
                  </span>
                </div>
              )}
              <fieldset aria-describedby={typeError ? `${item.key}-type-error` : undefined}>
                <legend className="mb-3 text-label font-semibold">نوع التغليف</legend>
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
                  {packaging.map((v) => {
                    const Icon = TYPE_ICON[v.code] ?? BoxIcon;
                    return (
                      <label
                        key={v.id}
                        className="relative flex min-h-24 cursor-pointer flex-col items-center justify-center gap-2 rounded-card border border-outline bg-surface-low p-3 text-center text-label font-semibold hover:border-outline-strong has-[:checked]:border-primary has-[:checked]:bg-primary-container has-[:checked]:text-on-primary-container has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary"
                      >
                        <input
                          type="radio"
                          name={`packaging-${item.key}`}
                          value={v.id}
                          checked={item.packaging_type_id === v.id}
                          onChange={() => { setItem(index, { packaging_type_id: v.id, product_type_id: "", shape: "" }); }}
                          className="absolute inset-0 size-full cursor-pointer appearance-none rounded-card opacity-0"
                        />
                        <Icon size={28} />
                        {v.label_ar}
                      </label>
                    );
                  })}
                </div>
                {typeError && <p id={`${item.key}-type-error`} className="mt-2 text-body-sm text-on-error-container">{typeError}</p>}
              </fieldset>
              <Suspense fallback={null}>
                <ShapePicker packaging={parent} value={item.shape} onPick={(shape) => { pick(index, item, shape); }} />
              </Suspense>
              <div className="grid gap-4 md:grid-cols-2">
                <TextField
                  label="الشكل (اختياري)"
                  placeholder="مش لاقيه في الصور؟ اكتبه هنا"
                  value={item.shape}
                  maxLength={200}
                  onChange={(e) => { setItem(index, { shape: e.target.value, product_type_id: "" }); }}
                />
                <TextField
                  label="اسم المنتج"
                  placeholder="مثال: علبة برجر، كيس شحن"
                  value={item.name}
                  maxLength={150}
                  error={errors[`${p}.name`]}
                  onChange={(e) => { setItem(index, { name: e.target.value }); }}
                />
                <TextField
                  label="مجال النشاط (اختياري)"
                  placeholder="مثال: مطعم، ملابس، مستحضرات تجميل"
                  value={item.activity}
                  maxLength={200}
                  onChange={(e) => { setItem(index, { activity: e.target.value }); }}
                />
                <TextField
                  label="الاستخدام النهائي (اختياري)"
                  placeholder="مثال: توصيل أكل سخن، عرض على الرف"
                  value={item.final_use}
                  maxLength={200}
                  onChange={(e) => { setItem(index, { final_use: e.target.value }); }}
                />
              </div>
            </div>
          </Card>
        );
      })}
      <Button
        variant="secondary"
        className="self-start"
        disabled={form.items.length >= 50}
        onClick={() => { set({ items: [...form.items, emptyItem()] }); }}
      >
        <PlusIcon size={18} />
        إضافة منتج آخر
      </Button>
    </>
  );
}

/** The latest saved designs: each opens the check that sends it here. */
export function SavedDesigns({ orgId }: { orgId: string }) {
  const designs = useQuery({
    queryKey: [...designsKey(orgId), "list", "latest"],
    queryFn: () => api.designs.list(orgId, "", "design"),
  });
  const items = designs.data?.items.slice(0, 3) ?? [];
  const link = "inline-flex min-h-11 max-w-full items-center gap-2 rounded-control border border-outline bg-surface-lowest px-3 text-label font-semibold hover:border-primary";
  return (
    <div className="flex flex-col gap-3 rounded-card bg-primary-container px-5 py-4 text-on-primary-container">
      <p className="text-label font-semibold">
        {items.length > 0 ? "عندك تصميم محفوظ؟ ابدأ منه، والمقاس والملف هيتضافوا للطلب لوحدهم." : "لسه ماعندكش تصميم؟ شكّل براندك الأول، وابعته مع طلب السعر."}
      </p>
      <div className="flex flex-wrap gap-2 text-on-surface">
        {items.map((d) => (
          <Link key={d.id} to={`/o/${orgId}/tools/designs/${d.id}`} state={{ ask: { quantity: null } }} className={link}>
            <BoxIcon size={18} className="shrink-0" />
            <span className="truncate">{d.name}</span>
          </Link>
        ))}
        <Link to="/start" className={link}>
          <PaletteIcon size={18} className="shrink-0" />
          شكّل براندك
        </Link>
      </div>
    </div>
  );
}

/** Step 2: only the quantity has to be known. */
export function SpecsStep({ form, errors, vocabulary, setItem }: StepProps) {
  const materials = valuesOf(vocabulary, "material");
  const notSure = materials.find((v) => v.code === "not_sure")?.id;
  const finishes = valuesOf(vocabulary, "finish");
  return form.items.map((item, index) => {
    const p = `items.${String(index)}`;
    const text = (key: "quantity" | "length_mm" | "width_mm" | "height_mm" | "colors_count") => ({
      inputMode: key === "quantity" ? ("decimal" as const) : ("numeric" as const),
      value: item[key],
      error: errors[`${p}.${key}`],
      onChange: (e: { target: { value: string } }) => { setItem(index, { [key]: latinDigits(e.target.value) }); },
    });
    const more = item.finish_ids.length > 0 || item.attributes.length > 0 || [item.quality_requirements, item.notes].some((v) => v.trim());
    return (
      <Card key={item.key} className="p-5">
        <div role="group" aria-label={`مواصفات المنتج ${String(index + 1)}`} className="flex flex-col gap-5">
          <h3 className="text-title font-bold">{item.name || `المنتج ${String(index + 1)}`}</h3>
          {notSure && (
            <div className="flex gap-3 rounded-control bg-surface-low px-4 py-3">
              <input
                id={`${item.key}-not-sure`}
                type="checkbox"
                aria-describedby={`${item.key}-not-sure-hint`}
                className="mt-0.5 size-5 shrink-0 accent-primary"
                checked={item.material_id === notSure}
                onChange={(e) => { setItem(index, { material_id: e.target.checked ? notSure : "" }); }}
              />
              <div>
                <label htmlFor={`${item.key}-not-sure`} className="cursor-pointer text-label font-semibold">مش متأكد، محتاج مساعدة من المصنع</label>
                <p id={`${item.key}-not-sure-hint`} className="text-body-sm text-on-surface-variant">اكتب الكمية واللي تعرفه، وسيب الباقي فاضي. المصنع هيقترح عليك.</p>
              </div>
            </div>
          )}
          <div className="grid gap-4 md:grid-cols-3">
            <TextField label="الكمية" placeholder="مثال: 1000" {...text("quantity")} />
            <SelectField label="الوحدة" value={item.unit} onChange={(e) => { setItem(index, { unit: e.target.value as ItemForm["unit"] }); }}>
              {UNITS.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
            </SelectField>
            <SelectField
              label="الخامة"
              value={item.material_id}
              error={errors[`${p}.material_id`]}
              onChange={(e) => { setItem(index, { material_id: e.target.value }); }}
            >
              <option value="">اختر</option>
              {materials.map((v) => <option key={v.id} value={v.id}>{v.label_ar}</option>)}
            </SelectField>
            <TextField label="الطول (مم)" {...text("length_mm")} />
            <TextField label="العرض (مم)" {...text("width_mm")} />
            <TextField label="الارتفاع (مم)" {...text("height_mm")} />
            {item.usual_size && item.usual_size === sizeText(item) && (
              <p className="text-body-sm text-on-surface-variant md:col-span-3">ده مقاس معتاد للشكل اللي اخترته، مش مقاس مصنع. غيّره بمقاسك أو امسحه لو مش متأكد.</p>
            )}
            <TextField label="السمك (اختياري)" placeholder="مثال: 350 جرام" maxLength={200} value={item.thickness} onChange={(e) => { setItem(index, { thickness: e.target.value }); }} />
            <SelectField label="نوع الطباعة" value={item.printing_method_id} onChange={(e) => { setItem(index, { printing_method_id: e.target.value }); }}>
              <option value="">مش محدد</option>
              {valuesOf(vocabulary, "printing_method").map((v) => <option key={v.id} value={v.id}>{v.label_ar}</option>)}
            </SelectField>
            <TextField label="عدد الألوان" {...text("colors_count")} />
            <TextField
              label="الحد الأدنى للطلب (لو معروف)"
              placeholder="مثال: 500 قطعة"
              maxLength={200}
              value={item.min_order}
              onChange={(e) => { setItem(index, { min_order: e.target.value }); }}
            />
          </div>
          <details open={more || Boolean(errors[`${p}.attributes`])} className="border-t border-outline-variant pt-3">
            <summary className="flex min-h-11 cursor-pointer items-center text-label font-semibold text-primary">تفاصيل أكتر: تشطيب، جودة، ملاحظات</summary>
            <div className="mt-3 flex flex-col gap-4">
              <fieldset>
                <legend className="mb-1 text-label font-semibold">التشطيبات</legend>
                <div className="flex flex-wrap gap-x-5">
                  {finishes.map((v) => (
                    <label key={v.id} className="flex min-h-11 items-center gap-2 text-body">
                      <input
                        type="checkbox"
                        className="size-4 accent-primary"
                        checked={item.finish_ids.includes(v.id)}
                        disabled={!item.finish_ids.includes(v.id) && item.finish_ids.length >= 10}
                        onChange={(e) => {
                          setItem(index, { finish_ids: e.target.checked ? [...item.finish_ids, v.id] : item.finish_ids.filter((f) => f !== v.id) });
                        }}
                      />
                      {v.label_ar}
                    </label>
                  ))}
                </div>
              </fieldset>
              <TextAreaField label="متطلبات الجودة" maxLength={1000} value={item.quality_requirements} onChange={(e) => { setItem(index, { quality_requirements: e.target.value }); }} />
              <TextAreaField label="ملاحظات على المنتج" maxLength={1000} value={item.notes} onChange={(e) => { setItem(index, { notes: e.target.value }); }} />
              {errors[`${p}.attributes`] && <Notice tone="error">{errors[`${p}.attributes`]}</Notice>}
              {item.attributes.map((attr, ai) => {
                const change = (patch: Partial<typeof attr>) => {
                  setItem(index, { attributes: item.attributes.map((a, j) => (j === ai ? { ...a, ...patch } : a)) });
                };
                return (
                  <div key={ai} className="flex flex-wrap items-end gap-2">
                    <TextField label="اسم الخاصية" maxLength={60} value={attr.name} onChange={(e) => { change({ name: e.target.value }); }} />
                    <TextField label="القيمة" maxLength={200} value={attr.value} onChange={(e) => { change({ value: e.target.value }); }} />
                    <Button variant="ghost" aria-label="حذف الخاصية" onClick={() => { setItem(index, { attributes: item.attributes.filter((_, j) => j !== ai) }); }}>
                      <TrashIcon size={16} />
                    </Button>
                  </div>
                );
              })}
              <Button
                variant="ghost"
                className="self-start"
                disabled={item.attributes.length >= 16}
                onClick={() => { setItem(index, { attributes: [...item.attributes, { name: "", value: "" }] }); }}
              >
                <PlusIcon size={16} />
                إضافة خاصية
              </Button>
            </div>
          </details>
        </div>
      </Card>
    );
  });
}

/** Step 3: files, delivery and the offers' deadline. */
export function DeliveryStep({
  form, errors, vocabulary, set, orgId, uploading, onFiles, onRejected,
}: StepProps & { orgId: string; uploading: boolean; onFiles: (files: File[]) => void; onRejected: (message: string) => void }) {
  const count = `المرفقات (${String(form.attachments.length)}/10)`;
  return (
    <>
      <section aria-label={count} className="flex flex-col gap-3">
        <h3 className="text-title font-semibold">{count}</h3>
        <FileDropzone
          label="ارفع صورة المنتج أو ملف التصميم والطباعة"
          hint="PDF أو صور PNG وJPEG، حتى 10 ملفات. لو لسه ماعندكش، كمّل من غيرها."
          types={["application/pdf", "image/png", "image/jpeg"]}
          multiple
          busy={uploading}
          disabled={form.attachments.length >= 10}
          onFiles={(files) => { onFiles(files.slice(0, 10 - form.attachments.length)); }}
          onRejected={onRejected}
        />
        <ul className="flex flex-col gap-2">
          {form.attachments.map((a, ai) => (
            <li key={a.file_id}>
              <FileCard
                filename={a.filename}
                size={a.size_bytes}
                thumbnail={isImageName(a.filename) ? <ProtectedImage orgId={orgId} fileId={a.file_id} alt="" className="size-full object-cover" /> : undefined}
              >
                {form.items.length > 1 && (
                  <SelectField
                    label="خاص بـ"
                    className="min-w-32"
                    value={a.item_position?.toString() ?? ""}
                    onChange={(e) => {
                      const item_position = e.target.value ? Number(e.target.value) : null;
                      set({ attachments: form.attachments.map((x, j) => (j === ai ? { ...x, item_position } : x)) });
                    }}
                  >
                    <option value="">الطلب كله</option>
                    {form.items.map((item, i) => <option key={item.key} value={i + 1}>{item.name || `المنتج ${String(i + 1)}`}</option>)}
                  </SelectField>
                )}
                <Button variant="ghost" aria-label={`إزالة ${a.filename}`} onClick={() => { set({ attachments: form.attachments.filter((_, j) => j !== ai) }); }}>
                  <TrashIcon size={16} />
                </Button>
              </FileCard>
            </li>
          ))}
        </ul>
      </section>
      <Card className="p-5">
        <div className="grid gap-4 md:grid-cols-2">
          <SelectField label="محافظة التسليم" value={form.delivery_governorate_id} error={errors.governorate} onChange={(e) => { set({ delivery_governorate_id: e.target.value }); }}>
            <option value="">اختر</option>
            {valuesOf(vocabulary, "governorate").map((v) => <option key={v.id} value={v.id}>{v.label_ar}</option>)}
          </SelectField>
          <TextField label="عنوان التسليم (اختياري)" value={form.delivery_address} maxLength={200} onChange={(e) => { set({ delivery_address: e.target.value }); }} />
          <DateField label="تاريخ التسليم المطلوب" min={cairoToday()} value={form.target_delivery_date} error={errors.delivery} onChange={(date) => { set({ target_delivery_date: date }); }} />
          <fieldset>
            <legend className="sr-only">آخر موعد لاستلام العروض</legend>
            <div className="flex gap-2">
              <DateField label="آخر موعد لاستلام العروض" className="flex-1" min={cairoToday()} value={form.deadline_date} error={errors.deadline} onChange={(date) => { set({ deadline_date: date }); }} />
              <TimeField label="الساعة" className="w-32" value={form.deadline_time} onChange={(time) => { set({ deadline_time: time }); }} />
            </div>
            <p className="mt-1.5 text-body-sm text-on-surface-variant">بتوقيت القاهرة. بعده المصانع مش هتقدر تبعت أسعار، وتقدر تمدّه.</p>
          </fieldset>
          <TextAreaField label="ملاحظات إضافية (اختياري)" className="md:col-span-2" value={form.description} maxLength={4000} error={errors.description} onChange={(e) => { set({ description: e.target.value }); }} />
        </div>
      </Card>
    </>
  );
}

/** Step 4: who to talk to, and a last look at everything. */
export function ReviewStep({
  form, errors, vocabulary, set, title, company, email, onEdit,
}: StepProps & { title: string; company: string; email: string; onEdit: (step: number) => void }) {
  return (
    <>
      <Card className="p-5">
        <div className="grid gap-4 md:grid-cols-2">
          <TextField label="اسم الشركة" value={company} hint="من بيانات منشأتك." readOnly />
          <TextField label="البريد الإلكتروني" value={email} dir="ltr" hint="بريد حسابك." readOnly />
          <TextField label="اسم المسؤول" autoComplete="name" maxLength={100} value={form.contact_name} onChange={(e) => { set({ contact_name: e.target.value }); }} />
          <TextField
            label="رقم الموبايل (اختياري)"
            type="tel"
            dir="ltr"
            autoComplete="tel"
            maxLength={20}
            value={form.contact_phone}
            error={errors.phone}
            hint="بيظهر مع اسم المسؤول للمصنع اللي تختاره بس، وبعد ما يأكّد أمر الشراء."
            onChange={(e) => { set({ contact_phone: latinDigits(e.target.value) }); }}
          />
          <TextField
            label="عنوان الطلب"
            className="md:col-span-2"
            maxLength={150}
            value={form.title}
            placeholder={title}
            error={errors.title}
            hint={form.title.trim() ? undefined : "ده الاسم اللي المصانع هتشوفه. سيبه زي ما هو أو غيّره."}
            onChange={(e) => { set({ title: e.target.value }); }}
          />
        </div>
      </Card>
      <Card className="flex flex-col gap-5 p-5">
        <h3 className="text-title font-bold">راجع طلبك</h3>
        {form.items.map((item, i) => (
          <Block key={item.key} title={item.name || `المنتج ${String(i + 1)}`} edit="تعديل المواصفات" onEdit={() => { onEdit(1); }}>
            <Line label="نوع التغليف" value={labelIn(vocabulary, "packaging_type", item.packaging_type_id)} />
            <Line label="الشكل" value={item.shape} />
            <Line label="الكمية" value={item.quantity && `${item.quantity} ${unitLabel(item.unit)}`} />
            <Line label="الخامة" value={labelIn(vocabulary, "material", item.material_id)} />
            <Line label="المقاس (مم)" value={[item.length_mm, item.width_mm, item.height_mm].filter(Boolean).join(" × ")} />
            <Line label="السمك" value={item.thickness} />
            <Line label="نوع الطباعة" value={labelIn(vocabulary, "printing_method", item.printing_method_id)} />
            <Line label="عدد الألوان" value={item.colors_count} />
          </Block>
        ))}
        <Block title="الملفات والتسليم" edit="تعديل التسليم" onEdit={() => { onEdit(2); }}>
          <Line label="الملفات" value={form.attachments.map((a) => a.filename).join("، ")} />
          <Line label="مكان التسليم" value={[labelIn(vocabulary, "governorate", form.delivery_governorate_id), form.delivery_address].filter(Boolean).join("، ")} />
          <Line label="تاريخ التسليم" value={form.target_delivery_date && longDate(form.target_delivery_date)} />
          <Line label="آخر موعد للعروض" value={form.deadline_date && `${longDate(form.deadline_date)}، الساعة ${form.deadline_time}`} />
          <Line label="ملاحظات" value={form.description} />
        </Block>
      </Card>
    </>
  );
}

function Block({ title, edit, onEdit, children }: { title: string; edit: string; onEdit: () => void; children: ReactNode }) {
  return (
    <div className="border-t border-outline-variant pt-4">
      <div className="mb-2 flex items-center justify-between gap-3">
        <h4 className="min-w-0 break-words text-label font-bold">{title}</h4>
        <button type="button" onClick={onEdit} className="min-h-11 shrink-0 text-label font-semibold text-primary hover:underline">{edit}</button>
      </div>
      <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-2">{children}</dl>
    </div>
  );
}

function Line({ label, value }: { label: string; value: string | undefined }) {
  return (
    <div className="flex min-w-0 gap-2 text-body">
      <dt className="shrink-0 text-on-surface-variant">{label}:</dt>
      <dd className="min-w-0 whitespace-pre-line break-words">{value?.trim() ? value : "مش محدد"}</dd>
    </div>
  );
}

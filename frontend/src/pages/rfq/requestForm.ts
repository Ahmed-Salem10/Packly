/** The request form: its state, its checks and what is sent (FR-RFQ-02–04, 06). */
import type { Rfq, RfqItemWrite, RfqWrite } from "../../api/http";
import { cairoInputs, cairoWallToInstant, toCairoIso } from "../../features/cairoTime";
import type { Handoff } from "../../features/designs/handoff";

export interface ItemForm {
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
  /** Kept as attributes of the item (see `DETAILS`), so the factory reads them. */
  shape: string;
  activity: string;
  final_use: string;
  thickness: string;
  min_order: string;
  /** The size that came with the shape, while it is only a suggestion. */
  usual_size: string;
  attributes: { name: string; value: string }[];
}

/** The details with a field of their own, and the names they are stored under. */
export const DETAILS = {
  shape: "الشكل",
  activity: "مجال النشاط",
  final_use: "الاستخدام النهائي",
  thickness: "السمك",
  min_order: "الحد الأدنى للطلب",
} as const;
type Detail = keyof typeof DETAILS;
const DETAIL_KEYS = Object.keys(DETAILS) as Detail[];

const NO_DETAILS: Record<Detail, string> = { shape: "", activity: "", final_use: "", thickness: "", min_order: "" };

function detailsOf(attributes: { name: string; value: string }[]): Record<Detail, string> {
  const value = (key: Detail) => attributes.find((a) => a.name === DETAILS[key])?.value ?? "";
  return { shape: value("shape"), activity: value("activity"), final_use: value("final_use"), thickness: value("thickness"), min_order: value("min_order") };
}

export interface Attachment {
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

export interface Form {
  /** Empty: named after the first product (`titleOf`). */
  title: string;
  description: string;
  delivery_governorate_id: string;
  delivery_address: string;
  target_delivery_date: string;
  deadline_date: string;
  deadline_time: string;
  items: ItemForm[];
  attachments: Attachment[];
  designs: DesignLink[];
  contact_name: string;
  contact_phone: string;
}

/** What a request starts with, besides what the buyer types. */
export interface Start {
  name: string;
  phone: string;
  deadline: { date: string; time: string };
}

let counter = 0;
const nextKey = () => `item-${String((counter += 1))}`;

export function emptyItem(): ItemForm {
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
    ...NO_DETAILS,
    usual_size: "",
    attributes: [],
  };
}

/** Nothing typed or chosen but the type: a draft can do without this item. */
function untouched(item: ItemForm): boolean {
  const typed = { ...item, key: "", packaging_type_id: "", unit: "" };
  return Object.values(typed).every((v) => (typeof v === "string" ? !v.trim() : v.length === 0));
}
const noItems = (form: Form) => form.items.length === 1 && form.items.every(untouched);

/** The title typed by the buyer, or one made of the first product. */
export function titleOf(form: Form, typeLabel: (id: string) => string | undefined): string {
  const typed = form.title.trim();
  if (typed) return typed;
  const first = form.items[0];
  if (!first?.name.trim()) return "";
  return [typeLabel(first.packaging_type_id), first.name.trim()].filter(Boolean).join(" - ").slice(0, 150);
}

export function fromRfq(rfq: Rfq | undefined, start?: Start): Form {
  const deadline = rfq ? cairoInputs(rfq.quote_deadline) : (start?.deadline ?? { date: "", time: "" });
  return {
    title: rfq?.title ?? "",
    description: rfq?.description ?? "",
    delivery_governorate_id: rfq?.delivery_governorate?.id ?? "",
    delivery_address: rfq?.delivery_address ?? "",
    target_delivery_date: rfq?.target_delivery_date ?? "",
    deadline_date: deadline.date,
    deadline_time: deadline.time,
    items: !rfq?.items.length ? [{ ...emptyItem(), packaging_type_id: rfq?.packaging_type?.id ?? "" }] : rfq.items.map((i) => ({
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
      ...detailsOf(i.attributes),
      usual_size: "",
      attributes: i.attributes.filter((a) => !DETAIL_KEYS.some((k) => DETAILS[k] === a.name)).map((a) => ({ ...a })),
    })),
    attachments: (rfq?.attachments ?? []).map((a) => ({
      file_id: a.file_id,
      filename: a.filename,
      size_bytes: a.size_bytes,
      item_position: a.item_position,
    })),
    designs: (rfq?.designs ?? []).map(({ version_id, file_id, name, number }) => ({ version_id, file_id, name, number })),
    contact_name: rfq ? (rfq.contact_name ?? "") : (start?.name ?? ""),
    contact_phone: rfq ? (rfq.contact_phone ?? "") : (start?.phone ?? ""),
  };
}

/** A new request started from a design: its file, type and size are filled in. */
export function fromDesign(design: Handoff, packagingTypeId: string, start?: Start): Form {
  return {
    ...fromRfq(undefined, start),
    title: design.name.length < 3 ? `تصميم ${design.name}` : design.name.slice(0, 150),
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
        shape: design.shape,
      },
    ],
    attachments: design.files.map((f) => ({ file_id: f.id, filename: f.filename, size_bytes: f.size, item_position: null })),
    designs: design.files.slice(0, 1).map((f) => ({ version_id: design.version.id, file_id: f.id, name: design.name, number: design.version.number })),
  };
}

const QUANTITY = /^\d{1,11}(\.\d{1,3})?$/;
const optionalInt = (v: string) => (v.trim() === "" ? null : Number(v));

export type Errors = Record<string, string>;

/** Length, width and height as one text, to compare. */
export const sizeText = (item: Pick<ItemForm, "length_mm" | "width_mm" | "height_mm">) =>
  [item.length_mm, item.width_mm, item.height_mm].join("×");

/** Phones often type Arabic digits: ١٠٠٠ is 1000. */
export const latinDigits = (v: string) =>
  v.replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x660)).replace(/٫/g, ".");

/** 01012345678, with spaces or the country code: what the server accepts. */
const MOBILE = /^(?:\+?20|0020|0)?1[0125]\d{8}$/;

/**
 * Client checks mirror the server (it validates again); returns per-field
 * errors. `sending` adds what a request needs before factories can see it.
 */
export function validate(form: Form, sending = false): Errors {
  const errors: Errors = {};
  const title = form.title.trim();
  // Without a product the request has no name of its own.
  if (title ? title.length < 3 : noItems(form) && !sending) errors.title = "العنوان من 3 إلى 150 حرفاً.";
  if (form.description.length > 4000) errors.description = "الملاحظات 4000 حرف على الأكثر.";
  if ((form.deadline_date === "") !== (form.deadline_time === "")) {
    errors.deadline = "أدخل تاريخ ووقت آخر موعد معاً.";
  } else if (form.deadline_date) {
    const instant = cairoWallToInstant(form.deadline_date, form.deadline_time);
    if (!instant) errors.deadline = "هذا الوقت غير موجود في توقيت القاهرة (تغيير التوقيت الصيفي). اختر وقتاً آخر.";
    // How soon and how late it may be is the server's rule.
    else if (sending && instant.getTime() <= Date.now()) errors.deadline = "الموعد ده عدّى. اختر موعداً جديداً.";
  } else if (sending) {
    errors.deadline = "حدد آخر موعد لاستلام العروض.";
  }
  if (sending) {
    if (!form.delivery_governorate_id) errors.governorate = "اختر محافظة التسليم.";
    if (!form.target_delivery_date) errors.delivery = "حدد تاريخ التسليم المطلوب.";
    else if (form.deadline_date && form.target_delivery_date < form.deadline_date)
      errors.delivery = "تاريخ التسليم لازم يكون بعد آخر موعد للعروض.";
  }
  const phone = form.contact_phone.replace(/[\s()-]/g, "");
  if (phone && !MOBILE.test(phone)) errors.phone = "اكتب رقم موبايل مصري صحيح، مثل 01012345678.";
  if (form.items.length > 50) errors.items = "50 منتجاً على الأكثر.";
  // A draft can be saved before its product; one that was started is finished.
  if (noItems(form) && !sending && title) return errors;
  form.items.forEach((item, i) => {
    const p = `items.${String(i)}`;
    if (!item.name.trim()) errors[`${p}.name`] = "اكتب اسم المنتج.";
    if (!item.packaging_type_id) errors[`${p}.packaging_type_id`] = "اختر نوع التغليف.";
    if (!item.material_id) errors[`${p}.material_id`] = "اختر الخامة، أو «مش متأكد».";
    if (!QUANTITY.test(item.quantity) || Number(item.quantity) <= 0)
      errors[`${p}.quantity`] = "الكمية رقم أكبر من صفر، بثلاث خانات عشرية على الأكثر.";
    const colors = optionalInt(item.colors_count);
    if (colors !== null && (!Number.isInteger(colors) || colors < 0 || colors > 12))
      errors[`${p}.colors_count`] = "عدد الألوان من 0 إلى 12.";
    for (const dim of ["length_mm", "width_mm", "height_mm"] as const) {
      const v = optionalInt(item[dim]);
      if (v !== null && (!Number.isInteger(v) || v < 1 || v > 100000)) errors[`${p}.${dim}`] = "المقاس بالمليمتر من 1 إلى 100000.";
    }
    const names = attributesOf(item).map((a) => a.name.toLowerCase());
    if (new Set(names).size !== names.length || names.some((n) => !n)) errors[`${p}.attributes`] = "لكل خاصية اسم مختلف.";
    else if (names.length > 20) errors[`${p}.attributes`] = "عدد الخصائص كبير. احذف بعضها.";
  });
  return errors;
}

export const STEPS = ["المنتج", "المواصفات", "الملفات والتسليم", "التواصل والمراجعة"] as const;
export const LAST: number = STEPS.length - 1;

/** The step a field is on. */
export function stepOf(key: string): number {
  if (key === "items" || /\.(name|packaging_type_id)$/.test(key)) return 0;
  if (key.startsWith("items.")) return 1;
  return key === "title" || key === "phone" ? 3 : 2;
}

function attributesOf(item: ItemForm): { name: string; value: string }[] {
  return [
    ...DETAIL_KEYS.filter((k) => item[k].trim()).map((k) => ({ name: DETAILS[k], value: item[k].trim() })),
    ...item.attributes.map((a) => ({ name: a.name.trim(), value: a.value.trim() })),
  ];
}

export function toWrite(form: Form, title: string): RfqWrite {
  const instant = form.deadline_date ? cairoWallToInstant(form.deadline_date, form.deadline_time) : null;
  const trimOrNull = (v: string) => (v.trim() ? v.trim() : null);
  const items = noItems(form) ? [] : form.items;
  return {
    title,
    description: form.description,
    packaging_type_id: form.items[0]?.packaging_type_id || null,
    delivery_governorate_id: form.delivery_governorate_id || null,
    delivery_address: trimOrNull(form.delivery_address),
    target_delivery_date: form.target_delivery_date || null,
    quote_deadline: instant ? toCairoIso(instant) : null,
    items: items.map((i) => ({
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
      attributes: attributesOf(i),
    })),
    attachments: form.attachments.map((a) => ({
      file_id: a.file_id,
      ...(a.item_position && items.length > 0 ? { item_position: a.item_position } : {}),
    })),
    // A design goes with its file: removing the file removes the link.
    designs: form.designs
      .filter((d) => form.attachments.some((a) => a.file_id === d.file_id))
      .map(({ version_id, file_id }) => ({ version_id, file_id })),
    contact_name: trimOrNull(form.contact_name),
    contact_phone: trimOrNull(form.contact_phone),
  };
}

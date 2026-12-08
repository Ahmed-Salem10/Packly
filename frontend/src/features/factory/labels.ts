/**
 * Arabic labels for the factory codes the API sends (Phase 4). The server
 * sends codes only; every display string is written here.
 */
export const KIND_LABEL: Record<string, string> = {
  factory: "مصنع",
  distributor: "مورّد / موزع",
};

export const WORKFORCE_LABEL: Record<string, string> = {
  "1_10": "من 1 إلى 10",
  "11_50": "من 11 إلى 50",
  "51_200": "من 51 إلى 200",
  "201_500": "من 201 إلى 500",
  "500_plus": "أكثر من 500",
};

export const OFFERING_LABEL: Record<string, string> = {
  product: "منتج",
  service: "خدمة",
};

/** Completeness items (`GET .../factory/overview`, requirements 6). */
export const ITEM_LABEL: Record<string, string> = {
  basics: "البيانات الأساسية (الاسم والمحافظة ورقم الواتساب والنوع)",
  capability: "منتج أو خدمة واحدة على الأقل",
  coverage: "مناطق التوصيل",
  description: "نبذة عن المصنع",
  city_address: "المدينة والعنوان",
  services: "الخدمات الإضافية",
  gallery: "صورة واحدة على الأقل في المعرض",
};

/** Where each item is resolved, relative to `/o/:orgId/factory`. */
export const ITEM_SCREEN: Record<string, string> = {
  basics: "profile",
  capability: "products",
  coverage: "profile",
  description: "profile",
  city_address: "profile",
  services: "profile",
  gallery: "gallery",
};

/** `complete_<item>`, `add_<item>` and `replace_inactive_values`. */
export function actionLabel(action: string): { text: string; screen: string } {
  if (action === "replace_inactive_values") {
    return { text: "استبدل القيم التي لم تعد متاحة في منتجاتك", screen: "products" };
  }
  const match = /^(complete|add)_(.+)$/.exec(action);
  const item = match?.[2] ?? "";
  const label = ITEM_LABEL[item] ?? item;
  const verb = match?.[1] === "complete" ? "أكمل" : "أضف";
  return { text: `${verb}: ${label}`, screen: ITEM_SCREEN[item] ?? "profile" };
}

export function unitLabel(units: Record<string, { code: string; label_ar: string }[]>, list: string, code: string): string {
  return units[list]?.find((u) => u.code === code)?.label_ar ?? code;
}

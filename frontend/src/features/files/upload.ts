/** Client-side checks before upload; the server checks again and decides. */
export const MAX_UPLOAD_BYTES = 10 * 1_048_576;
export const DOCUMENT_TYPES = ["application/pdf", "image/png", "image/jpeg"] as const;
export const IMAGE_TYPES = ["image/png", "image/jpeg"] as const;
const EXTENSIONS: Record<string, readonly string[]> = {
  "application/pdf": ["pdf"],
  "image/png": ["png"],
  "image/jpeg": ["jpg", "jpeg"],
};

export function acceptFor(types: readonly string[]): string {
  return types.flatMap((t) => (EXTENSIONS[t] ?? []).map((e) => `.${e}`)).join(",");
}

/** An Arabic message when the file cannot be sent, otherwise null. */
export function precheck(file: File, types: readonly string[]): string | null {
  if (file.size === 0) return "الملف فارغ.";
  if (file.size > MAX_UPLOAD_BYTES) return "حجم الملف أكبر من 10 ميجابايت.";
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (!types.some((t) => EXTENSIONS[t]?.includes(ext))) {
    return types.includes("application/pdf")
      ? "نوع الملف غير مسموح. المسموح: PDF أو صور PNG وJPEG."
      : "نوع الملف غير مسموح. المسموح: صور PNG وJPEG.";
  }
  return null;
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${String(bytes)} بايت`;
  if (bytes < 1_048_576) return `${(bytes / 1024).toFixed(0)} كيلوبايت`;
  return `${(bytes / 1_048_576).toFixed(1)} ميجابايت`;
}

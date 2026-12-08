import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";
import { Skeleton } from "../../components/ui";

/**
 * An image from the files API (the bearer token is needed, so no plain src
 * URL). The object URL is cached with the query for the session and freed
 * when the page unloads: at most the gallery's 20 images.
 */
export function ProtectedImage({ orgId, fileId, alt, className }: { orgId: string; fileId: string; alt: string; className?: string }) {
  const url = useQuery({
    queryKey: ["file-content", orgId, fileId],
    queryFn: async () => URL.createObjectURL(await api.files.content(orgId, fileId)),
    staleTime: Infinity,
    gcTime: Infinity,
  });
  if (url.isError) {
    return (
      <span role="img" aria-label={`${alt} (تعذر التحميل)`} className={`grid place-items-center bg-surface-low text-body-sm text-on-surface-variant ${className ?? ""}`}>
        تعذر تحميل الصورة
      </span>
    );
  }
  if (!url.data) return <Skeleton className={className ?? ""} />;
  return <img src={url.data} alt={alt} className={className} />;
}

/** Saves a protected file under its name (staff document download). */
export function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.rel = "noopener";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => {
    URL.revokeObjectURL(url);
  }, 1000);
}

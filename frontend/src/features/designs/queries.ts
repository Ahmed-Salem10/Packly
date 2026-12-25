import { useInfiniteQuery, useQueries, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import type { DesignKind } from "../../api/http";
import { api } from "../../api/http";
import type { Images } from "./draw";
import type { Doc } from "./model";
import { imageIds } from "./model";

export const designsKey = (orgId: string) => ["designs", orgId] as const;
export const designKey = (orgId: string, id: string) => [...designsKey(orgId), "one", id] as const;
export const designImageKey = (orgId: string, fileId: string) => ["design-image", orgId, fileId] as const;

export const versionsKey = (orgId: string, id: string) => [...designsKey(orgId), "versions", id] as const;
export const brandKey = (orgId: string) => ["brand-kit", orgId] as const;
export const uploadsKey = (orgId: string) => ["design-uploads", orgId] as const;

export function useVersions(orgId: string, id: string) {
  return useQuery({ queryKey: versionsKey(orgId, id), queryFn: () => api.designs.versions(orgId, id) });
}
/** A frozen version never changes, so one read is enough. */
export function useVersion(orgId: string, versionId: string) {
  return useQuery({ queryKey: [...designsKey(orgId), "version", versionId], queryFn: () => api.designs.version(orgId, versionId), staleTime: Infinity });
}
export function useDesignStats(orgId: string) {
  return useQuery({ queryKey: [...designsKey(orgId), "stats"], queryFn: () => api.designs.stats(orgId) });
}
export function useBrandKit(orgId: string) {
  return useQuery({ queryKey: brandKey(orgId), queryFn: () => api.brandKit.get(orgId), staleTime: 60_000 });
}
/** Pictures the organization uploaded for designs, newest first. */
export function useUploads(orgId: string) {
  return useInfiniteQuery({
    queryKey: uploadsKey(orgId),
    initialPageParam: "",
    queryFn: ({ pageParam }) => api.files.list(orgId, pageParam),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    select: (data) => ({ ...data, pages: data.pages.map((p) => ({ ...p, items: p.items.filter((f) => f.purpose === "general" && f.content_type.startsWith("image/")) })) }),
  });
}

export function useDesigns(orgId: string, kind: DesignKind = "design") {
  return useInfiniteQuery({
    queryKey: [...designsKey(orgId), "list", kind],
    initialPageParam: "",
    queryFn: ({ pageParam }) => api.designs.list(orgId, pageParam, kind),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useDesign(orgId: string, id: string) {
  return useQuery({
    queryKey: designKey(orgId, id),
    queryFn: () => api.designs.get(orgId, id),
    // The editor owns the document while it is open; each visit reads it afresh.
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
}

/** The design's private pictures, decoded. `missing` counts those that cannot be read. */
export function useDesignImages(orgId: string, doc: Doc): { images: Images; missing: ReadonlySet<string>; loading: boolean } {
  const ids = imageIds(doc);
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: designImageKey(orgId, id),
      queryFn: async () => createImageBitmap(await api.files.content(orgId, id)),
      staleTime: Infinity,
      retry: 1,
    })),
  });
  const failed = ids.filter((_, i) => results[i]?.isError).join();
  const loaded = results.map((r) => (r.data ? "1" : "0")).join("");
  const key = `${ids.join()}|${loaded}`;
  const images = useMemo(
    () => new Map(ids.flatMap((id, i) => (results[i]?.data ? [[id, results[i].data] as const] : []))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key],
  );
  return { images, missing: useMemo(() => new Set(failed ? failed.split(",") : []), [failed]), loading: results.some((r) => r.isPending) };
}

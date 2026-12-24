import { useInfiniteQuery, useQueries, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "../../api/http";
import type { Images } from "./draw";
import type { Doc } from "./model";
import { imageIds } from "./model";

export const designsKey = (orgId: string) => ["designs", orgId] as const;
export const designKey = (orgId: string, id: string) => [...designsKey(orgId), "one", id] as const;
export const designImageKey = (orgId: string, fileId: string) => ["design-image", orgId, fileId] as const;

export function useDesigns(orgId: string) {
  return useInfiniteQuery({
    queryKey: [...designsKey(orgId), "list"],
    initialPageParam: "",
    queryFn: ({ pageParam }) => api.designs.list(orgId, pageParam),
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
export function useDesignImages(orgId: string, doc: Doc): { images: Images; missing: number; loading: boolean } {
  const ids = imageIds(doc);
  const results = useQueries({
    queries: ids.map((id) => ({
      queryKey: designImageKey(orgId, id),
      queryFn: async () => createImageBitmap(await api.files.content(orgId, id)),
      staleTime: Infinity,
      retry: 1,
    })),
  });
  const loaded = results.map((r) => (r.data ? "1" : "0")).join("");
  const key = `${ids.join()}|${loaded}`;
  const images = useMemo(
    () => new Map(ids.flatMap((id, i) => (results[i]?.data ? [[id, results[i].data] as const] : []))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key],
  );
  return { images, missing: results.filter((r) => r.isError).length, loading: results.some((r) => r.isPending) };
}

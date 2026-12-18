import { useQuery } from "@tanstack/react-query";
import type { RfqStatus } from "../../api/http";
import { api } from "../../api/http";

export const rfqsKey = (orgId: string) => ["rfqs", orgId] as const;
export const rfqKey = (orgId: string, id: string) =>
  [...rfqsKey(orgId), "detail", id] as const;

export function useRfqList(orgId: string, status: RfqStatus | "", q: string) {
  return useQuery({
    queryKey: [...rfqsKey(orgId), "list", status, q],
    queryFn: () =>
      api.rfqs.list(orgId, {
        ...(status ? { status } : {}),
        ...(q ? { q } : {}),
      }),
  });
}

export function useRfq(orgId: string, id: string | undefined) {
  return useQuery({
    queryKey: rfqKey(orgId, id ?? "new"),
    queryFn: () => api.rfqs.get(orgId, id ?? ""),
    enabled: id !== undefined,
  });
}

export const suggestionsKey = (orgId: string, rfqId: string) =>
  [...rfqsKey(orgId), "suggestions", rfqId] as const;

/**
 * Factory suggestions of an open RFQ (Phase 6A.6). Only called once the RFQ
 * page has loaded (access established); a 404 means the feature is off and
 * the panel hides. No automatic retry: a 503 is "busy, try again shortly"
 * and each call counts against the per-user quota (60/hour).
 */
export function useFactorySuggestions(orgId: string, rfqId: string, enabled: boolean) {
  return useQuery({
    queryKey: suggestionsKey(orgId, rfqId),
    queryFn: () => api.rfqs.suggestions(orgId, rfqId),
    enabled,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 5 * 60_000,
  });
}

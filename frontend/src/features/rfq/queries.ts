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

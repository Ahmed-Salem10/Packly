import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import type { OrderStatus } from "../../api/http";
import { api } from "../../api/http";

/** Orders of one organization, either party (Step 5.3, E34–E35). */
export const ordersKey = (orgId: string) => ["orders", orgId] as const;
export const orderKey = (orgId: string, id: string) => [...ordersKey(orgId), "detail", id] as const;

export function useOrders(orgId: string, status: OrderStatus | "") {
  return useInfiniteQuery({
    queryKey: [...ordersKey(orgId), "list", status],
    initialPageParam: "",
    queryFn: ({ pageParam }) =>
      api.orders.list(orgId, {
        ...(status ? { status } : {}),
        ...(pageParam ? { after: pageParam } : {}),
      }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });
}

export function useOrder(orgId: string, id: string) {
  return useQuery({
    queryKey: orderKey(orgId, id),
    queryFn: () => api.orders.get(orgId, id),
  });
}

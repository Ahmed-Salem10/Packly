import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import type { OrderStatus, OwnerPeriod } from "../../api/http";
import { api } from "../../api/http";
import { ADMIN_KEY } from "./queries";

const KEY = [...ADMIN_KEY, "activity"] as const;
// Each read is recorded, so none is repeated by itself.
const ONCE = { refetchOnWindowFocus: false, staleTime: 60_000 } as const;

export const PERIODS: { value: OwnerPeriod; label: string }[] = [
  { value: "today", label: "النهارده" },
  { value: "week", label: "7 أيام" },
  { value: "month", label: "30 يوم" },
  { value: "all", label: "الكل" },
];

export function useOverview(period: OwnerPeriod) {
  return useQuery({ queryKey: [...KEY, "overview", period], queryFn: () => api.activity.overview(period), ...ONCE });
}

export function useAllOrders(period: OwnerPeriod, status: OrderStatus | "") {
  return useInfiniteQuery({
    queryKey: [...KEY, "orders", period, status],
    queryFn: ({ pageParam }) => api.activity.orders(period, status, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
    ...ONCE,
  });
}

export function useOrderPath(id: string) {
  return useQuery({ queryKey: [...KEY, "order", id], queryFn: () => api.activity.order(id), enabled: id !== "", ...ONCE });
}

export function useOrganizationActivity(orgId: string) {
  return useQuery({ queryKey: [...KEY, "organization", orgId], queryFn: () => api.activity.organization(orgId), ...ONCE });
}

const DAY = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { timeZone: "Africa/Cairo", day: "numeric", month: "long", year: "numeric" });
export const formatDay = (iso: string | null | undefined): string => (iso ? DAY.format(new Date(iso)) : "—");

/** «يوم», «يومين», «3 أيام», «11 يوم»: how long something has waited. */
export function daysSince(since: string, now: string): string {
  const days = Math.max(1, Math.floor((Date.parse(now) - Date.parse(since)) / 86_400_000));
  return days === 1 ? "يوم" : days === 2 ? "يومين" : days <= 10 ? `${String(days)} أيام` : `${String(days)} يوم`;
}

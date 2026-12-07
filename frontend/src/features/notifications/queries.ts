import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";

/** Everything notification-related, so one invalidation refreshes the bell and the page. */
export const NOTIFICATIONS_KEY = ["me", "notifications"] as const;
export const UNREAD_KEY = [...NOTIFICATIONS_KEY, "unread"] as const;
export const NOTIFICATION_LIST_KEY = [...NOTIFICATIONS_KEY, "list"] as const;
export const PREFERENCES_KEY = ["me", "notification-preferences"] as const;
export const NOTIFICATIONS_PAGE_SIZE = 20;

/** The header bell: polls every 60 s and on focus (design 9.3). */
export function useUnreadCount() {
  return useQuery({
    queryKey: UNREAD_KEY,
    queryFn: api.notifications.unreadCount,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

export function useNotifications() {
  return useInfiniteQuery({
    queryKey: NOTIFICATION_LIST_KEY,
    queryFn: ({ pageParam }) => api.notifications.list(pageParam, NOTIFICATIONS_PAGE_SIZE),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
}

export function usePreferences() {
  return useQuery({ queryKey: PREFERENCES_KEY, queryFn: api.notifications.preferences });
}

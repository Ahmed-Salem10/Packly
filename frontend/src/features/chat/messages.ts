import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import type { OrderMessage, OrderMessagePage } from "../../api/http";
import { api } from "../../api/http";
import { ordersKey } from "../orders/queries";

/** Messages between the two parties of an order. */
const POLL_MS = 5_000;
/** Shorter than the server's "has the conversation open" window (30 seconds). */
const SEEN_MS = 20_000;

const messagesKey = (orgId: string, orderId: string) => [...ordersKey(orgId), "messages", orderId] as const;
const unreadKey = (orgId: string) => [...ordersKey(orgId), "unread"] as const;

/**
 * The page just read added to what is already on screen, by number. When more
 * than a page arrived since, the older ones are dropped, so no gap is shown.
 */
export function mergeMessages(old: OrderMessagePage | undefined, next: OrderMessagePage): OrderMessagePage {
  const last = old?.items.at(-1);
  const first = next.items[0];
  if (!old || !last || !first || first.seq > last.seq + 1) return next;
  const items = new Map<number, OrderMessage>([...old.items, ...next.items].map((m) => [m.seq, m]));
  return {
    ...next,
    has_older: first.seq <= (old.items[0]?.seq ?? 0) ? next.has_older : old.has_older,
    items: [...items.values()].sort((a, b) => a.seq - b.seq),
  };
}

export function useOrderMessages(orgId: string, orderId: string) {
  const client = useQueryClient();
  const key = messagesKey(orgId, orderId);
  const put = (page: OrderMessagePage) => {
    client.setQueryData<OrderMessagePage>(key, (old) => mergeMessages(old, page));
  };
  const messages = useQuery({
    queryKey: key,
    queryFn: async () => {
      const page = await api.orders.messages(orgId, orderId);
      return mergeMessages(client.getQueryData<OrderMessagePage>(key), page);
    },
    // Only while the page is on screen, and only while someone can write.
    refetchInterval: (q) => (q.state.data?.state === "closed" ? false : POLL_MS),
  });
  const older = useMutation({
    mutationFn: async () => {
      const first = messages.data?.items[0]?.seq;
      if (first === undefined) return;
      const page = await api.orders.messages(orgId, orderId, first);
      client.setQueryData<OrderMessagePage>(
        key,
        (now) => now && { ...now, has_older: page.has_older, items: [...page.items, ...now.items.filter((m) => m.seq >= first)] },
      );
    },
  });
  const send = useMutation({
    mutationFn: async ({ body, file }: { body: string; file: File | null }) => {
      const stored = file && (await api.files.upload(orgId, file, "general"));
      return api.orders.sendMessage(orgId, orderId, { body, file_id: stored ? stored.id : null });
    },
    onSuccess: put,
  });
  return { messages, older, send };
}

/** Tells the server the conversation is open here and read up to its end. */
export function useMarkSeen(orgId: string, orderId: string, last: number | undefined) {
  const client = useQueryClient();
  useEffect(() => {
    if (last === undefined) return;
    const mark = () => {
      if (document.visibilityState !== "visible") return;
      void api.orders
        .seenMessages(orgId, orderId, last)
        .then(() => client.invalidateQueries({ queryKey: unreadKey(orgId) }))
        .catch(() => undefined); // the next one says it again
    };
    mark();
    const timer = setInterval(mark, SEEN_MS);
    document.addEventListener("visibilitychange", mark);
    return () => {
      clearInterval(timer);
      document.removeEventListener("visibilitychange", mark);
    };
  }, [client, orgId, orderId, last]);
}

/** This person's unread messages: the menu, the order list and the order. */
export function useUnreadMessages(orgId: string, enabled = true) {
  return useQuery({
    queryKey: unreadKey(orgId),
    queryFn: () => api.orders.unreadMessages(orgId),
    refetchInterval: 30_000,
    enabled,
  });
}

/** The Packly owner's review of a conversation; every page read is recorded. */
export function useReviewedMessages(orderId: string) {
  return useInfiniteQuery({
    queryKey: ["admin", "activity", "messages", orderId],
    queryFn: ({ pageParam }) => api.activity.messages(orderId, pageParam),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => (last.has_older ? last.items[0]?.seq : undefined),
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
}

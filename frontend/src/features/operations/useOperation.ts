import { useQuery } from "@tanstack/react-query";
import type { Operation } from "../../api/http";
import { api } from "../../api/http";

export const operationKey = (id: string) => ["operations", id] as const;

const TERMINAL: ReadonlySet<Operation["status"]> = new Set(["succeeded", "failed", "cancelled"]);

export function isTerminal(status: Operation["status"]): boolean {
  return TERMINAL.has(status);
}

/** Poll delay after `polls` answers: 1 s, growing by half each time, capped at 10 s (design 14). */
export function pollDelay(polls: number): number {
  return Math.min(10_000, Math.round(1_000 * 1.5 ** Math.max(0, polls - 1)));
}

/**
 * Status of a long-running operation (`202 Accepted` + `operation_id`).
 * Polls with backoff and stops at a terminal state; a 404 is final too
 * (the operation is not, or no longer, visible to the caller).
 */
export function useOperation(id: string | null) {
  return useQuery({
    queryKey: operationKey(id ?? "none"),
    queryFn: () => api.operations.get(id as string),
    enabled: id !== null,
    retry: false,
    refetchInterval: (query) => {
      const data = query.state.data;
      if (query.state.status === "error" || (data && isTerminal(data.status))) return false;
      return pollDelay(query.state.dataUpdateCount);
    },
  });
}

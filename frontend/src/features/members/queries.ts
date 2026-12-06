import type { QueryClient } from "@tanstack/react-query";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api, ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { orgKey } from "../organizations/queries";

export const MEMBERS_PAGE_SIZE = 50;

/** Under the organization key, so invalidating the organization refreshes it. */
export const membersKey = (orgId: string) => [...orgKey(orgId), "members"] as const;

export function useMembers(orgId: string) {
  return useInfiniteQuery({
    queryKey: membersKey(orgId),
    queryFn: ({ pageParam }) => api.members.list(orgId, pageParam, MEMBERS_PAGE_SIZE),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
}

/**
 * After a refused member action (design 12.4): re-read what the server says.
 * 403 or 404 `not_found`: the caller's role or membership changed, so the
 * organization (with its member list) and `/v1/me` are refetched and the
 * layout follows. `member_not_found` or 409: only the member list is stale.
 */
export async function refreshAfterMemberError(
  queryClient: QueryClient,
  orgId: string,
  error: unknown,
): Promise<void> {
  if (!(error instanceof ApiError)) return;
  if (error.status === 403 || (error.status === 404 && error.code === "not_found")) {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ME_KEY }),
      queryClient.invalidateQueries({ queryKey: orgKey(orgId) }),
    ]);
  } else if (error.code === "member_not_found" || error.status === 409) {
    await queryClient.invalidateQueries({ queryKey: membersKey(orgId) });
  }
}

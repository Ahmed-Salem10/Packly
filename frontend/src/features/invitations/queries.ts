import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";
import { orgKey } from "../organizations/queries";

export const INVITATIONS_PAGE_SIZE = 50;

/** My invitations: shown in the header badge, `/invitations` and `/welcome`. */
export const MY_INVITATIONS_KEY = ["me", "invitations"] as const;

export function useMyInvitations() {
  return useQuery({
    queryKey: MY_INVITATIONS_KEY,
    queryFn: api.myInvitations.list,
    refetchInterval: 60_000,
    refetchOnWindowFocus: true,
  });
}

/** Under the organization key, so invalidating the organization refreshes it. */
export const orgInvitationsKey = (orgId: string) => [...orgKey(orgId), "invitations"] as const;

export function useOrgInvitations(orgId: string, enabled: boolean) {
  return useInfiniteQuery({
    queryKey: orgInvitationsKey(orgId),
    queryFn: ({ pageParam }) => api.invitations.list(orgId, pageParam, INVITATIONS_PAGE_SIZE),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
    enabled,
  });
}

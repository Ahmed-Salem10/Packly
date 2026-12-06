import { useQuery } from "@tanstack/react-query";
import { api } from "../api/http";
import { useAuth } from "../auth/AuthProvider";

export const ME_KEY = ["me"] as const;

export function useMe() {
  const { status } = useAuth();
  return useQuery({ queryKey: ME_KEY, queryFn: api.me, enabled: status === "signed_in" });
}

/**
 * The signed-in user's id from the `/v1/me` that `Protected` already loaded.
 * Reads the cache only (never fetches); identity, not authority: the server
 * decides every action.
 */
export function useSignedInUserId(): string | null {
  const { data } = useQuery({ queryKey: ME_KEY, queryFn: api.me, enabled: false });
  return data?.user.id ?? null;
}

/**
 * The `/v1/me` that `Protected` already loaded, from the cache only (never
 * fetches). A display hint (for example, staff pages): the server decides.
 */
export function useCachedMe() {
  const { data } = useQuery({ queryKey: ME_KEY, queryFn: api.me, enabled: false });
  return data ?? null;
}

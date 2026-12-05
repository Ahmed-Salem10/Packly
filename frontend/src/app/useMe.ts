import { useQuery } from "@tanstack/react-query";
import { api } from "../api/http";
import { useAuth } from "../auth/AuthProvider";

export const ME_KEY = ["me"] as const;

export function useMe() {
  const { status } = useAuth();
  return useQuery({ queryKey: ME_KEY, queryFn: api.me, enabled: status === "signed_in" });
}

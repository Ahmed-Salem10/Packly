import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";

export const orgKey = (orgId: string) => ["organization", orgId] as const;

export function useOrganization(orgId: string) {
  return useQuery({ queryKey: orgKey(orgId), queryFn: () => api.organizations.get(orgId) });
}

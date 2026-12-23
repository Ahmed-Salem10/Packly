import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";
import { adminOrgKey } from "../admin/queries";

export const controlsKey = (orgId: string) => [...adminOrgKey(orgId), "controls"] as const;
export const subscriptionKey = (orgId: string) => ["subscription", orgId] as const;

export function useControls(orgId: string) {
  return useQuery({ queryKey: controlsKey(orgId), queryFn: () => api.accounts.controls(orgId) });
}

export function useSubscription(orgId: string) {
  return useQuery({ queryKey: subscriptionKey(orgId), queryFn: () => api.accounts.subscription(orgId) });
}

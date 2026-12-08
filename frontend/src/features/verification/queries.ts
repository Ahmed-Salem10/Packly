import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/http";
import { factoryKey } from "../factory/queries";

export const verificationKey = (orgId: string) => [...factoryKey(orgId), "verification"] as const;
export const STAFF_QUEUE_KEY = ["admin", "verification", "queue"] as const;
export const staffRequestKey = (id: string) => ["admin", "verification", "request", id] as const;
export const staffOrgKey = (orgId: string) => ["admin", "verification", "organization", orgId] as const;

export function useVerification(orgId: string) {
  return useQuery({ queryKey: verificationKey(orgId), queryFn: () => api.verification.get(orgId) });
}

/** The staff queue; refreshed every minute so the count in the menu stays current. */
export function useStaffQueue(enabled = true) {
  return useQuery({
    queryKey: STAFF_QUEUE_KEY,
    queryFn: api.staffVerification.queue,
    refetchInterval: 60_000,
    enabled,
  });
}

export function useStaffRequest(id: string) {
  return useQuery({ queryKey: staffRequestKey(id), queryFn: () => api.staffVerification.request(id) });
}

export function useStaffOrganization(orgId: string) {
  return useQuery({
    queryKey: staffOrgKey(orgId),
    queryFn: () => api.staffVerification.organization(orgId),
  });
}

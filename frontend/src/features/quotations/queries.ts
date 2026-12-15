import { useQuery } from "@tanstack/react-query";
import type { RfqInvitationStatusFilter } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { rfqKey } from "../rfq/queries";

/** The buyer's invitations of one RFQ (under the RFQ's own key). */
export const buyerInvitationsKey = (orgId: string, rfqId: string) =>
  [...rfqKey(orgId, rfqId), "invitations"] as const;

export function useBuyerInvitations(orgId: string, rfqId: string) {
  return useQuery({
    queryKey: buyerInvitationsKey(orgId, rfqId),
    queryFn: () => api.rfqs.invitations(orgId, rfqId),
  });
}

export const factoryInvitationsKey = (orgId: string) => ["rfq-invitations", orgId] as const;
export const factoryInvitationKey = (orgId: string, id: string) =>
  [...factoryInvitationsKey(orgId), "detail", id] as const;
export const quotationKey = (orgId: string, id: string) =>
  [...factoryInvitationKey(orgId, id), "quotation"] as const;

export function useFactoryInvitations(orgId: string, status: RfqInvitationStatusFilter | "") {
  return useQuery({
    queryKey: [...factoryInvitationsKey(orgId), "list", status],
    queryFn: () => api.rfqInvitations.list(orgId, status ? { status } : {}),
  });
}

export function useFactoryInvitation(orgId: string, id: string) {
  return useQuery({
    queryKey: factoryInvitationKey(orgId, id),
    queryFn: () => api.rfqInvitations.get(orgId, id),
  });
}

/** The factory's quotation thread, or null before the first draft (404). */
export function useQuotation(orgId: string, id: string, enabled: boolean) {
  return useQuery({
    queryKey: quotationKey(orgId, id),
    enabled,
    queryFn: async () => {
      try {
        return await api.rfqInvitations.quotation(orgId, id);
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) return null;
        throw e;
      }
    },
  });
}

// Step 5.3: the buyer's reads of one RFQ's quotations (E28–E31), under the
// RFQ's key so an award or a close refreshes them with the RFQ.
export const buyerQuotationsKey = (orgId: string, rfqId: string) =>
  [...rfqKey(orgId, rfqId), "quotations"] as const;
export const comparisonKey = (orgId: string, rfqId: string) =>
  [...rfqKey(orgId, rfqId), "comparison"] as const;

export function useBuyerQuotations(orgId: string, rfqId: string, enabled = true) {
  return useQuery({
    queryKey: buyerQuotationsKey(orgId, rfqId),
    enabled,
    queryFn: () => api.rfqs.quotations(orgId, rfqId),
  });
}

export function useBuyerQuotation(orgId: string, rfqId: string, quotationId: string) {
  return useQuery({
    queryKey: [...buyerQuotationsKey(orgId, rfqId), quotationId],
    queryFn: () => api.rfqs.quotation(orgId, rfqId, quotationId),
  });
}

export function useComparison(orgId: string, rfqId: string) {
  return useQuery({
    queryKey: comparisonKey(orgId, rfqId),
    queryFn: () => api.rfqs.comparison(orgId, rfqId),
  });
}

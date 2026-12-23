import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import type { ControlFilter } from "../../api/http";
import { api } from "../../api/http";

/** Staff data (Step 2.7). Opening one organization is recorded by the server. */
export const ADMIN_KEY = ["admin"] as const;

export interface DirectoryFilters {
  type?: "buyer" | "factory" | undefined;
  verified?: boolean | undefined;
  control?: ControlFilter | undefined;
}

export const directoryKey = (filters: DirectoryFilters) => [...ADMIN_KEY, "organizations", filters] as const;
export const adminOrgKey = (orgId: string) => [...ADMIN_KEY, "organization", orgId] as const;

export function useDirectory(filters: DirectoryFilters) {
  return useInfiniteQuery({
    queryKey: directoryKey(filters),
    queryFn: ({ pageParam }) => api.admin.organizations(filters, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
}

/**
 * Detail and members are separate audited reads; they are not refetched on
 * focus so that one visit records one view of each.
 */
export function useAdminOrganization(orgId: string) {
  return useQuery({
    queryKey: [...adminOrgKey(orgId), "detail"],
    queryFn: () => api.admin.organization(orgId),
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
}

export function useAdminMembers(orgId: string) {
  return useInfiniteQuery({
    queryKey: [...adminOrgKey(orgId), "members"],
    queryFn: ({ pageParam }) => api.admin.members(orgId, pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
  });
}

export function useAuditEvents(orgId: string) {
  return useQuery({
    queryKey: [...adminOrgKey(orgId), "events"],
    queryFn: () => api.admin.auditEvents(orgId, null, 20),
  });
}

/** Arabic labels for audit actions (plan 3.1). Unknown actions show as-is. */
export const ACTION_LABEL: Record<string, string> = {
  "organization.created": "إنشاء المنشأة",
  "organization.updated": "تعديل ملف المنشأة",
  "organization.verification_changed": "تغيير حالة التوثيق",
  "invitation.created": "إرسال دعوة",
  "invitation.revoked": "إلغاء دعوة",
  "invitation.accepted": "قبول دعوة",
  "invitation.declined": "رفض دعوة",
  "membership.role_changed": "تغيير صلاحية عضو",
  "membership.removed": "إزالة عضو",
  "membership.left": "مغادرة عضو",
  "ownership.transferred": "نقل الملكية",
  "staff.bootstrapped": "تأسيس فريق Packly",
  "organization.suspended": "إيقاف الحساب",
  "organization.reactivated": "إعادة تشغيل الحساب",
  "organization.rfq_blocked": "منع وصول الطلبات",
  "organization.rfq_unblocked": "السماح بوصول الطلبات",
  "subscription.activated": "تسجيل اشتراك",
  "subscription.cancelled": "إلغاء اشتراك",
  "admin.organization.viewed": "اطلاع فريق Packly على المنشأة",
  "admin.organization.members_viewed": "اطلاع فريق Packly على الأعضاء",
};

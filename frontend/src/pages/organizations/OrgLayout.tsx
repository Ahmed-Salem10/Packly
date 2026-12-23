import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { Outlet, useOutletContext, useParams } from "react-router";
import type { OrganizationDetail } from "../../api/http";
import { ApiError } from "../../api/http";
import { ME_KEY } from "../../app/useMe";
import { RefreshIcon } from "../../components/icons";
import { Button, Card, Notice, Skeleton } from "../../components/ui";
import { rememberOrg } from "../../features/organizations/labels";
import { useOrganization } from "../../features/organizations/queries";
import { messageFor } from "../../lib/messages";
import { NotFoundPage } from "../NotFoundPage";
import { SuspendedPage } from "./SuspendedPage";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** `/o/:orgId/*`. The server checks the membership; this only renders its answer. */
export function OrgLayout() {
  const { orgId = "" } = useParams();
  if (!UUID.test(orgId)) return <NotFoundPage />;
  return <LoadedOrg key={orgId} orgId={orgId} />;
}

function LoadedOrg({ orgId }: { orgId: string }) {
  const queryClient = useQueryClient();
  const org = useOrganization(orgId);
  const notMember = org.error instanceof ApiError && org.error.status === 404;

  useEffect(() => {
    if (org.data) rememberOrg(orgId);
  }, [org.data, orgId]);
  useEffect(() => {
    // Removed, or never a member: refresh the switcher (plan 2.2), show nothing.
    if (notMember) void queryClient.invalidateQueries({ queryKey: ME_KEY });
  }, [notMember, queryClient]);

  // First: after a refetch it replaces an organization that was open.
  if (org.error instanceof ApiError && org.error.code === "organization_suspended") {
    const details = org.error.details as { reason?: unknown } | null;
    const reason = typeof details?.reason === "string" ? details.reason : null;
    return <SuspendedPage reason={reason} onRetry={() => void org.refetch()} />;
  }
  if (org.data) return <Outlet context={org.data} />;
  if (notMember) return <NotFoundPage />;
  if (org.isError) {
    return (
      <div className="flex max-w-xl flex-col gap-4">
        <h1 className="text-headline font-bold">تعذر تحميل المنشأة</h1>
        <Notice
          tone="error"
          action={
            <Button variant="secondary" className="h-9" onClick={() => void org.refetch()}>
              <RefreshIcon size={16} />
              إعادة المحاولة
            </Button>
          }
        >
          {messageFor(org.error)}
        </Notice>
      </div>
    );
  }
  return (
    <div role="status" aria-busy="true" aria-label="جارٍ تحميل المنشأة" className="flex flex-col gap-6">
      <Skeleton className="h-9 w-64" />
      <Card className="flex flex-col gap-4 p-6">
        <Skeleton className="h-5 w-40" />
        <Skeleton className="h-5 w-72" />
        <Skeleton className="h-5 w-56" />
      </Card>
    </div>
  );
}

export function useOrgDetail(): OrganizationDetail {
  return useOutletContext<OrganizationDetail>();
}

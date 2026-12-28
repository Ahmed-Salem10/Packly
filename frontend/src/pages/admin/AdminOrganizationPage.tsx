import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useParams } from "react-router";
import type { AdminOrganizationDetail, AuditEvent } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { useCachedMe } from "../../app/useMe";
import { BackIcon, BadgeCheckIcon, RefreshIcon } from "../../components/icons";
import { Badge, Button, Card, Notice, Skeleton } from "../../components/ui";
import {
  ACTION_LABEL,
  ADMIN_KEY,
  adminOrgKey,
  useAdminMembers,
  useAdminOrganization,
  useAuditEvents,
} from "../../features/admin/queries";
import { ROLE_LABEL, TYPE_LABEL } from "../../features/organizations/labels";
import { messageFor } from "../../lib/messages";
import { NotFoundPage } from "../NotFoundPage";
import { AccountControlsPanel } from "./AccountControlsPanel";
import { OrganizationActivity } from "./activity/OrganizationActivity";
import { StaffOnly } from "./StaffOnly";
import { FactoryVerificationPanel } from "./verification/FactoryVerificationPanel";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

/** `/admin/organizations/:orgId` (Step 2.7 design 6). Opening it is recorded. */
export function AdminOrganizationPage() {
  const { orgId = "" } = useParams();
  if (!UUID.test(orgId)) return <NotFoundPage />;
  return (
    <StaffOnly>
      <Loaded key={orgId} orgId={orgId} />
    </StaffOnly>
  );
}

function Loaded({ orgId }: { orgId: string }) {
  const detail = useAdminOrganization(orgId);
  if (detail.error instanceof ApiError && detail.error.status === 404) return <NotFoundPage />;
  if (detail.isError) {
    return (
      <Notice
        tone="error"
        action={
          <Button variant="secondary" className="h-9" onClick={() => void detail.refetch()}>
            <RefreshIcon size={16} />
            إعادة المحاولة
          </Button>
        }
      >
        {messageFor(detail.error)}
      </Notice>
    );
  }
  if (!detail.data) {
    return (
      <div role="status" aria-busy="true" aria-label="جارٍ تحميل المنشأة" className="flex flex-col gap-4">
        <Skeleton className="h-9 w-64" />
        <Skeleton className="h-32 w-full" />
      </div>
    );
  }
  return <Organization orgId={orgId} detail={detail.data} />;
}

function Organization({ orgId, detail }: { orgId: string; detail: AdminOrganizationDetail }) {
  const org = detail.organization;
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <div className="flex flex-col gap-2">
        <Link to="/admin/organizations" className="flex w-fit items-center gap-1 text-label text-primary hover:underline">
          <BackIcon size={16} />
          المنشآت
        </Link>
        <h1 className="text-headline font-bold">{org.name}</h1>
        <p className="text-body-sm text-on-surface-variant">يُسجَّل اطلاعك على هذه الصفحة وعلى أعضائها في سجل التدقيق.</p>
      </div>
      <Card className="flex flex-col gap-4 p-6">
        <dl className="grid gap-4 sm:grid-cols-2">
          <Field label="النوع">{TYPE_LABEL[org.type]}</Field>
          <Field label="العنوان">{org.address ?? "—"}</Field>
          <Field label="الأعضاء">
            {detail.member_count} (المالكون: {detail.owner_count})
          </Field>
          <Field label="التوثيق">
            {org.verified ? (
              <Badge tone="success">
                <BadgeCheckIcon size={14} />
                موثقة
              </Badge>
            ) : (
              <Badge>غير موثقة</Badge>
            )}
          </Field>
        </dl>
        {/* Phase 4: the legacy switch is for buyers; factories use the workflow. */}
        {org.type === "buyer" && <VerificationControl orgId={orgId} verified={org.verified} />}
      </Card>
      <OrganizationActivity orgId={orgId} type={org.type} />
      <AccountControlsPanel orgId={orgId} name={org.name} type={org.type} />
      {org.type === "factory" && <FactoryVerificationPanel orgId={orgId} />}
      <Members orgId={orgId} />
      <Events orgId={orgId} />
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <dt className="text-body-sm text-on-surface-variant">{label}</dt>
      <dd className="text-label font-semibold">{children}</dd>
    </div>
  );
}

/** Staff member and above only (the server answers 403 to a staff viewer). */
function VerificationControl({ orgId, verified }: { orgId: string; verified: boolean }) {
  const me = useCachedMe();
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const role = me?.staff?.role;
  if (role !== "member" && role !== "owner") return null;
  const toggle = async () => {
    setPending(true);
    setResult(null);
    try {
      const updated = await api.admin.setVerification(orgId, !verified);
      setResult({ tone: "success", text: updated.verified ? "تم توثيق المنشأة." : "أُلغي توثيق المنشأة." });
      queryClient.setQueryData<AdminOrganizationDetail>([...adminOrgKey(orgId), "detail"], (old) =>
        old ? { ...old, organization: { ...old.organization, verified: updated.verified } } : old,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: [...adminOrgKey(orgId), "events"] }),
        queryClient.invalidateQueries({ queryKey: [...ADMIN_KEY, "organizations"] }),
      ]);
    } catch (e) {
      setResult({ tone: "error", text: messageFor(e) });
    } finally {
      setPending(false);
    }
  };
  return (
    <div className="flex flex-col gap-3 border-t border-outline-variant pt-4">
      {result && <Notice tone={result.tone}>{result.text}</Notice>}
      <div>
        <Button variant={verified ? "secondary" : "primary"} loading={pending} onClick={() => void toggle()}>
          {verified ? "إلغاء التوثيق" : "توثيق المنشأة"}
        </Button>
      </div>
    </div>
  );
}

function Members({ orgId }: { orgId: string }) {
  const members = useAdminMembers(orgId);
  return (
    <section aria-label="الأعضاء" className="flex flex-col gap-3">
      <h2 className="text-title font-bold">الأعضاء</h2>
      {members.isPending ? (
        <Skeleton className="h-20 w-full" />
      ) : members.isError ? (
        <Notice tone="error">{messageFor(members.error)}</Notice>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant" aria-label="أعضاء المنشأة">
            {members.data.pages
              .flatMap((p) => p.items)
              .map((m) => (
                <li key={m.user.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="text-label font-semibold">{m.user.name}</span>
                    <span dir="ltr" className="truncate text-start text-body-sm text-on-surface-variant">
                      {m.user.email}
                    </span>
                  </span>
                  <Badge>{ROLE_LABEL[m.role]}</Badge>
                </li>
              ))}
          </ul>
        </Card>
      )}
      {members.hasNextPage && (
        <div>
          <Button variant="secondary" loading={members.isFetchingNextPage} onClick={() => void members.fetchNextPage()}>
            عرض المزيد
          </Button>
        </div>
      )}
    </section>
  );
}

function Events({ orgId }: { orgId: string }) {
  const events = useAuditEvents(orgId);
  return (
    <section aria-label="آخر الأحداث" className="flex flex-col gap-3">
      <h2 className="text-title font-bold">آخر الأحداث</h2>
      {events.isPending ? (
        <Skeleton className="h-20 w-full" />
      ) : events.isError ? (
        <Notice tone="error">{messageFor(events.error)}</Notice>
      ) : events.data.items.length === 0 ? (
        <Card className="p-6">
          <p className="text-body text-on-surface-variant">لا توجد أحداث.</p>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant" aria-label="سجل التدقيق">
            {events.data.items.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center gap-3 px-5 py-3">
                <span className="flex-1 text-label font-semibold">{describe(e)}</span>
                <time dateTime={e.occurred_at} dir="ltr" className="text-body-sm tabular-nums text-on-surface-variant">
                  {e.occurred_at.slice(0, 16).replace("T", " ")}
                </time>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </section>
  );
}

function describe(e: AuditEvent): string {
  const label = ACTION_LABEL[e.action] ?? e.action;
  if (e.action === "organization.verification_changed") {
    return `${label}: ${e.metadata.verified === true ? "موثقة" : "غير موثقة"}`;
  }
  return label;
}

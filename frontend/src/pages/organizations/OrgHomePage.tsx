import { Link, useLocation } from "react-router";
import type { OrganizationDetail } from "../../api/http";
import { SettingsIcon } from "../../components/icons";
import { Badge, Card, Notice, buttonClass } from "../../components/ui";
import { ROLE_LABEL, TYPE_LABEL } from "../../features/organizations/labels";
import { FactoryDashboard } from "../factory/FactoryDashboard";
import { BuyerOverview } from "./BuyerOverview";
import { useOrgDetail } from "./OrgLayout";
import { VerifiedBadge } from "./VerifiedBadge";

/** Organization home: identity and your role; buyers also get their overview. */
export function OrgHomePage() {
  const detail = useOrgDetail();
  const { organization: org, role, member_count } = detail;
  const location = useLocation();
  const created = (location.state as { created?: boolean } | null)?.created === true;
  // Phase 4: factory organizations get the factory dashboard (requirements 6).
  if (org.type === "factory") return <FactoryDashboard created={created} />;
  return (
    <div className={org.type === "buyer" ? "flex flex-col gap-4" : "flex max-w-5xl flex-col gap-6"}>
      {org.type === "buyer" ? <BuyerOverview detail={detail} created={created} /> : <Identity detail={detail} created={created} />}
      <Card className="p-6">
        <dl className="grid gap-5 sm:grid-cols-3">
          <div className="flex flex-col gap-1">
            <dt className="text-body-sm text-on-surface-variant">صلاحيتك</dt>
            <dd className="text-label font-semibold">{ROLE_LABEL[role]}</dd>
          </div>
          <div className="flex flex-col gap-1">
            <dt className="text-body-sm text-on-surface-variant">عدد الأعضاء</dt>
            <dd className="text-label font-semibold tabular-nums">{member_count}</dd>
          </div>
          <div className="flex flex-col gap-1">
            <dt className="text-body-sm text-on-surface-variant">العنوان</dt>
            <dd className="text-label font-semibold break-words">
              {org.address ?? <span className="font-normal text-on-surface-variant">لم يُضف عنوان بعد</span>}
            </dd>
          </div>
        </dl>
      </Card>
      {!org.verified && (
        <p className="text-body-sm text-on-surface-variant">
          التوثيق يتم بواسطة فريق Packly، وستظهر شارة «موثقة» عند اكتماله.
        </p>
      )}
    </div>
  );
}

function Identity({ detail: { organization: org }, created }: { detail: OrganizationDetail; created: boolean }) {
  return (
    <>
      {created && <Notice tone="success">تم إنشاء المنشأة، وأنت مالكها.</Notice>}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2">
          <h1 className="text-headline font-bold break-words sm:text-display">{org.name}</h1>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone="primary">{TYPE_LABEL[org.type]}</Badge>
            <VerifiedBadge verified={org.verified} />
          </div>
        </div>
        <Link to={`/o/${org.id}/settings`} className={buttonClass("secondary")}>
          <SettingsIcon size={18} />
          ملف المنشأة
        </Link>
      </div>
    </>
  );
}

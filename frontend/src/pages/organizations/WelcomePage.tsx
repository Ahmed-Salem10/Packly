import { Link } from "react-router";
import { useMe } from "../../app/useMe";
import { BuildingIcon, FactoryIcon, PlusIcon } from "../../components/icons";
import { Badge, Card, buttonClass } from "../../components/ui";
import { ROLE_LABEL, TYPE_LABEL } from "../../features/organizations/labels";
import { MyInvitationsList } from "../invitations/MyInvitations";

export function WelcomePage() {
  const { data: me } = useMe();
  if (!me) return null;
  const firstName = me.user.name.trim().split(/\s+/)[0] ?? me.user.name;
  const empty = me.memberships.length === 0;
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">أهلاً {firstName}</h1>
        <p className="text-body text-on-surface-variant">
          {empty
            ? "ابدأ بإنشاء منشأتك على Packly. يمكنك الانتماء إلى أكثر من منشأة والتبديل بينها في أي وقت."
            : "المنشآت التي تنتمي إليها وصلاحيتك في كل منها."}
        </p>
      </div>
      <MyInvitationsList compact />
      {empty ? (
        <Card className="flex flex-col gap-5 p-6">
          <h2 className="text-title font-bold">لا تنتمي إلى أي منشأة بعد</h2>
          <ul className="grid gap-3 sm:grid-cols-2">
            <li className="flex items-start gap-3 rounded-control bg-surface-low p-4">
              <BuildingIcon size={22} className="mt-0.5 shrink-0 text-primary" />
              <span className="text-body text-on-surface-variant">
                <strong className="text-on-surface">مشتري / علامة تجارية</strong>: تطلب منتجات التغليف من المصانع.
              </span>
            </li>
            <li className="flex items-start gap-3 rounded-control bg-surface-low p-4">
              <FactoryIcon size={22} className="mt-0.5 shrink-0 text-primary" />
              <span className="text-body text-on-surface-variant">
                <strong className="text-on-surface">مصنع</strong>: ينتج التغليف ويستقبل الطلبات.
              </span>
            </li>
          </ul>
          <div>
            <Link to="/organizations/new" className={buttonClass()}>
              <PlusIcon size={18} />
              إنشاء منشأة
            </Link>
          </div>
        </Card>
      ) : (
        <>
          <Card className="overflow-hidden">
            <ul className="divide-y divide-outline-variant">
              {me.memberships.map((m) => (
                <li key={m.organization.id}>
                  <Link
                    to={`/o/${m.organization.id}`}
                    className="flex items-center gap-3 px-5 py-4 hover:bg-surface-low"
                  >
                    <span className="grid size-10 shrink-0 place-items-center rounded-control bg-surface-low text-on-surface-variant">
                      {m.organization.type === "factory" ? <FactoryIcon size={20} /> : <BuildingIcon size={20} />}
                    </span>
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate text-label font-semibold">{m.organization.name}</span>
                      <span className="text-body-sm text-on-surface-variant">{TYPE_LABEL[m.organization.type]}</span>
                    </span>
                    <Badge>{ROLE_LABEL[m.role]}</Badge>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
          <div>
            <Link to="/organizations/new" className={buttonClass("secondary")}>
              <PlusIcon size={18} />
              منشأة جديدة
            </Link>
          </div>
        </>
      )}
    </div>
  );
}

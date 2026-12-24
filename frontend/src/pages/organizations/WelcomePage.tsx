import { Link, Navigate } from "react-router";
import { useMe } from "../../app/useMe";
import { BuildingIcon, FactoryIcon, PlusIcon } from "../../components/icons";
import { Card, buttonClass } from "../../components/ui";
import { MyInvitationsList } from "../invitations/MyInvitations";

/** Only for someone with no organization yet; everyone else, and Packly's team, goes straight in. */
export function WelcomePage() {
  const { data: me } = useMe();
  if (!me) return null;
  if (me.memberships.length > 0 || me.staff) return <Navigate to="/" replace />;
  const firstName = me.user.name.trim().split(/\s+/)[0] ?? me.user.name;
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">أهلاً {firstName}</h1>
        <p className="text-body text-on-surface-variant">
          ابدأ بإنشاء منشأتك على Packly. لكل صاحب علامة تجارية منشأة واحدة، ويمكنك دعوة فريقك إليها.
        </p>
      </div>
      <MyInvitationsList compact />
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
    </div>
  );
}

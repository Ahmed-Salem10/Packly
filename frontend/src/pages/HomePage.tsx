import { useMe } from "../app/useMe";
import { BuildingIcon } from "../components/icons";
import { Card } from "../components/ui";

const ROLE_LABEL = { owner: "مالك", member: "عضو", viewer: "مشاهدة فقط" } as const;
const TYPE_LABEL = { buyer: "مشتري / علامة تجارية", factory: "مصنع", staff: "فريق Packly" } as const;

export function HomePage() {
  const { data: me } = useMe();
  if (!me) return null;
  const firstName = me.user.name.trim().split(/\s+/)[0] ?? me.user.name;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-1">
        <h1 className="text-headline font-bold">أهلاً {firstName}</h1>
        <p className="text-body text-on-surface-variant">المنشآت التي تنتمي إليها وصلاحيتك في كل منها.</p>
      </div>
      {me.memberships.length === 0 ? (
        <Card className="flex flex-col items-start gap-3 p-6">
          <span className="grid size-11 place-items-center rounded-control bg-primary-container text-primary">
            <BuildingIcon size={22} />
          </span>
          <h2 className="text-title font-bold">لا تنتمي إلى أي منشأة بعد</h2>
          <p className="max-w-prose text-body text-on-surface-variant">
            المنشأة هي حساب شركتك على Packly، سواء كانت علامة تجارية تشتري التغليف أو مصنعاً ينتجه.
          </p>
        </Card>
      ) : (
        <Card className="overflow-hidden">
          <ul className="divide-y divide-outline-variant">
            {me.memberships.map((m) => (
              <li key={m.organization.id} className="flex items-center gap-3 px-5 py-4">
                <span className="grid size-10 shrink-0 place-items-center rounded-control bg-surface-low text-on-surface-variant">
                  <BuildingIcon size={20} />
                </span>
                <div className="flex min-w-0 flex-1 flex-col">
                  <span className="truncate text-label font-semibold">{m.organization.name}</span>
                  <span className="text-body-sm text-on-surface-variant">{TYPE_LABEL[m.organization.type]}</span>
                </div>
                <span className="rounded-full bg-surface-low px-2.5 py-0.5 text-label-sm font-semibold text-on-surface-variant">
                  {ROLE_LABEL[m.role]}
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
    </div>
  );
}

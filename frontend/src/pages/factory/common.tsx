import type { ReactNode } from "react";
import { ApiError } from "../../api/http";
import { RefreshIcon } from "../../components/icons";
import { Button, Card, Notice, Skeleton } from "../../components/ui";
import { messageFor } from "../../lib/messages";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";

/** Factory screens exist for factory organizations only (the server checks too). */
export function FactoryOnly({ children }: { children: ReactNode }) {
  const { organization } = useOrgDetail();
  if (organization.type !== "factory") return <NotFoundPage />;
  return <>{children}</>;
}

export function PageTitle({
  title,
  description,
  action,
  icon,
}: {
  title: string;
  description?: string;
  action?: ReactNode;
  icon?: ReactNode;
}) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="flex min-w-0 items-center gap-3">
        {icon}
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-headline font-bold break-words sm:text-display">{title}</h1>
          {description && <p className="text-body text-on-surface-variant">{description}</p>}
        </div>
      </div>
      {action}
    </div>
  );
}

export function LoadError({ error, onRetry }: { error: unknown; onRetry: () => void }) {
  return (
    <Notice
      tone="error"
      action={
        <Button variant="secondary" className="h-9" onClick={onRetry}>
          <RefreshIcon size={16} />
          إعادة المحاولة
        </Button>
      }
    >
      {messageFor(error)}
    </Notice>
  );
}

export function LoadingCard({ label, lines = 3 }: { label: string; lines?: number }) {
  return (
    <Card className="flex flex-col gap-3 p-6">
      <div role="status" aria-busy="true" aria-label={label} className="flex flex-col gap-3">
        {Array.from({ length: lines }, (_, i) => (
          <Skeleton key={i} className={i === 0 ? "h-5 w-40" : "h-4 w-full"} />
        ))}
      </div>
    </Card>
  );
}

/** A write lost a race: the screen reloads what the server has (J2). */
export function isStale(e: unknown): boolean {
  return e instanceof ApiError && (e.code === "version_mismatch" || e.code === "verification_state_changed");
}

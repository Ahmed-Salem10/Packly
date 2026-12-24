import { BadgeCheckIcon } from "../../components/icons";
import { Badge } from "../../components/ui";

export function VerifiedBadge({ verified }: { verified: boolean }) {
  return verified ? (
    <Badge tone="success">
      <BadgeCheckIcon size={14} />
      موثقة
    </Badge>
  ) : (
    <Badge tone="warning">غير موثقة</Badge>
  );
}

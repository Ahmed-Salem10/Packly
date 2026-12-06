import type { Role } from "../../api/http";
import { Badge } from "../../components/ui";
import { ROLE_LABEL } from "../organizations/labels";

/** The member's role, in the Arabic terms of O10. */
export function RoleBadge({ role }: { role: Role }) {
  return <Badge tone={role === "owner" ? "primary" : "neutral"}>{ROLE_LABEL[role]}</Badge>;
}

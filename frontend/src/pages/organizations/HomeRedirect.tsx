import { Navigate } from "react-router";
import { useMe } from "../../app/useMe";
import { lastOrg } from "../../features/organizations/labels";

/** `/`: the organization opened last (if still a member), else the first, else welcome. */
export function HomeRedirect() {
  const { data: me } = useMe();
  if (!me) return null;
  const ids = me.memberships.map((m) => m.organization.id);
  const remembered = lastOrg();
  const target = remembered !== null && ids.includes(remembered) ? remembered : ids[0];
  return <Navigate to={target === undefined ? "/welcome" : `/o/${target}`} replace />;
}

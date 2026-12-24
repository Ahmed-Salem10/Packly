import { Navigate } from "react-router";
import { useMe } from "../../app/useMe";
import { lastOrg } from "../../features/organizations/labels";

/** `/`: the organization opened last (if still a member), else the first. Without one: the admin pages for Packly's team, else welcome. */
export function HomeRedirect() {
  const { data: me } = useMe();
  if (!me) return null;
  const ids = me.memberships.map((m) => m.organization.id);
  const remembered = lastOrg();
  const target = remembered !== null && ids.includes(remembered) ? remembered : ids[0];
  const none = me.staff ? "/admin/organizations" : "/welcome";
  return <Navigate to={target === undefined ? none : `/o/${target}`} replace />;
}

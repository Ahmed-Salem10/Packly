import { useQuery } from "@tanstack/react-query";
import type { OrgType } from "../api/http";
import { api } from "../api/http";
import { BuildingIcon, FactoryIcon } from "./icons";
import { cx } from "./ui";

/**
 * An organization's logo beside its name, or the icon of its type. Decorative:
 * the name is always next to it. `viewerOrgId` is the buyer looking at a
 * factory of the directory; without it the reader is a member.
 */
export function OrgLogo({
  orgId,
  fileId,
  type,
  viewerOrgId,
  iconSize = 20,
  className,
}: {
  orgId: string;
  fileId: string | null | undefined;
  type: OrgType;
  viewerOrgId?: string | undefined;
  iconSize?: number;
  className?: string;
}) {
  const image = useQuery({
    queryKey: ["file-content", orgId, fileId],
    enabled: Boolean(fileId),
    queryFn: async () =>
      URL.createObjectURL(
        await (viewerOrgId
          ? api.directoryLogo(viewerOrgId, orgId, fileId ?? "")
          : api.files.content(orgId, fileId ?? "")),
      ),
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
  });
  return (
    <span
      aria-hidden="true"
      className={cx(
        "grid shrink-0 place-items-center overflow-hidden",
        // White in both themes: logos are drawn for a light background.
        image.data ? "border border-outline-variant bg-white" : "bg-primary-container text-on-primary-container",
        className,
      )}
    >
      {image.data ? (
        <img src={image.data} alt="" className="size-full object-contain" />
      ) : type === "factory" ? (
        <FactoryIcon size={iconSize} />
      ) : (
        <BuildingIcon size={iconSize} />
      )}
    </span>
  );
}

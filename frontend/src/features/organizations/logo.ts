import type { QueryClient } from "@tanstack/react-query";
import type { OrganizationDetail } from "../../api/http";
import { api } from "../../api/http";
import { orgKey } from "./queries";

const SIDE = 512;

/**
 * The picture at the size a logo is shown, as PNG (transparency is kept, and
 * the photo's metadata is not). A browser that cannot do it sends the file as
 * it is; the server checks the type and the size either way.
 */
export async function shrinkLogo(file: File): Promise<File> {
  try {
    const image = await createImageBitmap(file);
    const scale = Math.min(1, SIDE / Math.max(image.width, image.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(image.width * scale));
    canvas.height = Math.max(1, Math.round(image.height * scale));
    canvas.getContext("2d")?.drawImage(image, 0, 0, canvas.width, canvas.height);
    image.close();
    const blob = await new Promise<Blob | null>((done) => { canvas.toBlob(done, "image/png"); });
    return blob ? new File([blob], "logo.png", { type: "image/png" }) : file;
  } catch {
    return file;
  }
}

/** Uploads `file` as the organization's logo; null removes the logo. */
export async function saveLogo(queryClient: QueryClient, orgId: string, file: File | null): Promise<void> {
  const fileId = file ? (await api.files.upload(orgId, file, "logo")).id : null;
  const { logo_file_id } = await api.organizations.setLogo(orgId, fileId);
  queryClient.setQueryData<OrganizationDetail>(
    orgKey(orgId),
    (d) => d && { ...d, organization: { ...d.organization, logo_file_id } },
  );
}

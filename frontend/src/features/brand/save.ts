import type { BrandKitContent } from "../../api/http";
import { api } from "../../api/http";
import type { Brand } from "./draft";
import type { Look } from "./starter";
import { PACKS } from "./packs";
import { readyFile } from "./ready";
import { logoFile, lookOf, nameOf, packaging } from "./starter";

/** What a failed attempt already stored, so trying again never doubles it. */
export interface Progress {
  orgId?: string;
  designId?: string;
  logoId?: string;
  picture?: { id: string; filename: string; size: number };
}

const MOST_COLORS = 24;
const MOST_LOGOS = 12;
/** Adds the brand to the kit; what the team already chose stays. */
export function mergeKit(kit: BrandKitContent, look: Look, logoId: string): BrandKitContent {
  const colors = [...kit.colors];
  for (const [name, color] of [["الأساسي", look.base], ["المساعد", look.accent], ["الكلام", look.ink]] as const)
    if (colors.length < MOST_COLORS && !colors.some((c) => c.color === color)) colors.push({ name, color });
  return {
    ...kit,
    colors,
    heading_font: kit.heading_font ?? look.face,
    logos: kit.logos.length < MOST_LOGOS && !kit.logos.some((l) => l.file_id === logoId) ? [...kit.logos, { name: look.name, file_id: logoId }] : kit.logos,
  };
}

/** Says which packaging it is: a request carries this name to the factories. */
export const titleOf = (brand: Brand) => `${nameOf(brand)} - ${PACKS[brand.pack].name}`;

/** The brand as a Studio design and in the brand kit; returns the design's id. */
export async function saveBrand(orgId: string, brand: Brand, progress: Progress): Promise<string> {
  const look = lookOf(brand);
  progress.designId ??= (await api.designs.create(orgId, titleOf(brand), packaging(look, brand.pack))).id;
  progress.logoId ??= (await api.files.upload(orgId, await logoFile(look), "general")).id;
  const { version, kit } = await api.brandKit.get(orgId);
  await api.brandKit.save(orgId, version, mergeKit(kit, look, progress.logoId));
  if (brand.ready && brand.quantity !== null && !progress.picture) {
    const stored = await api.files.upload(orgId, await readyFile(brand.ready, look), "rfq");
    progress.picture = { id: stored.id, filename: stored.filename, size: stored.size_bytes };
  }
  return progress.designId;
}

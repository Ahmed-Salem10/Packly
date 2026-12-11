import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "../../api/http";

export const factoryKey = (orgId: string) => ["factory", orgId] as const;
export const profileKey = (orgId: string) => [...factoryKey(orgId), "profile"] as const;
export const overviewKey = (orgId: string) => [...factoryKey(orgId), "overview"] as const;
export const capabilitiesKey = (orgId: string) => [...factoryKey(orgId), "capabilities"] as const;
export const galleryKey = (orgId: string) => [...factoryKey(orgId), "gallery"] as const;

/** The profile, or `null` before the basics are saved (404 `factory_profile_missing`). */
export function useFactoryProfile(orgId: string) {
  return useQuery({
    queryKey: profileKey(orgId),
    queryFn: async () => {
      try {
        return await api.factory.profile(orgId);
      } catch (e) {
        if (e instanceof ApiError && e.code === "factory_profile_missing") return null;
        throw e;
      }
    },
  });
}

export function useOverview(orgId: string) {
  return useQuery({ queryKey: overviewKey(orgId), queryFn: () => api.factory.overview(orgId) });
}

export function useCapabilities(orgId: string, enabled = true) {
  return useQuery({
    queryKey: capabilitiesKey(orgId),
    queryFn: () => api.factory.capabilities(orgId),
    enabled,
  });
}

export function useGallery(orgId: string, enabled = true) {
  return useQuery({ queryKey: galleryKey(orgId), queryFn: () => api.factory.gallery(orgId), enabled });
}

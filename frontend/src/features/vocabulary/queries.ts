import { useQuery } from "@tanstack/react-query";
import type { Vocabulary, VocabularyItem } from "../../api/http";
import { api } from "../../api/http";

export const VOCABULARY_KEY = ["vocabulary"] as const;

/** Active values of every list, cached for the session (staff changes are rare). */
export function useVocabulary() {
  return useQuery({ queryKey: VOCABULARY_KEY, queryFn: api.vocabulary, staleTime: 10 * 60_000 });
}

export function valuesOf(vocabulary: Vocabulary | undefined, list: string): VocabularyItem[] {
  return vocabulary?.lists[list] ?? [];
}

/** Staff-managed lists (the governorate list is read-only, TD-2). */
export const LIST_LABEL: Record<string, string> = {
  packaging_type: "أنواع التغليف",
  product_type: "أنواع المنتجات",
  material: "الخامات",
  printing_method: "طرق الطباعة",
  finish: "التشطيبات",
  service: "الخدمات",
  governorate: "المحافظات",
};
export const EDITABLE_LISTS = [
  "packaging_type",
  "product_type",
  "material",
  "printing_method",
  "finish",
  "service",
] as const;

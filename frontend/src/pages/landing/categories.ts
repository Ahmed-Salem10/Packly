/**
 * The packaging types of the vocabulary (list `packaging_type`) shown on the
 * landing page, with their Arabic labels from the vocabulary seed (the type's
 * label or an alias). Each is drawn by `CategoryArt`: the page uses only
 * Packly's own drawings, no photographs (their rights could not be verified).
 */
export const CATEGORIES = [
  { type: "box", label: "علب كرتون" },
  { type: "bag", label: "أكياس ورقية" },
  { type: "cup", label: "أكواب" },
  { type: "food_wrap", label: "ورق تغليف غذائي" },
  { type: "flexible_packaging", label: "تغليف مرن" },
] as const;
export type Category = (typeof CATEGORIES)[number];

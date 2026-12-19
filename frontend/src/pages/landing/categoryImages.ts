/**
 * Landing-page packaging carousel: the cards and the photograph each shows.
 *
 * Every card belongs to a packaging type of the Packly vocabulary (list
 * `packaging_type`, seeded in packly/migrations/versions/
 * f1a7c3e9b2d4_vocabulary.py), and its label is that type's Arabic label or
 * one of its seeded aliases. Nothing here is a category Packly does not source.
 * A type has more than one card only when the photographs show visibly
 * different products (e.g. a mailer box, a window carton, tuck-end cartons).
 *
 * Images live in `public/images/landing/categories/` as `<card id>.webp`
 * (400x400, WebP): to replace a photograph, overwrite that file and update
 * its entry in IMAGE_SOURCES. A card always has a photograph: a type with no
 * suitable photograph has no card, never a placeholder
 * (CategoryCarousel.test.tsx checks every type has one).
 *
 * RIGHTS: NONE of these photographs is known to be licensed for commercial
 * use. They are design-portfolio / mockup images supplied as references; each
 * needs a licence from its owner or a replacement (Packly's own or licensed
 * photography) before the landing page goes to production. See IMAGE_SOURCES.
 */

export const CATEGORY_IMAGE_DIR = "/images/landing/categories";

/** The packaging types of the vocabulary (list `packaging_type`). */
export const PACKAGING_TYPES = ["box", "bag", "cup", "food_wrap", "flexible_packaging"] as const;
export type PackagingType = (typeof PACKAGING_TYPES)[number];

export type CategoryCard = {
  /** Also the image file name: `${id}.webp`. */
  id: string;
  type: PackagingType;
  label: string;
};

// Labels from the vocabulary seed (type label or alias).
const LABEL = {
  box: "علب كرتون", // alias of `box` (every box pictured is cardboard)
  bag: "أكياس ورقية", // alias of `bag`
  cup: "أكواب", // `cup` (the cups pictured are plastic, so not the "paper cups" alias)
  food_wrap: "ورق تغليف غذائي",
  flexible_packaging: "تغليف مرن",
} satisfies Record<PackagingType, string>;

const card = (type: PackagingType, n: number): CategoryCard => ({ id: `${type}-${String(n)}`, type, label: LABEL[type] });

/** Display order: one of each type first, then the other distinct products. */
export const CATEGORY_CARDS: readonly CategoryCard[] = [
  card("box", 1),
  card("bag", 1),
  card("cup", 1),
  card("food_wrap", 1),
  card("flexible_packaging", 1),
  card("box", 2),
  card("food_wrap", 2),
  card("box", 3),
];

export type ImageRights =
  /** A commercial mockup sold by its author: a licence must be bought, or the image replaced. */
  | "purchase-required"
  /** A portfolio / mockup image of unknown ownership: permission or replacement needed. */
  | "unverified";

/**
 * Where each card's image comes from (square crop + resize only; the
 * originals stay unchanged in design-references/Product Category Carousel (Tabs)/)
 * and what is needed before production use.
 */
export const IMAGE_SOURCES: Record<string, { source: string; shows: string; rights: ImageRights }> = {
  "box-1": { source: "20.jpg", shows: "stacked printed corrugated mailer boxes (Haliwah design)", rights: "unverified" },
  "box-2": {
    source: "Delicious Chocolate Chip Cookies in Creative Window Box.jpg",
    shows: "folding carton with a display window",
    rights: "unverified",
  },
  "box-3": { source: "23.jpg", shows: "printed tuck-end product cartons (Pittu design)", rights: "unverified" },
  "bag-1": {
    source: "BRAND KIT_ Gift Bag Mock Up ~ SAINT Jewelry ~  Available for Purchase.jpg",
    shows: "paper gift bag with rope handles",
    rights: "purchase-required",
  },
  "cup-1": {
    source: "Sound The Roasters - Coffee and Bakery Brand Identity.jpg",
    shows: "printed clear plastic cold-drink cups with lids",
    rights: "unverified",
  },
  "food_wrap-1": { source: "17.jpg", shows: "printed bakery wrapping paper with bread", rights: "unverified" },
  "food_wrap-2": {
    source: "Deli Bakery Packaging Branding Design Cozy Appetizing Modern Clean branding design.jpg",
    shows: "printed paper sandwich wraps (Znüni design)",
    rights: "unverified",
  },
  "flexible_packaging-1": {
    source: "25.jpg",
    shows: "printed stand-up pouches and bar wrappers (Good Grain design)",
    rights: "unverified",
  },
};

export function imageSrc(item: CategoryCard): string {
  return `${CATEGORY_IMAGE_DIR}/${item.id}.webp`;
}

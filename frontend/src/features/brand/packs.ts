import type { Doc, Product } from "../designs/model";
import type { Brand } from "./draft";

export type PackCode = Brand["pack"];
export interface Pack {
  name: string;
  /** What Studio, the brand kit and a request know it as. */
  product: Product;
  structure: string;
  /** A usual size to start from; the buyer changes it in Studio. */
  size: [length: number, width: number, height: number];
  angle: [yaw: number, pitch: number];
  /** The part of its height that is a lid. */
  lid?: number;
}
const BOX: Pack["angle"] = [-0.5, 0.2];
const FLAT: Pack["angle"] = [-0.42, 0.6];
const ROUND: Pack["angle"] = [0, 0.16];

export const PACKS: Record<PackCode, Pack> = {
  box: { name: "علبة منتج", product: "product_box", structure: "tuck", size: [90, 90, 125], angle: BOX },
  serum: { name: "علبة سيروم", product: "product_box", structure: "tuck", size: [48, 48, 135], angle: BOX },
  perfume: { name: "علبة عطر", product: "product_box", structure: "tuck", size: [85, 50, 125], angle: BOX },
  jewel: { name: "علبة إكسسوار", product: "product_box", structure: "tuck", size: [95, 40, 95], angle: BOX },
  gift: { name: "علبة هدايا", product: "product_box", structure: "tuck", size: [220, 110, 220], angle: BOX, lid: 0.16 },
  shoe: { name: "علبة جزم", product: "product_box", structure: "tuck", size: [330, 210, 125], angle: BOX, lid: 0.3 },
  soap: { name: "جراب صابون", product: "product_box", structure: "sleeve", size: [70, 34, 95], angle: BOX },
  mailer: { name: "علبة أونلاين", product: "pizza_box", structure: "hinged", size: [300, 220, 80], angle: FLAT },
  shipping: { name: "كرتونة شحن", product: "shipping_box", structure: "flaps", size: [300, 220, 200], angle: BOX },
  pizza: { name: "علبة بيتزا", product: "pizza_box", structure: "hinged", size: [320, 320, 45], angle: FLAT },
  burger: { name: "علبة برجر", product: "pizza_box", structure: "hinged", size: [120, 120, 75], angle: FLAT, lid: 0.48 },
  sandwich_box: { name: "علبة سندوتش", product: "pizza_box", structure: "hinged", size: [230, 110, 70], angle: FLAT, lid: 0.46 },
  cake: { name: "علبة تورتة", product: "pizza_box", structure: "hinged", size: [240, 240, 120], angle: FLAT, lid: 0.22 },
  sweets: { name: "علبة حلويات", product: "pizza_box", structure: "hinged", size: [240, 180, 60], angle: FLAT },
  sandwich: { name: "ورق سندوتش", product: "food_wrap", structure: "sheet", size: [300, 200, 10], angle: [-0.5, 0.42] },
  wrap: { name: "ورق تغليف", product: "food_wrap", structure: "sheet", size: [350, 260, 10], angle: [-0.3, 0.85] },
  bag: { name: "شنطة كبيرة", product: "paper_bag", structure: "rope", size: [260, 110, 310], angle: BOX },
  bag_small: { name: "شنطة صغيرة", product: "paper_bag", structure: "rope", size: [160, 80, 190], angle: BOX },
  takeaway: { name: "شنطة دليفري", product: "paper_bag", structure: "flat_handle", size: [260, 150, 280], angle: BOX },
  bakery: { name: "كيس ورق", product: "paper_bag", structure: "no_handle", size: [140, 80, 250], angle: BOX },
  pouch: { name: "كيس واقف", product: "pouch", structure: "stand_up", size: [160, 70, 230], angle: ROUND },
  coffee_pouch: { name: "كيس بن", product: "pouch", structure: "zip", size: [130, 80, 250], angle: ROUND },
  sachet: { name: "كيس صغير", product: "pouch", structure: "flat", size: [110, 20, 150], angle: ROUND },
  cup: { name: "كوب قهوة", product: "paper_cup", structure: "lid", size: [90, 60, 112], angle: ROUND },
  cup_large: { name: "كوب كبير", product: "paper_cup", structure: "lid", size: [95, 62, 150], angle: ROUND },
  cup_small: { name: "كوب إسبريسو", product: "paper_cup", structure: "open", size: [68, 50, 66], angle: [0, 0.3] },
};

interface Sells {
  name: string;
  /** The small line under the name, in the name's own script. */
  arabic: string;
  latin: string;
  packs: PackCode[];
}
export const SELLS: Record<Brand["sells"], Sells> = {
  sandwiches: { name: "سندوتشات", arabic: "سندوتشات طازة", latin: "Fresh sandwiches", packs: ["sandwich", "sandwich_box", "takeaway", "cup_large", "wrap"] },
  burger: { name: "برجر", arabic: "برجر على أصوله", latin: "Burgers", packs: ["burger", "takeaway", "cup_large", "wrap"] },
  pizza: { name: "بيتزا", arabic: "بيتزا من الفرن", latin: "Oven pizza", packs: ["pizza", "takeaway", "cup_large", "wrap"] },
  bakery: { name: "مخبوزات", arabic: "مخبوزات كل يوم", latin: "Daily bakery", packs: ["bakery", "sweets", "wrap", "takeaway"] },
  cakes: { name: "تورت وكيك", arabic: "كيك وتورت", latin: "Cake studio", packs: ["cake", "sweets", "bag"] },
  sweets: { name: "حلويات", arabic: "حلويات وشوكولاتة", latin: "Sweets & chocolate", packs: ["sweets", "gift", "bag_small", "sachet"] },
  coffee: { name: "قهوة", arabic: "قهوة مختصة", latin: "Specialty coffee", packs: ["cup", "coffee_pouch", "cup_small", "bag_small"] },
  juice: { name: "عصاير", arabic: "عصاير فريش", latin: "Fresh juice", packs: ["cup_large", "takeaway", "pouch"] },
  restaurant: { name: "مطعم وأكل بيتي", arabic: "أكل بيتي", latin: "Home kitchen", packs: ["takeaway", "sandwich_box", "cup_large", "wrap"] },
  snacks: { name: "تسالي ومكسرات", arabic: "تسالي ومكسرات", latin: "Nuts & snacks", packs: ["pouch", "sachet", "gift", "bag_small"] },
  spices: { name: "عطارة وتوابل", arabic: "توابل وأعشاب", latin: "Spices & herbs", packs: ["pouch", "sachet", "box"] },
  tea: { name: "شاي وأعشاب", arabic: "شاي وأعشاب", latin: "Fine tea", packs: ["box", "pouch", "cup", "sachet"] },
  care: { name: "سكين كير", arabic: "عناية بالبشرة", latin: "Skin care", packs: ["serum", "box", "bag_small", "sachet"] },
  perfume: { name: "عطور", arabic: "عطور", latin: "Parfum", packs: ["perfume", "bag_small", "gift"] },
  makeup: { name: "مكياج", arabic: "مكياج", latin: "Beauty", packs: ["jewel", "serum", "bag_small", "mailer"] },
  soap: { name: "صابون", arabic: "صابون طبيعي", latin: "Natural soap", packs: ["soap", "gift", "bag_small"] },
  clothes: { name: "لبس", arabic: "أزياء", latin: "Clothing", packs: ["bag", "mailer", "sachet"] },
  shoes: { name: "جزم", arabic: "أحذية", latin: "Footwear", packs: ["shoe", "bag", "mailer"] },
  bags: { name: "شنط", arabic: "شنط", latin: "Handbags", packs: ["gift", "bag", "mailer"] },
  jewelry: { name: "إكسسوارات", arabic: "إكسسوارات", latin: "Jewelry", packs: ["jewel", "bag_small", "mailer"] },
  candles: { name: "شموع", arabic: "شموع معطرة", latin: "Scented candles", packs: ["box", "gift", "bag_small"] },
  gifts: { name: "هدايا", arabic: "هدايا", latin: "Gift studio", packs: ["gift", "bag", "mailer"] },
  flowers: { name: "ورد", arabic: "ورد وهدايا", latin: "Flower studio", packs: ["bag", "wrap", "gift"] },
  home: { name: "ديكور وبيت", arabic: "ديكور للبيت", latin: "Home objects", packs: ["shipping", "gift", "bag"] },
  kids: { name: "أطفال", arabic: "كل حاجة للأطفال", latin: "Little ones", packs: ["gift", "mailer", "bag_small"] },
  pets: { name: "حيوانات أليفة", arabic: "للأصحاب الأليفة", latin: "Pet goods", packs: ["pouch", "mailer", "bag_small"] },
  books: { name: "كتب ومكتبيات", arabic: "كتب وورق", latin: "Books & paper", packs: ["mailer", "bag", "gift"] },
  tech: { name: "إكسسوارات موبايل", arabic: "إكسسوارات موبايل", latin: "Mobile gear", packs: ["jewel", "mailer", "sachet"] },
  store: { name: "متجر أونلاين", arabic: "متجر أونلاين", latin: "Online store", packs: ["mailer", "shipping", "bag", "sachet"] },
};
export const GROUPS: [string, Brand["sells"][]][] = [
  ["أكل ومشروبات", ["sandwiches", "burger", "pizza", "restaurant", "bakery", "cakes", "sweets", "coffee", "juice", "tea", "snacks", "spices"]],
  ["جمال وعناية", ["care", "perfume", "makeup", "soap"]],
  ["أزياء", ["clothes", "shoes", "bags", "jewelry"]],
  ["بيت وهدايا", ["candles", "gifts", "flowers", "home", "kids", "books"]],
  ["أونلاين وغيره", ["store", "tech", "pets"]],
];
/** What suits the trade first, then everything else. */
export function packsFor(sells: Brand["sells"]): PackCode[] {
  const first = SELLS[sells].packs;
  return [...first, ...(Object.keys(PACKS) as PackCode[]).filter((p) => !first.includes(p))];
}
export const sizeOf = ({ size: [length_mm, width_mm, height_mm] }: Pack): Doc["size"] => ({ length_mm, width_mm, height_mm });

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
  /** The part at its foot that the name stays clear of. */
  foot?: number;
  /** What it feels like, where that is not plain paper or board. */
  feel?: "cloth" | "film";
  /** Plastic: only the ink is printed, and what is inside shows. */
  glass?: true;
  dark?: true;
  /** Slim: less of its print is seen at once. */
  slim?: true;
}
const BOX: Pack["angle"] = [-0.5, 0.2];
const FLAT: Pack["angle"] = [-0.42, 0.6];
const ROUND: Pack["angle"] = [0, 0.16];
const BAG: Pack["angle"] = [-0.36, 0.12];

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
  cup_clear: { name: "كوب شفاف", product: "paper_cup", structure: "lid", size: [95, 60, 130], angle: ROUND, glass: true },
  cup_dome: { name: "كوب بغطا قبة", product: "paper_cup", structure: "lid", size: [95, 60, 120], angle: ROUND, glass: true },
  cup_u: { name: "كوب شفاف مدوّر", product: "paper_cup", structure: "lid", size: [92, 74, 118], angle: ROUND, glass: true },
  cup_frost: { name: "كوب بلاستيك مطفي", product: "paper_cup", structure: "lid", size: [90, 72, 135], angle: ROUND, glass: true },
  cup_square: { name: "كوب مربع", product: "paper_cup", structure: "open", size: [82, 66, 125], angle: [-0.5, 0.2], glass: true },
  cup_paw: { name: "كوب مخلب القطة", product: "paper_cup", structure: "lid", size: [92, 74, 125], angle: ROUND, glass: true },
  cup_torch: { name: "كوب طويل مسحوب", product: "paper_cup", structure: "open", size: [92, 46, 168], angle: ROUND, glass: true },
  cup_black: { name: "كوب أسود", product: "paper_cup", structure: "open", size: [90, 70, 125], angle: ROUND, glass: true, dark: true },
  can_latte: { name: "كانز آيس كوفي", product: "paper_cup", structure: "lid", size: [66, 62, 165], angle: ROUND, glass: true, dark: true, slim: true },
  can_matcha: { name: "كانز ماتشا فراولة", product: "paper_cup", structure: "lid", size: [66, 62, 165], angle: ROUND, glass: true, dark: true, slim: true },
  can_orange: { name: "كانز عصير برتقال", product: "paper_cup", structure: "lid", size: [66, 62, 165], angle: ROUND, glass: true, dark: true, slim: true },
  can_berry: { name: "كانز عصير توت", product: "paper_cup", structure: "lid", size: [66, 62, 165], angle: ROUND, glass: true, dark: true, slim: true },
  cup_cold: { name: "كوب ورق بشاليمو", product: "paper_cup", structure: "lid", size: [90, 60, 140], angle: ROUND },
  cup_ripple: { name: "كوب مضلّع", product: "paper_cup", structure: "lid", size: [88, 58, 108], angle: ROUND },
  cup_double: { name: "كوب طبقتين", product: "paper_cup", structure: "open", size: [88, 58, 108], angle: [0, 0.24] },
  cup_sleeve: { name: "جراب كوب", product: "paper_cup", structure: "open", size: [82, 73, 56], angle: ROUND },
  carrier: { name: "حامل كوبين", product: "product_box", structure: "open_top", size: [200, 105, 50], angle: BOX },
  ice_cream: { name: "كوب آيس كريم", product: "paper_cup", structure: "open", size: [96, 74, 62], angle: [0, 0.3] },
  dessert: { name: "كوب حلو بغطا", product: "paper_cup", structure: "lid", size: [110, 84, 70], angle: [0, 0.24] },
  soup: { name: "علبة شوربة", product: "paper_cup", structure: "lid", size: [115, 92, 98], angle: [0, 0.24] },
  bowl: { name: "طبق سلطة", product: "paper_cup", structure: "open", size: [165, 128, 62], angle: [0, 0.42] },
  bowl_lid: { name: "طبق بغطا شفاف", product: "paper_cup", structure: "lid", size: [150, 118, 60], angle: [0, 0.36] },
  bowl_square: { name: "طبق مربع", product: "product_box", structure: "open_top", size: [170, 170, 62], angle: [-0.5, 0.42] },
  deli: { name: "علبة شفافة مدوّرة", product: "paper_cup", structure: "lid", size: [117, 98, 72], angle: [0, 0.3], glass: true },
  noodle: { name: "علبة نودلز", product: "product_box", structure: "tuck", size: [105, 90, 118], angle: BOX },
  takeaway_box: { name: "علبة تيك أواي", product: "product_box", structure: "tuck", size: [165, 130, 88], angle: [-0.46, 0.34] },
  meal_box: { name: "علبة وجبة", product: "pizza_box", structure: "hinged", size: [215, 200, 80], angle: [-0.42, 0.62] },
  fries: { name: "علبة بطاطس", product: "product_box", structure: "open_top", size: [108, 48, 125], angle: [-0.24, 0.16] },
  bag_film: { name: "شنطة بلاستيك", product: "paper_bag", structure: "flat_handle", size: [250, 90, 300], angle: [-0.34, 0.12] },
  yogurt: { name: "كوب زبادي", product: "paper_cup", structure: "lid", size: [85, 66, 75], angle: [0, 0.26] },
  gable: { name: "علبة بيد", product: "product_box", structure: "tuck", size: [170, 105, 150], angle: BOX, lid: 0.38 },
  dropper: { name: "إزازة سيروم", product: "paper_cup", structure: "lid", size: [40, 40, 82], angle: ROUND },
  pump: { name: "إزازة بمضخة", product: "paper_cup", structure: "lid", size: [64, 64, 150], angle: ROUND },
  cream_jar: { name: "برطمان كريم", product: "paper_cup", structure: "lid", size: [72, 72, 46], angle: [0, 0.3] },
  tube: { name: "تيوب كريم", product: "pouch", structure: "flat", size: [56, 40, 155], angle: ROUND },
  perfume_bottle: { name: "إزازة عطر", product: "product_box", structure: "tuck", size: [72, 34, 88], angle: [-0.4, 0.16], glass: true },
  lipstick: { name: "علبة روج", product: "product_box", structure: "tuck", size: [27, 27, 88], angle: BOX },
  drawer: { name: "علبة درج", product: "product_box", structure: "tuck", size: [130, 95, 50], angle: [-0.5, 0.5] },
  magnet: { name: "علبة مغناطيس", product: "product_box", structure: "tuck", size: [230, 170, 85], angle: [-0.45, 0.42] },
  ribbon_box: { name: "علبة بشريط", product: "product_box", structure: "tuck", size: [180, 170, 130], angle: [-0.45, 0.34], lid: 0.26 },
  hat_box: { name: "علبة مدوّرة", product: "paper_cup", structure: "lid", size: [180, 180, 130], angle: [0, 0.3], lid: 0.2 },
  flower_box: { name: "علبة ورد", product: "paper_cup", structure: "open", size: [170, 150, 140], angle: [0, 0.26] },
  tin: { name: "علبة صفيح", product: "paper_cup", structure: "lid", size: [78, 78, 112], angle: ROUND, lid: 0.14 },
  jar: { name: "برطمان", product: "paper_cup", structure: "lid", size: [84, 84, 105], angle: ROUND },
  candle_jar: { name: "برطمان شمعة", product: "paper_cup", structure: "open", size: [82, 82, 92], angle: [0, 0.22] },
  dust_bag: { name: "شنطة قماش", product: "paper_bag", structure: "no_handle", size: [210, 70, 270], angle: [-0.2, 0.12] },
  ribbon_bag: { name: "شنطة بشريط", product: "paper_bag", structure: "rope", size: [220, 100, 260], angle: BOX },
  poly: { name: "كيس شحن", product: "pouch", structure: "flat", size: [260, 45, 330], angle: [-0.22, 0.12] },
  bouquet: { name: "ورق بوكيه", product: "food_wrap", structure: "sheet", size: [500, 500, 10], angle: [0, 0.3] },
  hang_box: { name: "علبة بتعليقة", product: "product_box", structure: "tuck", size: [90, 30, 150], angle: BOX },
  diecut_bag: { name: "شنطة بلاستيك بفتحة يد", product: "paper_bag", structure: "die_cut", size: [280, 80, 360], angle: BAG, lid: 0.24, feel: "film" },
  wave_bag: { name: "شنطة بلاستيك بإيد موجة", product: "paper_bag", structure: "die_cut", size: [290, 80, 350], angle: BAG, lid: 0.26, feel: "film" },
  tshirt_bag: { name: "كيس سوبرماركت", product: "paper_bag", structure: "die_cut", size: [270, 120, 430], angle: BAG, lid: 0.36, feel: "film" },
  frost_bag: { name: "شنطة بلاستيك شفافة", product: "paper_bag", structure: "flat_handle", size: [280, 90, 310], angle: BAG, lid: 0.12, glass: true },
  tote: { name: "توت باج قماش", product: "paper_bag", structure: "flat_handle", size: [330, 90, 340], angle: BAG, feel: "cloth" },
  market_tote: { name: "شنطة سوق قماش", product: "paper_bag", structure: "flat_handle", size: [360, 180, 330], angle: BOX, feel: "cloth" },
  jute_bag: { name: "شنطة خيش", product: "paper_bag", structure: "flat_handle", size: [360, 170, 300], angle: BOX, feel: "cloth" },
  felt_bag: { name: "شنطة لباد", product: "paper_bag", structure: "flat_handle", size: [330, 150, 300], angle: BOX, feel: "cloth" },
  rope_tote: { name: "شنطة قماش بحبل", product: "paper_bag", structure: "rope", size: [360, 140, 310], angle: BOX, lid: 0.12, feel: "cloth" },
  zip_tote: { name: "شنطة قماش بسوستة", product: "paper_bag", structure: "flat_handle", size: [340, 150, 300], angle: BOX, feel: "cloth" },
  fold_tote: { name: "شنطة بتتطبق", product: "paper_bag", structure: "die_cut", size: [330, 100, 430], angle: BAG, lid: 0.34, feel: "cloth" },
  boutique: { name: "شنطة بوتيك عريضة", product: "paper_bag", structure: "rope", size: [340, 120, 270], angle: BOX },
  rope_bag: { name: "شنطة بحبل نازل", product: "paper_bag", structure: "rope", size: [310, 110, 225], angle: BOX, lid: 0.4 },
  drape_bag: { name: "شنطة بشريط نازل", product: "paper_bag", structure: "rope", size: [300, 110, 235], angle: BOX, lid: 0.42 },
  trim_bag: { name: "شنطة بحواف وفيونكة", product: "paper_bag", structure: "rope", size: [300, 105, 235], angle: BOX, lid: 0.42 },
  bow_bag: { name: "شنطة بحبل طويل وفيونكة", product: "paper_bag", structure: "rope", size: [270, 120, 200], angle: BOX, lid: 0.3 },
  knot_bag: { name: "شنطة بشريط معقود", product: "paper_bag", structure: "die_cut", size: [260, 110, 195], angle: BOX, lid: 0.32 },
  slot_bag: { name: "شنطة كرتون بفتحة إيد", product: "paper_bag", structure: "die_cut", size: [260, 90, 225], angle: BOX, lid: 0.26 },
  slot_box: { name: "شنطة أكل بفتحة إيد", product: "paper_bag", structure: "die_cut", size: [230, 130, 185], angle: BOX, lid: 0.28 },
  bar_bag: { name: "شنطة بحبل قصير", product: "paper_bag", structure: "rope", size: [280, 130, 210], angle: BOX, lid: 0.16 },
  sos_bag: { name: "كيس ورق مفتوح", product: "paper_bag", structure: "no_handle", size: [180, 110, 300], angle: BOX, lid: 0.1 },
  twist_bag: { name: "شنطة كرافت بإيد مبرومة", product: "paper_bag", structure: "rope", size: [240, 120, 300], angle: BOX },
  cake_bag: { name: "شنطة تورت وبيتزا", product: "paper_bag", structure: "rope", size: [330, 220, 260], angle: BOX, lid: 0.08, foot: 0.06 },
  v_bag: { name: "كيس صيدلية", product: "paper_bag", structure: "no_handle", size: [180, 70, 290], angle: BAG, lid: 0.08 },
  flat_pouch: { name: "كيس ورق مسطح", product: "paper_bag", structure: "no_handle", size: [150, 40, 210], angle: BAG, lid: 0.08 },
  dori_bag: { name: "شنطة بحبل حرير", product: "paper_bag", structure: "rope", size: [230, 100, 300], angle: BOX, lid: 0.12 },
  loop_bag: { name: "شنطة بإيد شريط", product: "paper_bag", structure: "rope", size: [300, 110, 240], angle: BOX, lid: 0.2 },
  cooler_bag: { name: "شنطة حافظة للحرارة", product: "paper_bag", structure: "flat_handle", size: [300, 210, 250], angle: BOX, feel: "cloth" },
  lunch_bag: { name: "شنطة لانش", product: "paper_bag", structure: "flat_handle", size: [230, 150, 190], angle: BOX, feel: "cloth" },
  paper_mailer: { name: "ظرف شحن ورق", product: "pouch", structure: "flat", size: [250, 30, 340], angle: BAG, lid: 0.17 },
  padded_mailer: { name: "ظرف مبطّن", product: "pouch", structure: "flat", size: [230, 60, 310], angle: BAG, lid: 0.15 },
  envelope: { name: "ظرف عريض", product: "pouch", structure: "flat", size: [340, 24, 240], angle: BAG, lid: 0.29 },
  handle_mailer: { name: "كيس شحن بإيد", product: "paper_bag", structure: "die_cut", size: [290, 80, 370], angle: BAG, lid: 0.2, feel: "film" },
  carrier_two: { name: "حامل إزازتين", product: "product_box", structure: "open_top", size: [170, 90, 150], angle: BOX },
  carrier_four: { name: "حامل 4 أزايز", product: "product_box", structure: "open_top", size: [170, 170, 150], angle: BOX },
  carrier_six: { name: "حامل 6 أزايز", product: "product_box", structure: "open_top", size: [230, 155, 150], angle: BOX },
  bottle_bag: { name: "شنطة إزازة", product: "paper_bag", structure: "rope", size: [115, 95, 350], angle: BOX },
  bottle_tote: { name: "شنطة قماش لإزازتين", product: "paper_bag", structure: "flat_handle", size: [200, 110, 270], angle: BOX, feel: "cloth" },
  produce_bag: { name: "كيس خضار شفاف", product: "paper_bag", structure: "die_cut", size: [270, 170, 380], angle: BAG, lid: 0.22, foot: 0.4, glass: true },
  produce_roll: { name: "رول أكياس", product: "paper_bag", structure: "no_handle", size: [230, 60, 280], angle: [-0.42, 0.2], lid: 0.1, glass: true },
  greens_bag: { name: "كيس خضرة مقفول", product: "pouch", structure: "flat", size: [250, 90, 270], angle: BAG, glass: true, dark: true },
  net_sack: { name: "شيكارة شبك", product: "pouch", structure: "flat", size: [150, 10, 110], angle: [-0.16, 0.12] },
  net_bag: { name: "كيس شبك قطن", product: "pouch", structure: "flat", size: [120, 10, 120], angle: [-0.16, 0.12] },
  window_bag: { name: "كيس ورق بشباك", product: "paper_bag", structure: "no_handle", size: [230, 130, 320], angle: BOX, foot: 0.38 },
  wicket_bags: { name: "أكياس معلّقة", product: "paper_bag", structure: "no_handle", size: [230, 60, 320], angle: [-0.4, 0.14], lid: 0.12, glass: true },
  zip_clear: { name: "شنطة شفافة بسوستة", product: "paper_bag", structure: "no_handle", size: [270, 90, 210], angle: BAG, glass: true },
  apparel_box: { name: "علبة هدوم بغطا", product: "pizza_box", structure: "hinged", size: [340, 250, 85], angle: FLAT, lid: 0.42 },
  open_box: { name: "علبة مفتوحة بغطا", product: "pizza_box", structure: "hinged", size: [280, 210, 70], angle: [-0.45, 0.34] },
  band_box: { name: "علبة بشريط عريض", product: "pizza_box", structure: "hinged", size: [280, 220, 95], angle: FLAT, lid: 0.4 },
  garment_bag: { name: "جراب بدل", product: "paper_bag", structure: "no_handle", size: [580, 60, 980], angle: [-0.24, 0.06], lid: 0.24, feel: "cloth" },
  garment_cover: { name: "غطا هدوم شفاف", product: "paper_bag", structure: "no_handle", size: [580, 70, 980], angle: [-0.16, 0.06], lid: 0.16, glass: true, dark: true },
  egg_box: { name: "كرتونة بيض بيد", product: "product_box", structure: "open_top", size: [165, 110, 72], angle: BOX },
  milk_carton: { name: "كرتونة لبن", product: "product_box", structure: "tuck", size: [78, 78, 165], angle: BOX },
  juice_box: { name: "علبة عصير بشفاطة", product: "product_box", structure: "tuck", size: [66, 46, 125], angle: BOX },
  milk_bottle: { name: "إزازة لبن", product: "paper_cup", structure: "lid", size: [80, 80, 85], angle: ROUND },
  yogurt_drink: { name: "إزازة زبادي", product: "paper_cup", structure: "lid", size: [62, 62, 125], angle: ROUND, lid: 0.36 },
  water_bottle: { name: "إزازة مية", product: "paper_cup", structure: "lid", size: [66, 66, 72], angle: ROUND },
  oil_bottle: { name: "إزازة زيت", product: "paper_cup", structure: "lid", size: [72, 72, 125], angle: ROUND },
  sauce_bottle: { name: "إزازة صوص", product: "paper_cup", structure: "lid", size: [70, 70, 135], angle: ROUND },
  cleaner_jug: { name: "جركن منظف", product: "pouch", structure: "flat", size: [140, 85, 130], angle: BAG },
  spray_bottle: { name: "بخاخ", product: "paper_cup", structure: "lid", size: [82, 82, 140], angle: ROUND },
  pill_bottle: { name: "برطمان فيتامينات", product: "paper_cup", structure: "lid", size: [68, 68, 82], angle: ROUND },
  deodorant: { name: "مزيل عرق", product: "paper_cup", structure: "lid", size: [50, 50, 82], angle: ROUND },
  food_can: { name: "علبة محفوظات", product: "paper_cup", structure: "lid", size: [76, 76, 98], angle: [0, 0.24] },
  honey_jar: { name: "برطمان عسل", product: "paper_cup", structure: "lid", size: [82, 82, 52], angle: [-0.14, 0.16] },
  clip_jar: { name: "برطمان بقفل", product: "paper_cup", structure: "lid", size: [92, 92, 62], angle: ROUND },
  pail: { name: "جردل صفيح", product: "paper_cup", structure: "lid", size: [165, 165, 155], angle: ROUND },
  bucket: { name: "جردل فراخ", product: "paper_cup", structure: "open", size: [185, 140, 170], angle: [0, 0.24] },
  paper_tube: { name: "علبة أسطوانة", product: "paper_cup", structure: "lid", size: [86, 86, 175], angle: ROUND },
  hex_box: { name: "علبة سداسية", product: "paper_cup", structure: "lid", size: [150, 150, 85], angle: [-0.2, 0.4] },
  pyramid_box: { name: "علبة هرم", product: "product_box", structure: "tuck", size: [150, 150, 165], angle: [-0.4, 0.14], lid: 0.4 },
  pillow_box: { name: "علبة مخدة", product: "pizza_box", structure: "hinged", size: [190, 120, 45], angle: [-0.42, 0.85] },
  petal_box: { name: "علبة بتقفل زي الوردة", product: "paper_cup", structure: "lid", size: [170, 170, 80], angle: [0, 0.5] },
  handle_box: { name: "علبة بيد شريط", product: "pizza_box", structure: "hinged", size: [240, 190, 110], angle: FLAT },
  choco_box: { name: "علبة شوكولاتة", product: "product_box", structure: "open_top", size: [85, 16, 155], angle: [-0.36, 0.14] },
  window_box: { name: "علبة بشباك", product: "product_box", structure: "tuck", size: [150, 50, 200], angle: BOX, foot: 0.47 },
  display_box: { name: "علبة عرض للمحل", product: "product_box", structure: "open_top", size: [220, 140, 80], angle: BOX },
  wood_box: { name: "صندوق خشب", product: "pizza_box", structure: "hinged", size: [140, 170, 80], angle: FLAT },
  cloth_wrap: { name: "لفة قماش", product: "product_box", structure: "tuck", size: [180, 180, 115], angle: BOX, feel: "cloth" },
  fruit_tray: { name: "طبق فاكهة بجراب", product: "pizza_box", structure: "hinged", size: [135, 150, 80], angle: FLAT },
  meal_sleeve: { name: "وجبة بجراب", product: "pizza_box", structure: "hinged", size: [140, 160, 48], angle: FLAT },
  chips: { name: "كيس شيبسي", product: "pouch", structure: "flat", size: [190, 85, 270], angle: BAG, feel: "film" },
  choco_bar: { name: "باكت شوكولاتة", product: "pouch", structure: "flat", size: [175, 26, 72], angle: [-0.24, 0.12], feel: "film" },
  big_sack: { name: "شيكارة كبيرة", product: "pouch", structure: "flat", size: [300, 130, 440], angle: BAG },
  spout_pouch: { name: "كيس بغطا", product: "pouch", structure: "stand_up", size: [140, 75, 200], angle: BAG, feel: "film" },
  drink_pouch: { name: "كيس عصير بشفاطة", product: "pouch", structure: "stand_up", size: [110, 60, 155], angle: BAG, feel: "film" },
  stick_packs: { name: "أصابع سكر وقهوة", product: "pouch", structure: "flat", size: [42, 18, 160], angle: [-0.12, 0.12], feel: "film" },
  blister: { name: "كارت بغطا شفاف", product: "pouch", structure: "flat", size: [110, 10, 180], angle: BAG, lid: 0.1, foot: 0.48 },
  wax_wrap: { name: "ورق بونبون", product: "pouch", structure: "flat", size: [150, 55, 60], angle: [-0.2, 0.12], feel: "film" },
};

interface Sells {
  name: string;
  /** The small line under the name, in the name's own script. */
  arabic: string;
  latin: string;
  packs: PackCode[];
}
export const SELLS: Record<Brand["sells"], Sells> = {
  sandwiches: { name: "سندوتشات", arabic: "سندوتشات طازة", latin: "Fresh sandwiches", packs: ["sandwich", "slot_box", "sandwich_box", "takeaway", "cup_cold", "sos_bag", "twist_bag", "fries", "wrap", "lunch_bag", "tshirt_bag", "cooler_bag", "sauce_bottle", "juice_box", "bucket"] },
  burger: { name: "برجر", arabic: "برجر على أصوله", latin: "Burgers", packs: ["burger", "takeaway", "cup_cold", "fries", "bucket", "twist_bag", "sos_bag", "meal_box", "wrap", "cooler_bag", "tshirt_bag", "meal_sleeve"] },
  pizza: { name: "بيتزا", arabic: "بيتزا من الفرن", latin: "Oven pizza", packs: ["pizza", "takeaway", "cup_cold", "fries", "wrap", "cake_bag", "cooler_bag", "tshirt_bag"] },
  bakery: { name: "مخبوزات", arabic: "مخبوزات كل يوم", latin: "Daily bakery", packs: ["bakery", "slot_box", "sweets", "window_bag", "takeaway", "sos_bag", "cake_bag", "gable", "cup", "wrap", "tote", "tshirt_bag", "window_box", "handle_box"] },
  cakes: { name: "تورت وكيك", arabic: "كيك وتورت", latin: "Cake studio", packs: ["cake", "slot_box", "gable", "bag", "dessert", "cake_bag", "hat_box", "cup_ripple", "sweets", "handle_box", "window_box", "petal_box"] },
  sweets: { name: "حلويات", arabic: "حلويات وشوكولاتة", latin: "Sweets & chocolate", packs: ["sweets", "trim_bag", "tin", "choco_box", "bag_small", "choco_bar", "dessert", "gift", "ice_cream", "ribbon_box", "sachet", "pillow_box", "wax_wrap", "display_box", "pyramid_box", "hex_box", "window_box", "petal_box"] },
  coffee: { name: "قهوة", arabic: "قهوة مختصة", latin: "Specialty coffee", packs: ["cup", "slot_bag", "can_latte", "bag_small", "cup_clear", "sos_bag", "twist_bag", "coffee_pouch", "can_matcha", "cup_ripple", "cup_double", "cup_sleeve", "carrier", "cup_small", "tote", "bottle_bag", "stick_packs", "paper_tube", "milk_carton"] },
  juice: { name: "عصاير", arabic: "عصاير فريش", latin: "Fresh juice", packs: ["can_orange", "slot_box", "can_berry", "takeaway", "carrier_six", "can_matcha", "cup_dome", "cup_square", "cup_u", "cup_torch", "cup_paw", "cup_frost", "bag_film", "carrier", "carrier_four", "carrier_two", "bottle_bag", "bottle_tote", "cooler_bag", "juice_box", "drink_pouch", "water_bottle"] },
  restaurant: { name: "مطعم وأكل بيتي", arabic: "أكل بيتي", latin: "Home kitchen", packs: ["takeaway", "slot_box", "bowl", "takeaway_box", "cup_cold", "twist_bag", "sos_bag", "bucket", "soup", "bowl_square", "noodle", "meal_box", "bowl_lid", "deli", "can_orange", "cooler_bag", "lunch_bag", "tshirt_bag", "meal_sleeve", "sauce_bottle", "food_can"] },
  snacks: { name: "تسالي ومكسرات", arabic: "تسالي ومكسرات", latin: "Nuts & snacks", packs: ["chips", "slot_box", "pouch", "jar", "tin", "sos_bag", "sachet", "bag_small", "gift", "window_bag", "greens_bag", "paper_tube", "window_box", "display_box", "choco_bar"] },
  spices: { name: "عطارة وتوابل", arabic: "توابل وأعشاب", latin: "Spices & herbs", packs: ["jar", "pouch", "oil_bottle", "tin", "honey_jar", "sos_bag", "flat_pouch", "sachet", "box", "clip_jar", "stick_packs", "sauce_bottle", "big_sack"] },
  produce: { name: "خضار وفاكهة", arabic: "خضار وفاكهة طازة", latin: "Fresh market", packs: ["window_bag", "net_sack", "market_tote", "produce_bag", "greens_bag", "sos_bag", "twist_bag", "net_bag", "tshirt_bag", "produce_roll", "wicket_bags", "jute_bag", "fold_tote", "bag_film", "fruit_tray", "egg_box", "clip_jar"] },
  dairy: { name: "ألبان وبيض", arabic: "ألبان طازة", latin: "Fresh dairy", packs: ["milk_carton", "egg_box", "milk_bottle", "yogurt", "yogurt_drink", "deli", "takeaway", "ice_cream", "tshirt_bag"] },
  cleaning: { name: "منظفات", arabic: "نضافة للبيت", latin: "Home care", packs: ["spray_bottle", "cleaner_jug", "spout_pouch", "pail", "box", "pump", "big_sack", "tshirt_bag"] },
  tea: { name: "شاي وأعشاب", arabic: "شاي وأعشاب", latin: "Fine tea", packs: ["tin", "bow_bag", "paper_tube", "box", "pouch", "sos_bag", "cup", "sachet", "can_matcha", "stick_packs", "hex_box", "wood_box", "honey_jar"] },
  care: { name: "سكين كير", arabic: "عناية بالبشرة", latin: "Skin care", packs: ["pump", "drape_bag", "dropper", "cream_jar", "tube", "loop_bag", "serum", "knot_bag", "rope_bag", "box", "bag_small", "sachet", "zip_clear", "boutique", "deodorant", "pill_bottle", "spout_pouch"] },
  perfume: { name: "عطور", arabic: "عطور", latin: "Parfum", packs: ["perfume_bottle", "trim_bag", "perfume", "drawer", "ribbon_box", "dori_bag", "loop_bag", "ribbon_bag", "drape_bag", "bow_bag", "rope_bag", "magnet", "boutique", "band_box", "wood_box", "paper_tube", "cloth_wrap"] },
  makeup: { name: "مكياج", arabic: "مكياج", latin: "Beauty", packs: ["lipstick", "rope_bag", "cream_jar", "tube", "jewel", "loop_bag", "ribbon_bag", "trim_bag", "drape_bag", "dropper", "mailer", "zip_clear", "boutique", "pillow_box", "blister", "petal_box"] },
  soap: { name: "صابون", arabic: "صابون طبيعي", latin: "Natural soap", packs: ["soap", "knot_bag", "pump", "tin", "bag_small", "ribbon_box", "gift", "pillow_box", "cloth_wrap", "wood_box"] },
  clothes: { name: "لبس", arabic: "أزياء", latin: "Clothing", packs: ["rope_bag", "tote", "mailer", "apparel_box", "dust_bag", "loop_bag", "dori_bag", "twist_bag", "ribbon_bag", "knot_bag", "slot_bag", "bow_bag", "bar_bag", "trim_bag", "drape_bag", "poly", "magnet", "bag", "boutique", "diecut_bag", "wave_bag", "frost_bag", "paper_mailer", "open_box", "band_box", "garment_bag", "garment_cover", "handle_mailer", "pillow_box", "paper_tube"] },
  shoes: { name: "جزم", arabic: "أحذية", latin: "Footwear", packs: ["shoe", "bar_bag", "bag", "dust_bag", "poly", "twist_bag", "mailer", "slot_bag", "rope_bag", "boutique", "diecut_bag", "handle_mailer"] },
  bags: { name: "شنط", arabic: "شنط", latin: "Handbags", packs: ["drape_bag", "dust_bag", "magnet", "tote", "bag", "dori_bag", "loop_bag", "ribbon_bag", "bar_bag", "bow_bag", "trim_bag", "rope_bag", "mailer", "felt_bag", "zip_tote", "rope_tote", "boutique", "open_box"] },
  jewelry: { name: "إكسسوارات", arabic: "إكسسوارات", latin: "Jewelry", packs: ["bow_bag", "drawer", "jewel", "dust_bag", "ribbon_box", "loop_bag", "dori_bag", "ribbon_bag", "drape_bag", "knot_bag", "rope_bag", "trim_bag", "mailer", "pillow_box", "petal_box", "pyramid_box"] },
  candles: { name: "شموع", arabic: "شموع معطرة", latin: "Scented candles", packs: ["candle_jar", "knot_bag", "box", "tin", "ribbon_box", "ribbon_bag", "trim_bag", "rope_bag", "gift", "paper_tube", "hex_box", "wood_box"] },
  gifts: { name: "هدايا", arabic: "هدايا", latin: "Gift studio", packs: ["ribbon_box", "trim_bag", "hat_box", "magnet", "gift", "loop_bag", "dori_bag", "ribbon_bag", "drape_bag", "rope_bag", "knot_bag", "bow_bag", "bag", "band_box", "open_box", "boutique", "bottle_bag", "cloth_wrap", "petal_box", "pyramid_box", "pillow_box", "wood_box", "hex_box", "handle_box"] },
  flowers: { name: "ورد", arabic: "ورد وهدايا", latin: "Flower studio", packs: ["bouquet", "knot_bag", "flower_box", "hat_box", "ribbon_box", "loop_bag", "ribbon_bag", "trim_bag", "bow_bag", "wrap"] },
  home: { name: "ديكور وبيت", arabic: "ديكور للبيت", latin: "Home objects", packs: ["shipping", "slot_bag", "jute_bag", "bag", "candle_jar", "magnet", "gift", "market_tote", "felt_bag", "rope_tote", "cloth_wrap", "wood_box"] },
  kids: { name: "أطفال", arabic: "كل حاجة للأطفال", latin: "Little ones", packs: ["gable", "bar_bag", "ribbon_box", "bag_small", "tin", "twist_bag", "mailer", "gift", "lunch_bag", "tote", "diecut_bag", "paper_tube", "juice_box", "drink_pouch", "pyramid_box", "blister"] },
  pets: { name: "حيوانات أليفة", arabic: "للأصحاب الأليفة", latin: "Pet goods", packs: ["pouch", "slot_bag", "big_sack", "tin", "bag_small", "jar", "mailer", "market_tote", "padded_mailer", "food_can", "stick_packs"] },
  books: { name: "كتب ومكتبيات", arabic: "كتب وورق", latin: "Books & paper", packs: ["mailer", "slot_bag", "tote", "bag", "dust_bag", "twist_bag", "flat_pouch", "magnet", "gift", "envelope", "paper_mailer", "fold_tote", "paper_tube", "stick_packs"] },
  tech: { name: "إكسسوارات موبايل", arabic: "إكسسوارات موبايل", latin: "Mobile gear", packs: ["hang_box", "slot_bag", "poly", "drawer", "mailer", "jewel", "sachet", "padded_mailer", "zip_clear", "blister", "window_box"] },
  store: { name: "متجر أونلاين", arabic: "متجر أونلاين", latin: "Online store", packs: ["mailer", "bar_bag", "shipping", "paper_mailer", "poly", "twist_bag", "bag", "sachet", "padded_mailer", "envelope", "handle_mailer", "fold_tote", "diecut_bag"] },
  pharmacy: { name: "صيدلية", arabic: "صيدلية", latin: "Pharmacy", packs: ["v_bag", "flat_pouch", "pill_bottle", "twist_bag", "cream_jar", "sos_bag", "box", "tube", "blister", "dropper", "bag_small", "tshirt_bag"] },
  optics: { name: "نضارات", arabic: "نضارات وعدسات", latin: "Eyewear", packs: ["twist_bag", "jewel", "dust_bag", "dori_bag", "loop_bag", "drawer", "bag_small", "slot_bag", "pillow_box", "magnet"] },
};
export const GROUPS: [string, Brand["sells"][]][] = [
  ["أكل ومشروبات", ["sandwiches", "burger", "pizza", "restaurant", "produce", "dairy", "bakery", "cakes", "sweets", "coffee", "juice", "tea", "snacks", "spices"]],
  ["جمال وعناية", ["care", "perfume", "makeup", "soap", "pharmacy"]],
  ["أزياء", ["clothes", "shoes", "bags", "jewelry", "optics"]],
  ["بيت وهدايا", ["candles", "gifts", "flowers", "home", "cleaning", "kids", "books"]],
  ["أونلاين وغيره", ["store", "tech", "pets"]],
];
/** Every pack by what it is, to look for one among all of them. */
export const KINDS: [string, PackCode[]][] = [
  ["شنط", ["twist_bag", "sos_bag", "cake_bag", "dori_bag", "loop_bag", "v_bag", "flat_pouch", "bag", "bag_small", "takeaway", "rope_bag", "drape_bag", "trim_bag", "bow_bag", "knot_bag", "slot_bag", "slot_box", "bar_bag", "boutique", "ribbon_bag", "tote", "market_tote", "jute_bag", "felt_bag", "rope_tote", "zip_tote", "fold_tote", "dust_bag", "bag_film", "diecut_bag", "wave_bag", "tshirt_bag", "frost_bag", "cooler_bag", "lunch_bag", "bottle_bag", "bottle_tote"]],
  ["علب", ["box", "serum", "perfume", "lipstick", "jewel", "soap", "hang_box", "gift", "ribbon_box", "band_box", "magnet", "open_box", "drawer", "hat_box", "flower_box", "apparel_box", "shoe", "cake", "sweets", "gable", "pillow_box", "petal_box", "hex_box", "pyramid_box", "handle_box", "window_box", "choco_box", "display_box", "wood_box", "cloth_wrap", "paper_tube", "blister"]],
  ["أكل", ["pizza", "burger", "sandwich_box", "sandwich", "wrap", "fries", "takeaway_box", "meal_box", "noodle", "soup", "bowl", "bowl_lid", "bowl_square", "deli", "dessert", "ice_cream", "yogurt", "bucket", "meal_sleeve", "fruit_tray", "egg_box", "food_can", "choco_bar", "wax_wrap"]],
  ["أكواب وكانز", ["cup", "cup_large", "cup_small", "cup_ripple", "cup_double", "cup_sleeve", "cup_cold", "cup_clear", "cup_dome", "cup_u", "cup_frost", "cup_square", "cup_paw", "cup_torch", "cup_black", "can_latte", "can_matcha", "can_orange", "can_berry", "carrier", "carrier_two", "carrier_four", "carrier_six"]],
  ["أكياس", ["pouch", "coffee_pouch", "sachet", "bakery", "window_bag", "produce_bag", "greens_bag", "net_sack", "net_bag", "produce_roll", "wicket_bags", "zip_clear", "chips", "big_sack", "spout_pouch", "drink_pouch", "stick_packs"]],
  ["شحن وحماية", ["mailer", "shipping", "poly", "paper_mailer", "padded_mailer", "envelope", "handle_mailer", "garment_bag", "garment_cover"]],
  ["برطمانات وأزايز", ["tin", "jar", "candle_jar", "dropper", "pump", "cream_jar", "tube", "perfume_bottle", "bouquet", "honey_jar", "clip_jar", "pill_bottle", "milk_carton", "juice_box", "milk_bottle", "yogurt_drink", "water_bottle", "oil_bottle", "sauce_bottle", "spray_bottle", "cleaner_jug", "deodorant", "pail"]],
];
/** What suits the trade first, then everything else. */
export function packsFor(sells: Brand["sells"]): PackCode[] {
  const first = SELLS[sells].packs;
  return [...first, ...(Object.keys(PACKS) as PackCode[]).filter((p) => !first.includes(p))];
}
export const sizeOf = ({ size: [length_mm, width_mm, height_mm] }: Pack): Doc["size"] => ({ length_mm, width_mm, height_mm });

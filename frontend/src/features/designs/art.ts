import type { Layer } from "./model";
import { newId } from "./model";
import { readSvg, svgLayers } from "./svgImport";

/** Two-tone drawings from Phosphor Icons (MIT), only the ones listed here are bundled. */
const FILES = import.meta.glob<string>(
  "/node_modules/@phosphor-icons/core/assets/duotone/{coffee,coffee-bean,tea-bag,hamburger,pizza,cookie,cake,bread,ice-cream,popsicle,popcorn,fish,shrimp,carrot,orange,cherries,pepper,avocado,egg,onigiri,bowl-food,bowl-steam,fork-knife,cooking-pot,grains,acorn,wine,beer-bottle,jar,jar-label,drop,leaf,plant,flower,flower-lotus,flower-tulip,tree,tree-palm,sun,moon-stars,star-and-crescent,mosque,heart,sparkle,crown,diamond,gift,confetti,balloon,shopping-bag,t-shirt,dress,sneaker,sunglasses,watch,hand-soap,spray-bottle,baby,paw-print,cat,dog,bird,butterfly,recycle,package,truck,fire,flame,snowflake,lightning,umbrella,thermometer,hand-heart,seal-check,medal,trophy,storefront,phone,whatsapp-logo,instagram-logo,facebook-logo,tiktok-logo,globe,map-pin,envelope,pill,first-aid,book,music-note,camera}-duotone.svg",
  { query: "?raw", import: "default", eager: true },
);

export interface Art {
  code: string;
  name: string;
}
export const ART: [string, Art[]][] = (
  [
    ["أكل وشرب", "coffee قهوة|coffee-bean حبة بن|tea-bag شاي|hamburger برجر|pizza بيتزا|cookie كوكيز|cake كيك|bread عيش|ice-cream آيس كريم|popsicle مثلجات|popcorn فشار|fish سمك|shrimp جمبري|carrot جزر|orange برتقال|cherries كرز|pepper فلفل|avocado أفوكادو|egg بيض|onigiri أرز|bowl-food طبق|bowl-steam طبق ساخن|fork-knife شوكة وسكينة|cooking-pot حلة|grains سنابل|acorn بندق|wine كأس|beer-bottle زجاجة|jar برطمان|jar-label برطمان بملصق"],
    ["طبيعة", "drop قطرة|leaf ورقة|plant نبتة|flower وردة|flower-lotus لوتس|flower-tulip توليب|tree شجرة|tree-palm نخلة|sun شمس|moon-stars قمر ونجوم|butterfly فراشة|bird عصفور|cat قطة|dog كلب|paw-print أثر قدم"],
    ["مناسبات", "star-and-crescent هلال ونجمة|mosque مسجد|gift هدية|confetti احتفال|balloon بالون|heart قلب|sparkle لمعة|crown تاج|diamond ألماسة|medal ميدالية|trophy كأس فوز"],
    ["منتجات", "shopping-bag شنطة تسوق|t-shirt تيشيرت|dress فستان|sneaker حذاء|sunglasses نظارة|watch ساعة|hand-soap صابون|spray-bottle بخاخ|baby أطفال|pill دواء|first-aid إسعاف|book كتاب|music-note موسيقى|camera كاميرا"],
    ["شحن وتواصل", "package طرد|truck توصيل|recycle إعادة تدوير|fire ساخن|flame شعلة|snowflake مبرّد|thermometer حرارة|umbrella يحفظ جافاً|lightning سريع|hand-heart صُنع بحب|seal-check ختم جودة|storefront متجر|phone هاتف|whatsapp-logo واتساب|instagram-logo إنستجرام|facebook-logo فيسبوك|tiktok-logo تيك توك|globe موقع|map-pin عنوان|envelope بريد"],
  ] as [string, string][]
).map(([title, list]) => [title, list.split("|").map((x) => ({ code: x.slice(0, x.indexOf(" ")), name: x.slice(x.indexOf(" ") + 1) }))]);

const read = (code: string) => readSvg(FILES[`/node_modules/@phosphor-icons/core/assets/duotone/${code}-duotone.svg`] ?? "");
const cache = new Map<string, Layer[]>();

/** The drawing in the middle of a side, as a group of two outlines. */
export function artLayers(art: Art, side: { w: number; h: number }, color: string): Layer[] {
  const group = newId();
  return svgLayers(read(art.code), side, art.name, 10).map((l) => ({ ...l, id: newId(), group, name: art.name, color }) as Layer);
}
/** The same outlines in a 100 by 100 square, for the button. */
export function artPreview(code: string): Layer[] {
  const known = cache.get(code);
  if (known) return known;
  const layers = svgLayers(read(code), { w: 100, h: 100 }, "", 10);
  cache.set(code, layers);
  return layers;
}

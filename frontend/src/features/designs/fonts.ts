// Open fonts (SIL OFL), served with the app and loaded only when a design uses them.
import "@fontsource/amiri/arabic-400.css";
import "@fontsource/amiri/arabic-700.css";
import "@fontsource/amiri/latin-400.css";
import "@fontsource/amiri/latin-700.css";
import "@fontsource/lalezar/arabic-400.css";
import "@fontsource/lalezar/latin-400.css";
import "@fontsource/pacifico/latin-400.css";
import "@fontsource/playfair-display/latin-400.css";
import "@fontsource/playfair-display/latin-700.css";
import "@fontsource/reem-kufi/arabic-400.css";
import "@fontsource/reem-kufi/arabic-700.css";
import "@fontsource/reem-kufi/latin-400.css";
import "@fontsource/reem-kufi/latin-700.css";
import "@fontsource/almarai/arabic-400.css";
import "@fontsource/almarai/arabic-700.css";
import "@fontsource/almarai/latin-400.css";
import "@fontsource/almarai/latin-700.css";
import "@fontsource/tajawal/arabic-400.css";
import "@fontsource/tajawal/arabic-700.css";
import "@fontsource/tajawal/latin-400.css";
import "@fontsource/tajawal/latin-700.css";
import "@fontsource/changa/arabic-400.css";
import "@fontsource/changa/arabic-700.css";
import "@fontsource/changa/latin-400.css";
import "@fontsource/changa/latin-700.css";
import "@fontsource/el-messiri/arabic-400.css";
import "@fontsource/el-messiri/arabic-700.css";
import "@fontsource/el-messiri/latin-400.css";
import "@fontsource/el-messiri/latin-700.css";
import "@fontsource/aref-ruqaa/arabic-400.css";
import "@fontsource/aref-ruqaa/arabic-700.css";
import "@fontsource/aref-ruqaa/latin-400.css";
import "@fontsource/aref-ruqaa/latin-700.css";
import "@fontsource/markazi-text/arabic-400.css";
import "@fontsource/markazi-text/arabic-700.css";
import "@fontsource/markazi-text/latin-400.css";
import "@fontsource/markazi-text/latin-700.css";
import "@fontsource/montserrat/latin-400.css";
import "@fontsource/montserrat/latin-700.css";
import "@fontsource/poppins/latin-400.css";
import "@fontsource/poppins/latin-700.css";
import "@fontsource/bebas-neue/latin-400.css";
import "@fontsource/oswald/latin-400.css";
import "@fontsource/oswald/latin-700.css";
import "@fontsource/caveat/latin-400.css";
import "@fontsource/caveat/latin-700.css";
import { useEffect, useState } from "react";
import type { Doc } from "./model";

export const FONTS: Record<string, { name: string; family: string; bold: boolean; latin?: boolean } | undefined> = {
  cairo: { name: "Cairo · عصري", family: "Cairo", bold: true },
  lalezar: { name: "Lalezar · عريض", family: "Lalezar", bold: false },
  amiri: { name: "Amiri · كلاسيكي", family: "Amiri", bold: true },
  reem_kufi: { name: "Reem Kufi · كوفي", family: "Reem Kufi", bold: true },
  tajawal: { name: "Tajawal · نظيف", family: "Tajawal", bold: true },
  almarai: { name: "Almarai · واضح", family: "Almarai", bold: true },
  changa: { name: "Changa · هندسي", family: "Changa", bold: true },
  el_messiri: { name: "El Messiri · أنيق", family: "El Messiri", bold: true },
  markazi: { name: "Markazi · نسخ حديث", family: "Markazi Text", bold: true },
  aref_ruqaa: { name: "Aref Ruqaa · رقعة", family: "Aref Ruqaa", bold: true },
  playfair: { name: "Playfair · إنجليزي أنيق", family: "Playfair Display", bold: true, latin: true },
  pacifico: { name: "Pacifico · إنجليزي يدوي", family: "Pacifico", bold: false, latin: true },
  montserrat: { name: "Montserrat · إنجليزي عصري", family: "Montserrat", bold: true, latin: true },
  poppins: { name: "Poppins · إنجليزي دائري", family: "Poppins", bold: true, latin: true },
  bebas: { name: "Bebas Neue · إنجليزي ضخم", family: "Bebas Neue", bold: false, latin: true },
  oswald: { name: "Oswald · إنجليزي ضيق", family: "Oswald", bold: true, latin: true },
  caveat: { name: "Caveat · إنجليزي بخط اليد", family: "Caveat", bold: true, latin: true },
};

/** A canvas font string. Cairo stands behind the Latin-only fonts for Arabic letters. */
export function fontOf(code: string, bold: boolean, px: number): string {
  const font = FONTS[code] ?? { family: "Cairo", bold: true };
  return `${bold && font.bold ? "700" : "400"} ${px.toFixed(2)}px "${font.family}", "Cairo", sans-serif`;
}

/** Canvas text does not wait for web fonts, so ask for them first. */
export async function loadFonts(docs: Doc[]): Promise<void> {
  if (!("fonts" in document)) return;
  const wanted = new Map<string, string>();
  for (const doc of docs)
    for (const art of Object.values(doc.sides))
      for (const l of art.layers)
        if (l.type === "text") {
          const font = fontOf(l.font, l.bold, 40);
          wanted.set(font, (wanted.get(font) ?? "") + l.text);
        }
  await Promise.allSettled([...wanted].map(([font, text]) => document.fonts.load(font, `${text} أa`)));
}

/** Changes when the design's fonts have arrived, so canvases draw again. */
export function useFonts(doc: Doc): number {
  const [ready, setReady] = useState(0);
  const key = Object.values(doc.sides)
    .flatMap((a) => a.layers.flatMap((l) => (l.type === "text" ? [`${l.font}${String(l.bold)}`] : [])))
    .sort()
    .join();
  useEffect(() => {
    let live = true;
    void loadFonts([doc]).then(() => {
      if (live) setReady((n) => n + 1);
    });
    return () => {
      live = false;
    };
    // The letters matter less than the fonts: both scripts are asked for.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return ready;
}

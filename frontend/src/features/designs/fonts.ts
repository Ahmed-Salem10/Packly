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
import { useEffect, useState } from "react";
import type { Doc } from "./model";

export const FONTS: Record<string, { name: string; family: string; bold: boolean } | undefined> = {
  cairo: { name: "Cairo · عصري", family: "Cairo", bold: true },
  lalezar: { name: "Lalezar · عريض", family: "Lalezar", bold: false },
  amiri: { name: "Amiri · كلاسيكي", family: "Amiri", bold: true },
  reem_kufi: { name: "Reem Kufi · كوفي", family: "Reem Kufi", bold: true },
  playfair: { name: "Playfair · إنجليزي أنيق", family: "Playfair Display", bold: true },
  pacifico: { name: "Pacifico · إنجليزي يدوي", family: "Pacifico", bold: false },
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

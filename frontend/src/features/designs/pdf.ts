/** A minimal PDF: one full-page JPEG per page. The pages are drawn on a canvas,
 * because the browser already shapes Arabic text correctly there. */
export interface PdfPage {
  jpeg: Uint8Array<ArrayBuffer>;
  /** Pixels. */
  width: number;
  height: number;
  /** The page in millimetres; A4 on its side without it. */
  mm?: { w: number; h: number };
}

const A4 = { long: 841.89, short: 595.28 };

export function buildPdf(pages: PdfPage[]): Blob {
  const encoder = new TextEncoder();
  const parts: Uint8Array<ArrayBuffer>[] = [];
  const offsets: number[] = [];
  let length = 0;
  const put = (part: string | Uint8Array<ArrayBuffer>) => {
    const bytes = typeof part === "string" ? encoder.encode(part) : part;
    parts.push(bytes);
    length += bytes.length;
  };
  const object = (id: number, dictionary: string, stream?: Uint8Array<ArrayBuffer>) => {
    offsets[id] = length;
    put(`${String(id)} 0 obj\n${dictionary}\n`);
    if (stream) {
      put("stream\n");
      put(stream);
      put("\nendstream\n");
    }
    put("endobj\n");
  };
  const n = String;
  put("%PDF-1.4\n%\u00e2\u00e3\u00cf\u00d3\n");
  object(1, "<< /Type /Catalog /Pages 2 0 R >>");
  object(2, `<< /Type /Pages /Count ${n(pages.length)} /Kids [${pages.map((_, i) => `${n(3 + i * 3)} 0 R`).join(" ")}] >>`);
  pages.forEach((page, i) => {
    const id = 3 + i * 3;
    const [pw, ph] = page.mm ? [page.mm.w, page.mm.h].map((v) => Number(((v / 25.4) * 72).toFixed(3))) : [A4.long, A4.short];
    const box = `${n(pw)} ${n(ph)}`;
    object(id, `<< /Type /Page /Parent 2 0 R /MediaBox [0 0 ${box}] /Contents ${n(id + 1)} 0 R /Resources << /XObject << /Im ${n(id + 2)} 0 R >> >> >>`);
    const content = encoder.encode(`q ${n(pw)} 0 0 ${n(ph)} 0 0 cm /Im Do Q`);
    object(id + 1, `<< /Length ${n(content.length)} >>`, content);
    object(
      id + 2,
      `<< /Type /XObject /Subtype /Image /Width ${n(page.width)} /Height ${n(page.height)} /ColorSpace /DeviceRGB /BitsPerComponent 8 /Filter /DCTDecode /Length ${n(page.jpeg.length)} >>`,
      page.jpeg,
    );
  });
  const start = length;
  const count = n(offsets.length);
  put(`xref\n0 ${count}\n0000000000 65535 f \n`);
  for (const offset of offsets.slice(1)) put(`${n(offset).padStart(10, "0")} 00000 n \n`);
  put(`trailer\n<< /Size ${count} /Root 1 0 R >>\nstartxref\n${n(start)}\n%%EOF\n`);
  return new Blob(parts, { type: "application/pdf" });
}

/**
 * The server refuses a PDF whose bytes name a script (`/JS`) or a form
 * (`/XFA`), and compressed picture data can spell those by chance.
 */
export function namesScript(bytes: Uint8Array): boolean {
  for (let i = bytes.indexOf(0x2f); i !== -1; i = bytes.indexOf(0x2f, i + 1))
    if ((bytes[i + 1] === 0x4a && bytes[i + 2] === 0x53) || (bytes[i + 1] === 0x58 && bytes[i + 2] === 0x46 && bytes[i + 3] === 0x41)) return true;
  return false;
}

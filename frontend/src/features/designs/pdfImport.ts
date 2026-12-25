import type { PDFDocumentProxy } from "pdfjs-dist";
import { MAX_UPLOAD_BYTES } from "../files/upload";
import { canvasOf } from "./draw";

/**
 * A PDF page becomes a picture in the design; the PDF itself is attached to
 * the request, so the factory still has the original with its real colours
 * and outlines.
 */
export async function openPdf(file: File): Promise<PDFDocumentProxy> {
  const pdfjs = await import("pdfjs-dist");
  pdfjs.GlobalWorkerOptions.workerSrc = (await import("pdfjs-dist/build/pdf.worker.min.mjs?url")).default;
  return pdfjs.getDocument({ data: await file.arrayBuffer(), useWasm: false, enableXfa: false }).promise;
}

const LONGEST = 4000;

/** One page at up to 300 dots per inch, on a clear background. */
export async function pdfPage(pdf: PDFDocumentProxy, number: number, name: string, longest = LONGEST): Promise<File> {
  const page = await pdf.getPage(number);
  const plain = page.getViewport({ scale: 1 });
  let scale = Math.min(300 / 72, longest / Math.max(plain.width, plain.height));
  for (;;) {
    const viewport = page.getViewport({ scale });
    const [canvas] = canvasOf(viewport.width, viewport.height);
    await page.render({ canvas, viewport, background: "rgba(0,0,0,0)" }).promise;
    const blob = await new Promise<Blob | null>((resolve) => { canvas.toBlob(resolve, "image/png"); });
    if (!blob) throw new Error("no picture");
    if (blob.size <= MAX_UPLOAD_BYTES || scale < 0.5) return new File([blob], `${name.replace(/\.pdf$/i, "").slice(0, 80)}-${String(number)}.png`, { type: "image/png" });
    scale *= 0.7;
  }
}

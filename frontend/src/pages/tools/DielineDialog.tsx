import { useCallback, useRef, useState } from "react";
import { Button, Notice, TextField } from "../../components/ui";
import { drawDieline } from "../../features/designs/draw";
import type { Doc } from "../../features/designs/model";
import { newDoc } from "../../features/designs/model";
import type { LineKind, LineUse, SvgDrawing } from "../../features/designs/svgImport";
import { MAX_SVG_BYTES, SvgError, dielineOf, lineKinds, readSvg } from "../../features/designs/svgImport";
import { Choices } from "./controls";
import { Modal } from "./Modal";
import { Picture } from "./Picture";

interface Opened {
  name: string;
  drawing: SvgDrawing;
  kinds: LineKind[];
}

/**
 * A factory's cutting drawing becomes the sheet to design on. The buyer says
 * which lines are cuts and which are folds, and how wide the drawing really
 * is: neither is guessed silently.
 */
export function DielineDialog({ onClose, onReady }: { onClose: () => void; onReady: (doc: Doc) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [opened, setOpened] = useState<Opened | null>(null);
  const [uses, setUses] = useState<Record<string, LineUse>>({});
  const [width, setWidth] = useState("");
  const [failure, setFailure] = useState<string | null>(null);
  const take = async (file: File) => {
    setFailure(null);
    try {
      if (file.size > MAX_SVG_BYTES) throw new SvgError("حجم ملف SVG أكبر من 3 ميجابايت.");
      const drawing = readSvg(await file.text());
      setOpened({ name: file.name.replace(/\.svg$/i, "").slice(0, 100) || "قالب مصنع", drawing, kinds: lineKinds(drawing) });
      setUses({});
      setWidth(drawing.mm ? String(Number(drawing.mm.w.toFixed(2))) : "");
    } catch (e) {
      setOpened(null);
      setFailure(e instanceof SvgError ? e.message : "تعذر قراءة الملف.");
    }
  };
  const mm = Number(width);
  let made: ReturnType<typeof dielineOf> | null = null;
  let problem: string | null = null;
  if (opened && mm > 0) {
    try {
      made = dielineOf(opened.kinds, uses, opened.drawing, mm);
    } catch (e) {
      problem = e instanceof SvgError ? e.message : "تعذر قراءة الخطوط.";
    }
  }
  const [cut, crease] = [made?.cut, made?.crease];
  const draw = useCallback((ctx: CanvasRenderingContext2D, w: number, h: number) => {
    if (cut === undefined || crease === undefined || !made) return;
    const k = Math.min((w - 16) / made.w, (h - 16) / made.h);
    ctx.translate((w - made.w * k) / 2, (h - made.h * k) / 2);
    drawDieline(ctx, { name: "", cut, crease }, k);
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the lines name the drawing
  }, [cut, crease]);
  return (
    <Modal open onClose={onClose} title="قالب من المصنع" text="اطلب من المصنع ملف القص (Dieline) بصيغة SVG. لو عنده AI أو PDF يقدر يحفظه SVG من برنامجه.">
      <input ref={input} type="file" accept=".svg" className="sr-only" tabIndex={-1} aria-label="ملف قالب المصنع" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void take(file); }} />
      <Button variant={opened ? "secondary" : "primary"} onClick={() => { input.current?.click(); }}>{opened ? "ملف آخر" : "اختر ملف SVG"}</Button>
      {(failure ?? problem) && <Notice tone="error">{failure ?? problem}</Notice>}
      {opened && (
        <>
          <Picture label="خطوط القالب: المتصل قص والمتقطع ثني" draw={draw} className="h-56 rounded-control border border-outline-variant bg-white" />
          <ul className="flex flex-col gap-3">
            {opened.kinds.map((kind, i) => (
              <li key={kind.key} className="flex flex-wrap items-center gap-3">
                <span aria-hidden="true" className="w-12 border-t-4" style={{ borderColor: kind.color, borderStyle: kind.dashed ? "dashed" : "solid" }} />
                <span className="text-body-sm">{kind.count} خط</span>
                <div className="flex-1 basis-52">
                  <Choices<LineUse> label={`نوع الخطوط ${String(i + 1)}`} value={uses[kind.key] ?? kind.guess} options={[["cut", "قص"], ["crease", "ثني"], ["ignore", "تجاهل"]]} onChange={(use) => { setUses({ ...uses, [kind.key]: use }); }} />
                </div>
              </li>
            ))}
          </ul>
          <TextField label="عرض الرسم كاملاً بالمليمتر" inputMode="decimal" dir="ltr" value={width} onChange={(e) => { setWidth(e.target.value); }} />
          <p className="text-body-sm text-on-surface-variant">
            {opened.drawing.mm ? "العرض مكتوب داخل الملف. تأكد منه." : "الملف لا يذكر مقاسه الحقيقي. اكتبه من المصنع."}
            {made && <> مقاس القالب: <bdi dir="ltr">{made.w} × {made.h}</bdi> مم.</>}
          </p>
          {opened.drawing.skipped.length > 0 && <Notice tone="info">لم نقرأ: {opened.drawing.skipped.join("، ")}.</Notice>}
          <Button
            disabled={!made}
            onClick={() => {
              if (made) onReady({ ...newDoc("custom_dieline"), size: { length_mm: made.w, width_mm: made.h, height_mm: 10 }, dieline: { name: opened.name, cut: made.cut, crease: made.crease } });
            }}
          >
            ابدأ التصميم على القالب
          </Button>
        </>
      )}
    </Modal>
  );
}

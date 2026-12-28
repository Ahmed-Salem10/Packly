import { useCallback, useState } from "react";
import { cx } from "../../components/ui";
import type { ReadyCode } from "../../features/brand/draft";
import { READY_CODES } from "../../features/brand/draft";
import { READY, READY_RATIO, drawReady, readyFile } from "../../features/brand/ready";
import type { Look } from "../../features/brand/starter";
import { saveFile } from "../../features/designs/exportDesign";
import { Picture } from "../tools/Picture";

const FIRST = 4;

/** One finished design with the visitor's name printed on it. */
export function ReadyPicture({ code, look, fonts, className }: { code: ReadyCode; look: Look; fonts: number; className?: string }) {
  const key = JSON.stringify(look);
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number) => { drawReady(ctx, w, h, code, JSON.parse(key) as Look).catch(() => undefined); },
    // `fonts`: the same picture again once the letters have arrived.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key, code, fonts],
  );
  return <Picture label={`${READY[code].name} باسم ${look.name}`} draw={draw} className={cx("bg-surface-container", className)} />;
}

/** Finished designs to start from: the picture itself goes with the request. */
export function ReadyDesigns({ look, fonts, value, onPick }: { look: Look; fonts: number; value: ReadyCode | null; onPick: (code: ReadyCode | null) => void }) {
  const [open, setOpen] = useState(() => value !== null && READY_CODES.indexOf(value) >= FIRST);
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1.5 text-label font-bold wide:text-[1rem]">أو خد تصميم جاهز، واسمك عليه</legend>
      <div className="grid grid-cols-2 gap-3">
        {READY_CODES.slice(0, open ? undefined : FIRST).map((code) => (
          <button
            key={code}
            type="button"
            aria-pressed={code === value}
            aria-label={READY[code].name}
            onClick={() => { onPick(code === value ? null : code); }}
            className={cx("flex flex-col gap-1.5 rounded-card text-start text-label-sm font-bold transition-transform duration-300 hover:-translate-y-0.5 active:scale-95", code === value && "outline-4 outline-offset-3 outline-on-surface")}
          >
            <span className="block w-full overflow-hidden rounded-card" style={{ aspectRatio: READY_RATIO }}>
              <ReadyPicture code={code} look={look} fonts={fonts} className="size-full" />
            </span>
            <span className="px-1">{READY[code].name}</span>
          </button>
        ))}
      </div>
      {!open && (
        <button type="button" onClick={() => { setOpen(true); }} className="min-h-11 text-label font-bold underline underline-offset-4">
          <span className="nums">{READY_CODES.length - FIRST}</span> تصميم كمان
        </button>
      )}
    </fieldset>
  );
}

/** Over the stage: the chosen design, never larger than its picture is sharp. */
export function ReadyStage({ code, look, fonts }: { code: ReadyCode; look: Look; fonts: number }) {
  return (
    <div className="absolute inset-0 z-[5] grid place-items-center bg-surface-container p-3 pb-9 pt-16 wide:p-8 wide:pt-20">
      <div className="grid size-full place-items-center [container-type:size]">
        <div className="overflow-hidden rounded-card" style={{ aspectRatio: READY_RATIO, width: `min(100cqw, 51rem, ${String(READY_RATIO * 100)}cqh)` }}>
          <ReadyPicture code={code} look={look} fonts={fonts} className="size-full" />
        </div>
      </div>
    </div>
  );
}

export function SaveReady({ code, look, className }: { code: ReadyCode; look: Look; className: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <>
      <button type="button" className={className} onClick={() => { readyFile(code, look).then(saveFile, () => { setFailed(true); }); }}>نزّل الصورة</button>
      {failed && <p role="alert" className="text-body text-error">ماقدرناش نجهّز الصورة. جرّب تاني.</p>}
    </>
  );
}

import { useCallback, useState } from "react";
import { Notice, Spinner } from "../../components/ui";
import type { Images } from "../../features/designs/draw";
import { drawFlat, renderFaces } from "../../features/designs/draw";
import { finishText, sizeText } from "../../features/designs/exportDesign";
import type { Doc } from "../../features/designs/model";
import { MATERIALS, PRODUCTS, structureOf } from "../../features/designs/model";
import { useDesignImages, useVersion } from "../../features/designs/queries";
import { messageFor } from "../../lib/messages";
import { Choices } from "./controls";
import type { Angle } from "./Model";
import { TurningModel, startAngle } from "./Model";
import { Picture } from "./Picture";

export function Flat({ doc, images, className }: { doc: Doc; images: Images; className: string }) {
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number) => { drawFlat(ctx, w, h, doc, renderFaces(doc, images, 900), getComputedStyle(ctx.canvas).color); },
    [doc, images],
  );
  return <Picture label={`الشكل المفرود: ${PRODUCTS[doc.product].name}`} draw={draw} className={`text-on-surface-variant ${className}`} />;
}

/** A frozen version, as it was: nothing here can change it. */
export function VersionView({ orgId, versionId }: { orgId: string; versionId: string }) {
  const version = useVersion(orgId, versionId);
  if (version.isPending) return <Spinner label="جارٍ تحميل النسخة" />;
  if (version.isError) return <Notice tone="error">{messageFor(version.error)}</Notice>;
  return <Loaded orgId={orgId} doc={version.data.document} />;
}

function Loaded({ orgId, doc }: { orgId: string; doc: Doc }) {
  const { images, missing } = useDesignImages(orgId, doc);
  const [angle, setAngle] = useState<Angle>(() => startAngle(doc));
  const [view, setView] = useState<"model" | "flat">("model");
  const finishing = finishText(doc);
  return (
    <div className="flex flex-col gap-3">
      <Choices label="طريقة عرض النسخة" value={view} options={[["model", "مجسم"], ["flat", "مفرود"]]} onChange={setView} />
      {view === "model" ? <TurningModel doc={doc} images={images} angle={angle} onAngle={setAngle} className="h-[min(22rem,40vh)]" /> : <Flat doc={doc} images={images} className="h-[min(26rem,48vh)]" />}
      <p className="text-body-sm text-on-surface-variant">
        {PRODUCTS[doc.product].name} · {structureOf(doc).name} · {sizeText(doc)} · {MATERIALS[doc.material].name}
        {finishing && ` · ${finishing}`}
      </p>
      {missing.size > 0 && <Notice tone="warning">بعض صور هذه النسخة لم تُحمّل.</Notice>}
    </div>
  );
}

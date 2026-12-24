import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import type { Design } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { BackIcon, CheckIcon, DownloadIcon, RedoIcon, UndoIcon } from "../../components/icons";
import { Button, Card, Notice, Spinner } from "../../components/ui";
import type { SaveStatus } from "../../features/designs/autosave";
import { Autosaver } from "../../features/designs/autosave";
import { drawFlat, renderFaces } from "../../features/designs/draw";
import { designPdf, designPng, saveFile } from "../../features/designs/exportDesign";
import type { Handoff } from "../../features/designs/handoff";
import type { Doc, Layer, Side } from "../../features/designs/model";
import { PRODUCTS, artOf, colorsOf, imageIds, imageLayer, isPlain, mainSide, newId, sidesOf, withSide } from "../../features/designs/model";
import { designImageKey, designsKey, useDesign, useDesignImages } from "../../features/designs/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "../rfq/common";
import { Choices, IconButton } from "./controls";
import type { Angle } from "./Model";
import { TurningModel, startAngle } from "./Model";
import { LayerList, LayerPanel, ToolPanel } from "./Panels";
import { Picture } from "./Picture";
import { Stage } from "./Stage";
import { useHistory } from "./useHistory";

/** `/o/:orgId/tools/designs/:designId`: the packaging design editor. */
export function DesignEditorPage() {
  return (
    <BuyerOnly>
      <Loader />
    </BuyerOnly>
  );
}

function Loader() {
  const { designId = "" } = useParams();
  const { organization } = useOrgDetail();
  const design = useDesign(organization.id, designId);
  if (design.isPending) return <LoadingCard label="جارٍ تحميل التصميم" />;
  if (design.isError) {
    if (design.error instanceof ApiError && design.error.status === 404) return <NotFoundPage />;
    return <LoadError error={design.error} onRetry={() => void design.refetch()} />;
  }
  return <Editor key={`${design.data.id}-${String(design.dataUpdatedAt)}`} design={design.data} onReload={() => void design.refetch()} />;
}

interface Work {
  name: string;
  document: Doc;
}
type View = "side" | "flat" | "model";

function Editor({ design, onReload }: { design: Design; onReload: () => void }) {
  const { organization, role } = useOrgDetail();
  const orgId = organization.id;
  const readOnly = role === "viewer";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const history = useHistory<Work>({ name: design.name, document: design.document });
  const { value: work, set, undo, redo } = history;
  const doc = work.document;
  const [side, setSide] = useState<Side>(() => mainSide(design.document.product));
  const [selected, setSelected] = useState<string | null>(null);
  const [view, setView] = useState<View>("side");
  const [angle, setAngle] = useState<Angle>(() => startAngle(design.document));
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [failure, setFailure] = useState<string | null>(null);
  const [busy, setBusy] = useState<"upload" | "pdf" | "png" | "send" | null>(null);
  const { images, missing, loading } = useDesignImages(orgId, doc);

  const [saver] = useState(
    () =>
      new Autosaver<Work>(
        { name: design.name, document: design.document },
        design.version,
        async (value, version) => {
          const saved = await api.designs.replace(orgId, design.id, version, value.name.trim() || PRODUCTS[value.document.product].name, value.document);
          void queryClient.invalidateQueries({ queryKey: [...designsKey(orgId), "list"] });
          return saved.version;
        },
        (e) => e instanceof ApiError && (e.code === "version_mismatch" || e.status === 404),
        (next, error) => {
          setStatus(next);
          setFailure(next === "failed" ? messageFor(error) : null);
        },
      ),
  );
  useEffect(() => {
    if (!readOnly) saver.change(work);
  }, [saver, work, readOnly]);
  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => {
      if (saver.dirty) e.preventDefault();
    };
    window.addEventListener("beforeunload", warn);
    return () => {
      window.removeEventListener("beforeunload", warn);
      void saver.flush();
    };
  }, [saver]);
  useEffect(() => {
    if (readOnly) return;
    const keys = (e: KeyboardEvent) => {
      const typing = e.target instanceof HTMLElement && e.target.matches("textarea, input:not([type=range]):not([type=color]), select");
      if (typing || !(e.ctrlKey || e.metaKey)) return;
      const key = e.key.toLowerCase();
      if (key !== "z" && key !== "y") return;
      e.preventDefault();
      if (key === "y" || e.shiftKey) redo();
      else undo();
    };
    window.addEventListener("keydown", keys);
    return () => {
      window.removeEventListener("keydown", keys);
    };
  }, [readOnly, undo, redo]);

  const change = useCallback(
    (document: Doc, key?: string) => {
      set({ name: work.name, document }, key);
    },
    [set, work.name],
  );
  const layers = artOf(doc, side).layers;
  const layer = layers.find((l) => l.id === selected);
  const add = (next: Layer) => {
    change(withSide(doc, side, { layers: [...layers, next] }));
    setSelected(next.id);
    setView("side");
  };
  const remove = (id: string) => {
    change(withSide(doc, side, { layers: layers.filter((l) => l.id !== id) }));
    setSelected(null);
  };
  const upload = async (file: File) => {
    setBusy("upload");
    setFailure(null);
    try {
      const bitmap = await createImageBitmap(file).catch(() => null);
      if (!bitmap) {
        setFailure("تعذر فتح هذه الصورة. جرّب صورة أخرى PNG أو JPEG.");
        return;
      }
      const stored = await api.files.upload(orgId, file, "general");
      queryClient.setQueryData(designImageKey(orgId, stored.id), bitmap);
      return imageLayer(stored.id, bitmap.width, bitmap.height);
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setBusy(null);
    }
  };
  const run = async (kind: "pdf" | "png" | "send", action: () => Promise<void>) => {
    setBusy(kind);
    setFailure(null);
    try {
      await action();
    } catch (e) {
      setFailure(e instanceof ApiError ? messageFor(e) : "تعذر تجهيز الملف. حاول مرة أخرى.");
    } finally {
      setBusy(null);
    }
  };
  const send = () =>
    run("send", async () => {
      if (!(await saver.flush())) return;
      const file = await designPdf(work.name, doc, images);
      const stored = await api.files.upload(orgId, file, "rfq");
      const colors = colorsOf(doc).length;
      const handoff: Handoff = {
        name: work.name.trim() || PRODUCTS[doc.product].name,
        packaging: PRODUCTS[doc.product].packaging,
        length_mm: doc.size.length_mm,
        width_mm: doc.size.width_mm,
        height_mm: doc.product === "food_wrap" ? null : doc.size.height_mm,
        // A photo has more colours than can be counted here.
        colors: colors <= 12 && imageIds(doc).length === 0 ? colors : null,
        file: { id: stored.id, filename: stored.filename, size: stored.size_bytes },
      };
      await navigate(`/o/${orgId}/rfqs/new`, { state: { design: handoff } });
    });
  const blank = sidesOf(doc).every((s) => isPlain(artOf(doc, s)));
  // Export needs every picture that can still arrive.
  const exportable = busy === null && !loading;

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to={`/o/${orgId}/tools`} aria-label="كل التصميمات" className="grid size-11 place-items-center rounded-control border border-outline-variant bg-surface-lowest hover:bg-surface-low">
          <BackIcon size={20} />
        </Link>
        <div className="flex min-w-0 flex-1 basis-56 flex-col">
          <h1 className="sr-only">تصميم {work.name}</h1>
          <input
            aria-label="اسم التصميم"
            maxLength={100}
            readOnly={readOnly}
            value={work.name}
            onChange={(e) => {
              set({ name: e.target.value, document: doc }, "name");
            }}
            className="w-full min-w-0 rounded-sm border border-transparent bg-transparent text-title font-bold hover:border-outline-variant focus:border-primary"
          />
          <span className="flex flex-wrap items-center gap-x-2 text-body-sm text-on-surface-variant">
            {PRODUCTS[doc.product].name}
            {!readOnly && <Status status={status} />}
          </span>
        </div>
        {!readOnly && (
          <div className="flex">
            <IconButton label="تراجع" disabled={!history.canUndo} onClick={undo}><UndoIcon size={20} /></IconButton>
            <IconButton label="إعادة" disabled={!history.canRedo} onClick={redo}><RedoIcon size={20} /></IconButton>
          </div>
        )}
        <Button variant="secondary" loading={busy === "pdf"} disabled={!exportable} onClick={() => void run("pdf", async () => { saveFile(await designPdf(work.name, doc, images)); })}>
          <DownloadIcon size={18} />
          PDF
        </Button>
        <Button variant="secondary" loading={busy === "png"} disabled={!exportable} onClick={() => void run("png", async () => { saveFile(await designPng(work.name, doc, images, angle.yaw, angle.pitch)); })}>
          <DownloadIcon size={18} />
          صورة
        </Button>
        {!readOnly && (
          <Button loading={busy === "send"} disabled={!exportable || blank || status === "conflict"} onClick={() => void send()}>
            اطلب عروض أسعار بالتصميم
          </Button>
        )}
      </div>

      {status === "conflict" && (
        <Notice tone="error" action={<Button variant="secondary" onClick={onReload}>تحميل النسخة الأحدث</Button>}>
          تغيّر هذا التصميم أو حُذف من جهاز آخر، فتوقف الحفظ هنا حتى لا نمسح شغل غيرك.
        </Notice>
      )}
      {failure && (
        <Notice tone="error" action={status === "failed" ? <Button variant="secondary" onClick={() => void saver.flush()}>حفظ الآن</Button> : undefined}>
          {failure}
        </Notice>
      )}
      {missing > 0 && <Notice tone="warning">تعذر تحميل {missing === 1 ? "صورة" : `${String(missing)} صور`} في هذا التصميم. احذفها أو ارفعها مرة أخرى.</Notice>}

      <div className={readOnly ? "grid gap-4 xl:grid-cols-[1fr_17rem]" : "grid items-start gap-4 lg:grid-cols-[17rem_1fr] 2xl:grid-cols-[18rem_1fr_18rem]"}>
        {!readOnly && (
          <Card className="order-2 flex flex-col gap-5 p-4 lg:order-none lg:max-h-[calc(100dvh-7rem)] lg:overflow-y-auto">
            {layer && view === "side" && (
              <>
                <LayerPanel
                  key={layer.id}
                  doc={doc}
                  side={side}
                  layer={layer}
                  onChange={change}
                  onRemove={() => { remove(layer.id); }}
                  onDuplicate={() => { add({ ...layer, id: newId(), x: Math.min(layer.x + 0.05, 1.3), y: Math.min(layer.y + 0.05, 1.3) }); }}
                />
                <hr className="border-outline-variant" />
              </>
            )}
            <ToolPanel doc={doc} side={side} brand={organization.name.slice(0, 40)} onChange={change} onAdd={add} uploading={busy === "upload"} onUpload={(file) => void upload(file).then((next) => { if (next) add(next); })} />
          </Card>
        )}
        <Card className="flex min-w-0 flex-col gap-4 p-4">
          <Choices<View> label="طريقة العرض" value={view} options={[["side", "تصميم الأوجه"], ["model", "مجسم"], ["flat", "مفرود"]]} onChange={setView} />
          {view === "side" && (
            <>
              {sidesOf(doc).length > 1 && (
                <Choices
                  label="الوجه"
                  value={side}
                  options={PRODUCTS[doc.product].sides}
                  onChange={(next) => {
                    setSide(next);
                    setSelected(null);
                  }}
                />
              )}
              <Stage doc={doc} side={side} images={images} selected={selected} readOnly={readOnly} onSelect={setSelected} onChange={change} onRemove={remove} />
            </>
          )}
          {view === "model" && <TurningModel doc={doc} images={images} angle={angle} onAngle={setAngle} className="h-[min(34rem,62vh)]" />}
          {view === "flat" && <Flat doc={doc} images={images} />}
        </Card>
        <div className="order-3 flex min-w-0 flex-col gap-4 lg:order-none lg:col-span-2 lg:grid lg:grid-cols-2 2xl:col-span-1 2xl:flex">
          {view !== "model" && (
            <Card className="p-4">
              <TurningModel doc={doc} images={images} angle={angle} onAngle={setAngle} className="h-56" />
            </Card>
          )}
          {!readOnly && (
            <Card className="p-4">
              <LayerList doc={doc} side={side} selected={selected} onChange={change} onSelect={(id) => { setSelected(id); setView("side"); }} />
            </Card>
          )}
        </div>
      </div>
      <p className="text-body-sm text-on-surface-variant">
        التصميم مرجع للمصنع يوضح الشكل والألوان، وليس ملف طباعة نهائياً. المصنع يراجع مقاسات القص والطي قبل الإنتاج.
      </p>
    </div>
  );
}

function Flat({ doc, images }: { doc: Doc; images: ReturnType<typeof useDesignImages>["images"] }) {
  const draw = useCallback(
    (ctx: CanvasRenderingContext2D, w: number, h: number) => {
      drawFlat(ctx, w, h, doc, renderFaces(doc, images, 700), getComputedStyle(ctx.canvas).color);
    },
    [doc, images],
  );
  return <Picture label={`الشكل المفرود: ${PRODUCTS[doc.product].name}`} draw={draw} className="h-[min(34rem,62vh)] text-on-surface-variant" />;
}

function Status({ status }: { status: SaveStatus }) {
  const saving = status === "pending" || status === "saving";
  return (
    <span role="status" className="flex items-center gap-1.5">
      <span aria-hidden="true">·</span>
      {saving && <Spinner />}
      {status === "saved" && <CheckIcon size={14} className="text-success" />}
      {saving ? "جارٍ الحفظ" : status === "saved" ? "محفوظ" : "غير محفوظ"}
    </span>
  );
}

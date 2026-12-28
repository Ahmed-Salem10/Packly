import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import type { Design } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { BackIcon, CheckIcon, DownloadIcon, LayersIcon, RedoIcon, UndoIcon } from "../../components/icons";
import { Button, Notice, Spinner, cx } from "../../components/ui";
import type { SaveStatus } from "../../features/designs/autosave";
import { Autosaver } from "../../features/designs/autosave";
import { canvasOf } from "../../features/designs/draw";
import { designPdf, finishText } from "../../features/designs/exportDesign";
import type { Handoff } from "../../features/designs/handoff";
import { readAsk } from "../../features/designs/handoff";
import type { Sheet } from "../../features/designs/layers";
import { editable, group, moveBy, pasted, reorder, ungroup } from "../../features/designs/layers";
import type { Doc, Layer, Side } from "../../features/designs/model";
import { MAX_LAYERS, PRODUCTS, artOf, colorsOf, hasGradient, imageIds, isPlain, mainSide, sideName, sideSize, sidesOf, sourceIds, structureOf, withSide } from "../../features/designs/model";
import type { Finding } from "../../features/designs/preflight";
import { preflight } from "../../features/designs/preflight";
import { designImageKey, designsKey, uploadsKey, useBrandKit, useDesign, useDesignImages } from "../../features/designs/queries";
import type { Draft } from "../../features/designs/recovery";
import { dropDraft, keepDraft, readDraft } from "../../features/designs/recovery";
import { SvgError } from "../../features/designs/svgImport";
import { formatCairo } from "../../features/cairoTime";
import { MAX_UPLOAD_BYTES } from "../../features/files/upload";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard } from "../factory/common";
import { NotFoundPage } from "../NotFoundPage";
import { useOrgDetail } from "../organizations/OrgLayout";
import { BuyerOnly } from "../rfq/common";
import { BrandColors, IconButton } from "./controls";
import { CheckDialog, ExportDialog, KeysDialog, VersionsDialog, fileFailure } from "./Dialogs";
import { CheckListIcon, HistoryIcon, KeyboardIcon, SlidersIcon } from "./icons";
import { LayerList } from "./LayerList";
import type { Angle } from "./Model";
import { TurningModel, startAngle } from "./Model";
import type { Panel } from "./Panels";
import { PANELS, ToolPanel, storeImage } from "./Panels";
import { Properties } from "./Properties";
import { Stage } from "./Stage";
import type { Studio } from "./studio";
import { useHistory } from "./useHistory";
import { Flat } from "./VersionView";

/** `/o/:orgId/tools/designs/:designId`: the packaging design studio. */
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
type Tab = Panel | "layers" | "selected";
type Dialog = "export" | "check" | "send" | "versions" | "keys";

// Copied elements, for every design of the same organization.
let clip: { orgId: string; layers: Layer[] } | null = null;
const MOST_FILES = 10;

/** Room for the properties beside the design; without it they share the tool panel. */
function useWide(): boolean {
  const query = "(min-width: 1180px)";
  const read = () => typeof window.matchMedia !== "function" || window.matchMedia(query).matches;
  const [wide, setWide] = useState(read);
  useEffect(() => {
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia(query);
    const change = () => { setWide(media.matches); };
    media.addEventListener("change", change);
    return () => { media.removeEventListener("change", change); };
  }, []);
  return wide;
}

function Editor({ design, onReload }: { design: Design; onReload: () => void }) {
  const { organization, role } = useOrgDetail();
  const orgId = organization.id;
  const readOnly = role === "viewer";
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const wide = useWide();
  const history = useHistory<Work>({ name: design.name, document: design.document });
  const { value: work, set, undo, redo } = history;
  const doc = work.document;
  const [wanted, setSide] = useState<Side>(() => mainSide(design.document.product));
  const side = sidesOf(doc).includes(wanted) ? wanted : mainSide(doc.product);
  const [ids, setIds] = useState<ReadonlySet<string>>(new Set());
  const [editing, setEditing] = useState<string | null>(null);
  const [view, setView] = useState<View>("side");
  const [tab, setTab] = useState<Tab | null>(() => (readOnly ? (wide ? null : "layers") : wide ? "templates" : null));
  const ask = readAsk(useLocation().state);
  const [dialog, setDialog] = useState<Dialog | null>(() => (ask && !readOnly ? "send" : null));
  const [angle, setAngle] = useState<Angle>(() => startAngle(design.document));
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [saveFailure, setSaveFailure] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const [draft, setDraft] = useState<Draft | null>(() => {
    const kept = readOnly ? null : readDraft(design.id);
    return kept && JSON.stringify([kept.name, kept.document]) !== JSON.stringify([design.name, design.document]) ? kept : null;
  });
  const { images, missing, loading } = useDesignImages(orgId, doc);
  const brandColors = useBrandKit(orgId).data?.kit.colors;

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
          setSaveFailure(next === "failed" ? messageFor(error) : null);
          if (next === "saved") dropDraft(design.id);
        },
      ),
  );
  const latest = useRef(work);
  useEffect(() => {
    latest.current = work;
    if (readOnly) return;
    saver.change(work);
    if (!saver.dirty) return;
    // Until the server has it, this device does.
    const timer = setTimeout(() => {
      if (saver.dirty) keepDraft(design.id, { version: saver.base, at: Date.now(), ...work });
    }, 300);
    return () => { clearTimeout(timer); };
  }, [saver, work, readOnly, design.id]);
  const open = useRef(false);
  useEffect(() => {
    open.current = true;
    const warn = (e: BeforeUnloadEvent) => {
      if (saver.dirty) {
        keepDraft(design.id, { version: saver.base, at: Date.now(), ...latest.current });
        e.preventDefault();
      }
    };
    const online = () => { if (saver.dirty) void saver.flush(); };
    window.addEventListener("beforeunload", warn);
    window.addEventListener("online", online);
    return () => {
      open.current = false;
      window.removeEventListener("beforeunload", warn);
      window.removeEventListener("online", online);
      if (saver.dirty) keepDraft(design.id, { version: saver.base, at: Date.now(), ...latest.current });
      // One last try; what does not arrive waits on this device.
      void saver.flush().then(() => { if (!open.current) saver.stop(); });
    };
  }, [saver, design.id]);

  const layers = artOf(doc, side).layers;
  const mm = sideSize(doc, side);
  const sheet = useMemo<Sheet>(() => ({ w: mm.w, h: mm.h, ctx: canvasOf(1, 1)[1] }), [mm.w, mm.h]);
  const change = useCallback((document: Doc, key?: string) => { set({ name: work.name, document }, key); }, [set, work.name]);
  const s: Studio = {
    orgId, designId: design.id, brand: organization.name.slice(0, 40), doc, side, images, readOnly, layers, ids, sheet,
    chosen: layers.filter((l) => ids.has(l.id)),
    change,
    setLayers: (next, key) => { change(withSide(doc, side, { layers: next }), key); },
    select: (next) => { setIds(new Set(next)); },
    add: (next) => {
      if (next.length === 0) return;
      if (layers.length + next.length > MAX_LAYERS) {
        setFailure(`الحد الأقصى ${String(MAX_LAYERS)} عنصر على الوجه الواحد.`);
        return;
      }
      change(withSide(doc, side, { layers: [...layers, ...next] }));
      setIds(new Set(next.map((l) => l.id)));
      setView("side");
    },
    remove: () => {
      const gone = new Set(layers.filter((l) => ids.has(l.id) && !l.locked).map((l) => l.id));
      if (gone.size === 0) return;
      change(withSide(doc, side, { layers: layers.filter((l) => !gone.has(l.id)) }));
      setIds(new Set());
    },
    fail: setFailure,
  };
  const goTo = (next: Side) => {
    setSide(next);
    setIds(new Set());
    setEditing(null);
    setView("side");
  };

  const copy = () => {
    if (s.chosen.length === 0) return;
    clip = { orgId, layers: s.chosen };
    // Replaces an older picture on the clipboard, so paste gives the newest.
    void (navigator.clipboard as Clipboard | undefined)?.writeText("Packly").catch(() => undefined);
  };
  const pasteLayers = () => { if (clip?.orgId === orgId) s.add(pasted(clip.layers)); };
  const pasteTimer = useRef<ReturnType<typeof setTimeout>>(undefined);
  const keys = (e: KeyboardEvent) => {
    if (readOnly || dialog || view !== "side" || !(e.target instanceof HTMLElement) || e.target.closest("[role=dialog]")) return;
    if (e.target.matches("textarea, select, input:not([type=range]):not([type=color])")) return;
    // The place on the keyboard, so shortcuts work while typing Arabic.
    const key = /^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase() : e.code === "BracketLeft" ? "[" : e.code === "BracketRight" ? "]" : e.key;
    const run = (action: () => void) => {
      e.preventDefault();
      action();
    };
    if (e.ctrlKey || e.metaKey) {
      if (key === "z") run(e.shiftKey ? redo : undo);
      else if (key === "y") run(redo);
      else if (key === "a") run(() => { s.select(layers.filter(editable).map((l) => l.id)); });
      else if (key === "d") run(() => { s.add(pasted(s.chosen)); });
      else if (key === "g") run(() => { s.setLayers(e.shiftKey ? ungroup(layers, ids) : group(layers, ids)); });
      else if (key === "c" && s.chosen.length > 0) run(copy);
      else if (key === "x" && s.chosen.length > 0) run(() => { copy(); s.remove(); });
      else if (key === "v") pasteTimer.current = setTimeout(pasteLayers, 60); // unless a picture arrives first
      return;
    }
    if (e.altKey || ids.size === 0 || e.target.matches("input") || e.target.closest("[data-tools]")) return;
    const step = e.shiftKey ? 10 : 1;
    const by = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[key];
    if (by) run(() => { s.setLayers(moveBy(layers, ids, (by[0] ?? 0) / mm.w, (by[1] ?? 0) / mm.h), `keys-${[...ids].join()}`); });
    else if (key === "Delete" || key === "Backspace") run(s.remove);
    else if (key === "Escape") run(() => { s.select([]); });
    else if (key === "[" || key === "]") run(() => { s.setLayers(reorder(layers, ids, key === "]" ? "forward" : "backward")); });
    else if (key === "Enter" && s.chosen.length === 1 && s.chosen[0]?.type === "text" && !s.chosen[0].locked) run(() => { setEditing(s.chosen[0]?.id ?? null); });
  };
  const pastePicture = (e: ClipboardEvent) => {
    if (readOnly || dialog || view !== "side" || (e.target instanceof HTMLElement && e.target.matches("textarea, input"))) return;
    const file = [...(e.clipboardData?.files ?? [])].find((f) => f.type === "image/png" || f.type === "image/jpeg");
    if (!file) return;
    clearTimeout(pasteTimer.current);
    setFailure(null);
    if (file.size > MAX_UPLOAD_BYTES) {
      setFailure("حجم الصورة أكبر من 10 ميجابايت.");
      return;
    }
    void storeImage(orgId, file, (id, bitmap) => {
      queryClient.setQueryData(designImageKey(orgId, id), bitmap);
      void queryClient.invalidateQueries({ queryKey: uploadsKey(orgId) });
    }).then((layer) => { now.current.add([layer]); }, (err: unknown) => { setFailure(err instanceof SvgError ? err.message : messageFor(err)); });
  };
  // The newest handlers, without listening again after every change.
  const now = useRef({ keys, pastePicture, add: s.add });
  useEffect(() => { now.current = { keys, pastePicture, add: s.add }; });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { now.current.keys(e); };
    const onPaste = (e: ClipboardEvent) => { now.current.pastePicture(e); };
    window.addEventListener("keydown", onKey);
    window.addEventListener("paste", onPaste);
    return () => {
      window.removeEventListener("keydown", onKey);
      window.removeEventListener("paste", onPaste);
    };
  }, []);

  const send = async () => {
    setSending(true);
    setFailure(null);
    try {
      if (!(await saver.flush())) throw new SvgError("لم يُحفظ التصميم بعد. راجع اتصالك بالإنترنت ثم حاول مرة أخرى.");
      const frozen = await api.designs.freeze(orgId, design.id, saver.base, "submitted");
      // Everything below comes from the frozen copy, not from the open page.
      const { document: fixed, name } = await api.designs.version(orgId, frozen.id);
      const sources = await originals(orgId, sourceIds(fixed));
      const stored = await api.files.upload(orgId, await designPdf(name, fixed, images, frozen), "rfq");
      const colors = colorsOf(fixed).length;
      const finishing = finishText(fixed);
      const handoff: Handoff = {
        name,
        packaging: PRODUCTS[fixed.product].packaging,
        length_mm: fixed.size.length_mm,
        width_mm: fixed.size.width_mm,
        height_mm: fixed.product === "food_wrap" || fixed.product === "custom_dieline" ? null : fixed.size.height_mm,
        // A photo or a blend has more colours than can be counted here.
        colors: colors <= 12 && imageIds(fixed).length === 0 && !hasGradient(fixed) ? colors : null,
        notes: [
          `الشكل: ${structureOf(fixed).name}${fixed.dieline ? ` (قالب ${fixed.dieline.name})` : ""}.`,
          ...(ask?.picture ? ["عايزين تغليف زي اللي في الصورة المرفقة، بالاسم بتاعنا."] : []),
          ...(finishing ? [`التشطيب المطلوب: ${finishing}.`] : []),
        ].join("\n"),
        shape: ask?.shape ?? (fixed.product === "custom_dieline" ? "" : PRODUCTS[fixed.product].name),
        quantity: ask?.quantity ?? null,
        files: [...[stored, ...sources].map((f) => ({ id: f.id, filename: f.filename, size: f.size_bytes })), ...(ask?.picture ? [ask.picture] : [])],
        version: { id: frozen.id, number: frozen.number },
      };
      await navigate(`/o/${orgId}/rfqs/new`, { state: { design: handoff } });
    } catch (e) {
      setFailure(e instanceof SvgError ? e.message : fileFailure(e));
    } finally {
      setSending(false);
    }
  };
  const base = async () => ((await saver.flush()) ? saver.base : null);
  const findings = useMemo(() => (dialog === "check" || dialog === "send" ? preflight(doc, images, missing) : []), [dialog, doc, images, missing]);
  const show = (f: Finding) => {
    setDialog(null);
    if (f.side) setSide(f.side);
    if (f.layerId) setIds(new Set([f.layerId]));
    setView("side");
  };

  const tabs: [Tab, string, (typeof PANELS)[number][2]][] = [
    ...(readOnly ? [] : PANELS.map((p): [Tab, string, (typeof PANELS)[number][2]] => [...p])),
    ...(wide ? [] : [["layers", "الطبقات", LayersIcon] as [Tab, string, typeof LayersIcon], ...(readOnly ? [] : [["selected", "العنصر", SlidersIcon] as [Tab, string, typeof LayersIcon]])]),
  ];
  const tool = tab === "layers" || tab === "selected" ? null : tab;
  const shown = tab !== null && (!wide || tool !== null);
  return (
    <BrandColors.Provider value={useMemo(() => brandColors?.map((c) => c.color) ?? [], [brandColors])}>
      <div className="fixed inset-0 z-30 flex flex-col bg-surface">
        <header className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-outline-variant bg-surface-lowest px-2 py-1.5 sm:px-3">
          <Link to={`/o/${orgId}/tools`} aria-label="كل التصميمات" title="كل التصميمات" className="grid size-10 shrink-0 place-items-center rounded-control hover:bg-surface-low">
            <BackIcon size={20} />
          </Link>
          <div className="flex min-w-0 flex-1 basis-40 flex-col">
            <h1 className="sr-only">تصميم {work.name}</h1>
            <input
              aria-label="اسم التصميم"
              maxLength={100}
              readOnly={readOnly}
              value={work.name}
              onChange={(e) => { set({ name: e.target.value, document: doc }, "name"); }}
              className="h-7 w-full min-w-0 max-w-md rounded-sm border border-transparent bg-transparent px-1 text-label font-bold hover:border-outline-variant focus:border-primary"
            />
            <span className="flex items-center gap-x-2 px-1 text-label-sm text-on-surface-variant">
              <span className="truncate">{PRODUCTS[doc.product].name}</span>
              {!readOnly && <Status status={status} />}
            </span>
          </div>
          <div className="flex items-center">
            {!readOnly && (
              <>
                <IconButton label="تراجع" disabled={!history.canUndo} onClick={undo}><UndoIcon size={20} /></IconButton>
                <IconButton label="إعادة" disabled={!history.canRedo} onClick={redo}><RedoIcon size={20} /></IconButton>
              </>
            )}
            <IconButton label="نسخ التصميم" onClick={() => { setDialog("versions"); }}><HistoryIcon size={20} /></IconButton>
            {!readOnly && <IconButton label="فحص التصميم" onClick={() => { setDialog("check"); }}><CheckListIcon size={20} /></IconButton>}
            <span className="hidden sm:block"><IconButton label="اختصارات لوحة المفاتيح" onClick={() => { setDialog("keys"); }}><KeyboardIcon size={20} /></IconButton></span>
            <IconButton label="تصدير" disabled={loading} onClick={() => { setDialog("export"); }}><DownloadIcon size={20} /></IconButton>
          </div>
          {!readOnly && (
            <Button className="h-10 max-sm:px-3" disabled={loading || status === "conflict"} aria-label="اطلب عروض أسعار بالتصميم" onClick={() => { setFailure(null); setDialog("send"); }}>
              <span className="max-sm:hidden">اطلب عروض أسعار بالتصميم</span>
              <span className="sm:hidden">اطلب سعر</span>
            </Button>
          )}
        </header>

        <div className="flex flex-col gap-2 empty:hidden [&>*]:mx-3 [&>*]:mt-2">
          {status === "conflict" && (
            <Notice tone="error" action={<Button variant="secondary" onClick={onReload}>تحميل النسخة الأحدث</Button>}>
              تغيّر هذا التصميم أو حُذف من جهاز آخر، فتوقف الحفظ هنا حتى لا نمسح شغل غيرك. تعديلاتك محفوظة على هذا الجهاز ويمكنك استرجاعها بعد التحميل.
            </Notice>
          )}
          {draft && status !== "conflict" && (
            <Notice
              tone="info"
              action={
                <span className="flex flex-wrap gap-2">
                  <Button variant="secondary" className="h-9" onClick={() => { set({ name: draft.name, document: draft.document }); setIds(new Set()); setDraft(null); }}>استرجعها</Button>
                  <Button variant="ghost" className="h-9" onClick={() => { if (status === "saved") dropDraft(design.id); setDraft(null); }}>تجاهلها</Button>
                </span>
              }
            >
              وجدنا على هذا الجهاز تعديلات من {formatCairo(new Date(draft.at).toISOString())} لم تصل للسيرفر.
              {draft.version !== design.version && " التصميم تغيّر بعدها، واسترجاعها يحل محل الموجود الآن."}
            </Notice>
          )}
          {saveFailure && status !== "conflict" && (
            <Notice tone="warning" action={<Button variant="secondary" className="h-9" onClick={() => void saver.flush()}>حفظ الآن</Button>}>
              {saveFailure} تعديلاتك محفوظة على هذا الجهاز، وسنعيد المحاولة تلقائياً.
            </Notice>
          )}
          {failure && dialog !== "send" && <Notice tone="error" action={<Button variant="ghost" className="h-9" onClick={() => { setFailure(null); }}>إخفاء</Button>}>{failure}</Notice>}
          {missing.size > 0 && <Notice tone="warning">تعذر تحميل {missing.size === 1 ? "صورة" : `${String(missing.size)} صور`} في هذا التصميم. احذفها أو ارفعها مرة أخرى.</Notice>}
        </div>

        <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
          {tabs.length > 0 && (
            <nav aria-label="أدوات الاستوديو" data-tools="" className="order-3 flex shrink-0 overflow-x-auto border-outline-variant bg-surface-lowest pb-[env(safe-area-inset-bottom)] max-lg:border-t lg:order-1 lg:w-20 lg:flex-col lg:overflow-y-auto lg:border-e">
              {tabs.map(([code, name, Icon]) => (
                <button
                  key={code}
                  type="button"
                  aria-expanded={tab === code}
                  onClick={() => { setTab(tab === code ? null : code); }}
                  className={cx(
                    "relative flex min-w-[4.5rem] shrink-0 flex-col items-center gap-1 px-1 py-2.5 text-label-sm font-semibold",
                    tab === code ? "bg-primary-container text-on-primary-container" : "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
                  )}
                >
                  <Icon size={20} />
                  {name}
                  {code === "selected" && ids.size > 0 && <span aria-hidden="true" className="absolute end-4 top-1.5 size-2 rounded-full bg-primary" />}
                </button>
              ))}
            </nav>
          )}
          {shown && (
            <div data-tools="" className="order-2 flex h-[42dvh] shrink-0 flex-col overflow-y-auto border-outline-variant bg-surface-lowest p-4 max-lg:border-t lg:h-auto lg:w-[19rem] lg:border-e">
              {tool && <ToolPanel s={s} panel={tool} />}
              {tab === "layers" && <LayerList s={s} />}
              {tab === "selected" && (s.chosen.length > 0 ? <Properties s={s} /> : <p className="text-body-sm text-on-surface-variant">اختر عنصراً على التصميم لتعدّله هنا.</p>)}
            </div>
          )}
          <div className="order-1 flex min-h-0 min-w-0 flex-1 flex-col lg:order-3">
            <div className="flex h-11 shrink-0 items-center gap-1 overflow-x-auto border-b border-outline-variant bg-surface-lowest px-2">
              <div role="group" aria-label="طريقة العرض" className="flex shrink-0 rounded-control bg-surface-low p-0.5">
                {([["side", "التصميم"], ["model", "مجسم"], ["flat", "مفرود"]] as [View, string][]).map(([v, name]) => (
                  <button key={v} type="button" aria-pressed={view === v} onClick={() => { setView(v); setEditing(null); }} className={cx("h-8 rounded-sm px-3 text-body-sm font-semibold", view === v ? "bg-surface-lowest shadow-sm" : "text-on-surface-variant hover:text-on-surface")}>{name}</button>
                ))}
              </div>
              {sidesOf(doc).length > 1 && (
                <div role="group" aria-label="الوجه" className="flex shrink-0 gap-1 ps-2">
                  {sidesOf(doc).map((x) => (
                    <button key={x} type="button" aria-pressed={x === side && view === "side"} onClick={() => { goTo(x); }} className={cx("flex h-8 items-center gap-1.5 whitespace-nowrap rounded-control px-2.5 text-body-sm font-semibold", x === side && view === "side" ? "bg-primary text-on-primary" : "text-on-surface-variant hover:bg-surface-low")}>
                      {sideName(doc, x)}
                      {!isPlain(artOf(doc, x)) && <span aria-hidden="true" className="size-1.5 rounded-full bg-current opacity-60" />}
                    </button>
                  ))}
                </div>
              )}
            </div>
            {view === "side" && <Stage key={side} s={s} editing={editing} onEdit={setEditing} extra={<span className="truncate whitespace-nowrap text-body-sm text-on-surface-variant"><bdi dir="ltr">{mm.w} × {mm.h}</bdi> مم</span>} />}
            {view === "model" && <div className="flex min-h-0 flex-1 flex-col overflow-y-auto"><TurningModel doc={doc} images={images} angle={angle} onAngle={setAngle} className="min-h-52 flex-1" /></div>}
            {view === "flat" && (
              <div className="flex min-h-0 flex-1 flex-col gap-2 p-4">
                <Flat doc={doc} images={images} className="min-h-0 flex-1" />
                <p className="text-center text-body-sm text-on-surface-variant">{doc.dieline ? `قالب المصنع: ${doc.dieline.name}` : "رسم توضيحي، وليس قالب قص. القالب الحقيقي يأتي من المصنع."}</p>
              </div>
            )}
          </div>
          {wide && (
            <aside aria-label="خصائص التصميم" className="order-4 flex w-72 shrink-0 flex-col gap-5 overflow-y-auto border-s border-outline-variant bg-surface-lowest p-4">
              {!readOnly && s.chosen.length > 0 ? <div data-tools=""><Properties s={s} /></div> : view !== "model" && <TurningModel small doc={doc} images={images} angle={angle} onAngle={setAngle} className="h-52" />}
              <div className="border-t border-outline-variant pt-4"><LayerList s={s} /></div>
            </aside>
          )}
        </div>
      </div>

      {dialog === "export" && <ExportDialog s={s} name={work.name} angle={angle} onClose={() => { setDialog(null); }} />}
      {dialog === "versions" && <VersionsDialog s={s} base={base} onRestored={onReload} onClose={() => { setDialog(null); }} />}
      {dialog === "keys" && <KeysDialog onClose={() => { setDialog(null); }} />}
      {(dialog === "check" || dialog === "send") && (
        <CheckDialog findings={findings} sending={dialog === "send"} busy={sending} failure={dialog === "send" ? failure : null} onShow={show} onSend={dialog === "send" ? () => void send() : null} onClose={() => { setDialog(null); setFailure(null); }} />
      )}
    </BrandColors.Provider>
  );
}

/** The PDFs placed in the design, to attach beside it. */
async function originals(orgId: string, wanted: string[]): Promise<{ id: string; filename: string; size_bytes: number }[]> {
  if (wanted.length === 0) return [];
  if (wanted.length >= MOST_FILES) throw new SvgError(`الطلب يقبل ${String(MOST_FILES)} مرفقات، والتصميم فيه ${String(wanted.length)} ملف PDF. قلّلها أولاً.`);
  const left = new Set(wanted);
  const found = [];
  for (let after = ""; ;) {
    const page = await api.files.list(orgId, after);
    for (const f of page.items) if (left.delete(f.id)) found.push(f);
    if (left.size === 0) return found;
    if (!page.next_cursor) throw new SvgError("ملف PDF أصلي في التصميم لم يعد موجوداً. ارفعه مرة أخرى أو احذف صورته.");
    after = page.next_cursor;
  }
}

function Status({ status }: { status: SaveStatus }) {
  const saving = status === "pending" || status === "saving";
  return (
    <span role="status" className="flex shrink-0 items-center gap-1.5">
      <span aria-hidden="true">·</span>
      {saving && <Spinner />}
      {status === "saved" && <CheckIcon size={14} className="text-success" />}
      {saving ? "جارٍ الحفظ" : status === "saved" ? "محفوظ" : "غير محفوظ"}
    </span>
  );
}

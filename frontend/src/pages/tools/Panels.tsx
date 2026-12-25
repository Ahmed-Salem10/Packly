import { useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { BrandKitContent } from "../../api/http";
import { api } from "../../api/http";
import { ImageIcon, LayersIcon, PlusIcon, RulerIcon, ShapesIcon, TextIcon, TrashIcon, BrushIcon, TagIcon } from "../../components/icons";
import { SelectField, TextAreaField } from "../../components/forms";
import { Button, Notice, Spinner, TextField, cx } from "../../components/ui";
import type { Art } from "../../features/designs/art";
import type { Images } from "../../features/designs/draw";
import { canvasOf } from "../../features/designs/draw";
import { FONTS } from "../../features/designs/fonts";
import { editable } from "../../features/designs/layers";
import type { Doc, Finish, Layer, Pattern, Template } from "../../features/designs/model";
import {
  COATINGS, FINISHES, MATERIALS, MAX_LAYERS, PALETTES, PATTERNS, PRODUCTS, SHAPE_NAMES, STRUCTURES, TEMPLATES, applySaved, applyTemplate, artOf, colorsOf,
  copyToAll, finishesOf, imageLayer, inkOn, newDoc, newId, shapeLayer, sidesOf, structureOf, textLayer, withSide,
} from "../../features/designs/model";
import { brandKey, designImageKey, designsKey, uploadsKey, useBrandKit, useDesignImages, useDesigns, useUploads } from "../../features/designs/queries";
import { SHAPES } from "../../features/designs/shapes";
import { SvgError, readSvg, svgLayers } from "../../features/designs/svgImport";
import { MAX_UPLOAD_BYTES } from "../../features/files/upload";
import { messageFor } from "../../lib/messages";
import { Choices, ColorField, GradientField, IconButton, NumberField, Slider, Toggle } from "./controls";
import { PaletteIcon, SparkIcon, UploadIcon } from "./icons";
import { ModelPicture } from "./Model";
import type { Studio } from "./studio";

export const PANELS = [
  ["templates", "قوالب", BrushIcon],
  ["text", "نص", TextIcon],
  ["elements", "عناصر", ShapesIcon],
  ["images", "صور وملفات", ImageIcon],
  ["brand", "علامتك", TagIcon],
  ["background", "الخلفية", PaletteIcon],
  ["size", "المقاس والشكل", RulerIcon],
  ["finish", "التشطيب", SparkIcon],
] as const;
export type Panel = (typeof PANELS)[number][0];

export function ToolPanel({ s, panel }: { s: Studio; panel: Panel }) {
  const full = s.layers.length >= MAX_LAYERS;
  const adds = panel === "text" || panel === "elements" || panel === "images";
  return (
    <section aria-label="أدوات التصميم" className="flex flex-col gap-4">
      <h2 className="text-title font-bold">{PANELS.find(([p]) => p === panel)?.[1]}</h2>
      {full && adds && <Notice tone="info">وصل هذا الوجه إلى {MAX_LAYERS} عنصراً، وهو الحد الأقصى. احذف عنصراً لتضيف غيره.</Notice>}
      {panel === "templates" && <Templates s={s} />}
      {panel === "text" && <TextPanel s={s} full={full} />}
      {panel === "elements" && <Elements s={s} full={full} />}
      {panel === "images" && <Files s={s} full={full} />}
      {panel === "brand" && <Brand s={s} full={full} />}
      {panel === "background" && <Background s={s} />}
      {panel === "size" && <SizePanel s={s} />}
      {panel === "finish" && <FinishPanel s={s} />}
    </section>
  );
}

const NO_IMAGES: Images = new Map();
const hint = "text-body-sm text-on-surface-variant";
const tile = "rounded-control border border-outline-variant bg-surface-low hover:border-primary disabled:cursor-not-allowed disabled:opacity-40";

// ───────────── templates ─────────────

function Templates({ s }: { s: Studio }) {
  const { doc, brand } = s;
  const queryClient = useQueryClient();
  const kit = useBrandKit(s.orgId).data?.kit;
  const saved = useDesigns(s.orgId, "template");
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const palettes = useMemo(() => {
    const [base, ink, accent] = (kit?.colors ?? []).map((c) => c.color);
    return base && ink ? [{ name: "ألوان علامتك", base, ink, accent: accent ?? ink }, ...PALETTES] : PALETTES;
  }, [kit]);
  const palette = palettes[index] ?? palettes[0];
  const own = saved.data?.pages.flatMap((p) => p.items) ?? [];
  if (!palette) return null;
  const refresh = () => queryClient.invalidateQueries({ queryKey: [...designsKey(s.orgId), "list", "template"] });
  const run = async (work: () => Promise<unknown>) => {
    setBusy(true);
    s.fail(null);
    try {
      await work();
      await refresh();
    } catch (e) {
      s.fail(messageFor(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="flex flex-col gap-4">
      <fieldset>
        <legend className="mb-2 text-label font-semibold">الألوان</legend>
        <div className="grid grid-cols-5 gap-2">
          {palettes.map((p, i) => (
            <button
              key={p.name}
              type="button"
              aria-label={p.name}
              title={p.name}
              aria-pressed={i === index}
              onClick={() => { setIndex(i); }}
              className={cx("flex h-9 overflow-hidden rounded-control border", i === index ? "border-primary outline-2 outline-offset-1 outline-primary" : "border-outline")}
            >
              {[p.base, p.ink, p.accent].map((c, n) => <span key={n} className="h-full flex-1" style={{ backgroundColor: c }} />)}
            </button>
          ))}
        </div>
      </fieldset>
      <ul className="grid grid-cols-3 gap-2 lg:grid-cols-2">
        {TEMPLATES.map((t) => (
          <li key={t.code}>
            <TemplateButton doc={doc} template={t} palette={palette} brand={brand} onPick={() => { s.change(applyTemplate(doc, t, palette, brand)); }} />
          </li>
        ))}
      </ul>
      <p className={hint}>القالب يستبدل التصميم الحالي على كل الأوجه، ويمكنك التراجع عنه.</p>
      <div className="flex flex-col gap-2 border-t border-outline-variant pt-4">
        <h3 className="text-label font-semibold">قوالب منشأتك</h3>
        {own.length === 0 && !saved.isPending && <p className={hint}>احفظ تصميمك كقالب ليستخدمه فريقك في أي منتج.</p>}
        <ul className="grid grid-cols-3 gap-2 lg:grid-cols-2">
          {own.map((d) => <SavedTemplate key={d.id} s={s} name={d.name} document={d.document} busy={busy} onRemove={() => void run(() => api.designs.remove(s.orgId, d.id))} />)}
        </ul>
        {saved.hasNextPage && <Button variant="secondary" onClick={() => void saved.fetchNextPage()}>عرض المزيد</Button>}
        <Button variant="secondary" loading={busy} onClick={() => void run(() => api.designs.create(s.orgId, `قالب ${PRODUCTS[doc.product].name}`, doc, "template"))}>احفظ التصميم الحالي كقالب</Button>
      </div>
    </div>
  );
}

function SavedTemplate({ s, name, document, busy, onRemove }: { s: Studio; name: string; document: Doc; busy: boolean; onRemove: () => void }) {
  const { images } = useDesignImages(s.orgId, document);
  return (
    <li className="relative">
      <button type="button" onClick={() => { s.change(applySaved(s.doc, document)); }} className={cx(tile, "flex w-full flex-col items-center gap-1 p-2 text-body-sm font-semibold")}>
        <ModelPicture doc={document} images={images} label="" className="h-20 w-full" />
        <span className="max-w-full truncate">{name}</span>
      </button>
      <span className="absolute end-0 top-0"><IconButton label={`حذف ${name}`} disabled={busy} onClick={onRemove}><TrashIcon size={16} /></IconButton></span>
    </li>
  );
}

function TemplateButton({ doc: { product, material, size, structure }, template, palette, brand, onPick }: { doc: Doc; template: Template; palette: (typeof PALETTES)[number]; brand: string; onPick: () => void }) {
  const make = useCallback(() => {
    if (product === "custom_dieline") return applyTemplate({ ...newDoc("food_wrap"), material, size }, template, palette, brand);
    return applyTemplate({ ...newDoc(product), material, size, structure: structure ?? null }, template, palette, brand);
  }, [product, material, size, structure, template, palette, brand]);
  const [sample, setSample] = useState({ make, doc: make() });
  if (sample.make !== make) setSample({ make, doc: make() });
  return (
    <button type="button" onClick={onPick} className={cx(tile, "flex w-full flex-col items-center gap-1 p-2 text-body-sm font-semibold")}>
      <ModelPicture doc={sample.doc} images={NO_IMAGES} label="" className="h-20 w-full" />
      {template.name}
    </button>
  );
}

// ───────────── text ─────────────

const PAIRS: { name: string; big: { text: string; font: string; bold: boolean }; small: { text: string; font: string } }[] = [
  { name: "فاخر", big: { text: "ذوق رفيع", font: "amiri", bold: true }, small: { text: "منذ ٢٠٢٥", font: "markazi" } },
  { name: "عصري", big: { text: "جديدنا", font: "tajawal", bold: true }, small: { text: "تصميم يليق بمنتجك", font: "tajawal" } },
  { name: "شعبي", big: { text: "على كيفك", font: "lalezar", bold: false }, small: { text: "طازج كل يوم", font: "almarai" } },
  { name: "تراثي", big: { text: "أصالة", font: "aref_ruqaa", bold: true }, small: { text: "صناعة مصرية", font: "el_messiri" } },
  { name: "English", big: { text: "ORIGINAL", font: "bebas", bold: false }, small: { text: "Made with care", font: "caveat" } },
  { name: "Elegant", big: { text: "Maison", font: "playfair", bold: true }, small: { text: "SINCE 2025", font: "montserrat" } },
];

function TextPanel({ s, full }: { s: Studio; full: boolean }) {
  const kit = useBrandKit(s.orgId).data?.kit;
  const color = inkOn(s.doc, s.side);
  const one = (text: string, change: Parameters<typeof textLayer>[1]) => { s.add([textLayer(text, { color, ...change })]); };
  return (
    <div className="flex flex-col gap-3">
      <Button block disabled={full} onClick={() => { one("عنوان كبير", { size: 0.18, font: kit?.heading_font ?? "cairo" }); }}>إضافة عنوان</Button>
      <Button block variant="secondary" disabled={full} onClick={() => { one("اكتب وصف المنتج هنا", { size: 0.08, bold: false, width: 0.8, font: kit?.body_font ?? "cairo" }); }}>إضافة نص</Button>
      <Button block variant="secondary" disabled={full} onClick={() => { one("YOUR BRAND", { font: "playfair", size: 0.12, spacing: 0.12 }); }}>إضافة نص إنجليزي</Button>
      <h3 className="mt-2 text-label font-semibold">أزواج جاهزة</h3>
      <ul className="grid grid-cols-2 gap-2">
        {PAIRS.map((p) => (
          <li key={p.name}>
            <button
              type="button"
              disabled={full}
              onClick={() => {
                const group = newId();
                s.add([
                  textLayer(p.big.text, { font: p.big.font, bold: p.big.bold, size: 0.2, color, y: 0.45, group }),
                  textLayer(p.small.text, { font: p.small.font, bold: false, size: 0.075, color, y: 0.45 + (0.17 * Math.min(s.sheet.w, s.sheet.h)) / s.sheet.h, group }),
                ]);
              }}
              className={cx(tile, "flex w-full flex-col items-center gap-0.5 px-2 py-3")}
            >
              <span style={{ fontFamily: `"${FONTS[p.big.font]?.family ?? ""}"`, fontWeight: p.big.bold ? 700 : 400 }} className="text-title">{p.big.text}</span>
              <span style={{ fontFamily: `"${FONTS[p.small.font]?.family ?? ""}"` }} className="text-label-sm">{p.small.text}</span>
            </button>
          </li>
        ))}
      </ul>
      <p className={hint}>اضغط مرتين على النص فوق التصميم لتكتب مباشرة.</p>
    </div>
  );
}

// ───────────── shapes and drawings ─────────────

function Elements({ s, full }: { s: Studio; full: boolean }) {
  const [art, setArt] = useState<typeof import("../../features/designs/art") | null>(null);
  const [query, setQuery] = useState("");
  useEffect(() => {
    let live = true;
    void import("../../features/designs/art").then((m) => { if (live) setArt(m); });
    return () => { live = false; };
  }, []);
  const q = query.trim();
  const shapes = Object.entries(SHAPE_NAMES).filter(([, name]) => name?.includes(q));
  return (
    <div className="flex flex-col gap-4">
      <TextField label="ابحث في العناصر" type="search" value={query} onChange={(e) => { setQuery(e.target.value); }} />
      {shapes.length > 0 && (
        <div>
          <h3 className="mb-2 text-label font-semibold">أشكال</h3>
          <ul className="grid grid-cols-6 gap-2 lg:grid-cols-5">
            {shapes.map(([code, name]) => (
              <li key={code}>
                <button
                  type="button"
                  disabled={full}
                  aria-label={`إضافة ${name ?? ""}`}
                  title={name}
                  onClick={() => { s.add([shapeLayer(code, code === "line" ? { w: 0.6, h: 0.3 } : {})]); }}
                  className={cx(tile, "grid aspect-square w-full place-items-center")}
                >
                  <svg viewBox="0 0 100 100" aria-hidden="true" className="size-7"><path d={SHAPES[code]} fill="currentColor" fillRule="evenodd" /></svg>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      {!art ? <Spinner label="جارٍ تحميل الرسومات" /> : art.ART.map(([title, list]) => {
        const found = list.filter((a) => a.name.includes(q) || title.includes(q));
        if (found.length === 0) return null;
        return (
          <div key={title}>
            <h3 className="mb-2 text-label font-semibold">{title}</h3>
            <ul className="grid grid-cols-6 gap-2 lg:grid-cols-5">
              {found.map((a) => <li key={a.code}><ArtButton art={a} module={art} disabled={s.layers.length + 2 > MAX_LAYERS} onPick={() => { s.add(art.artLayers(a, s.sheet, inkOn(s.doc, s.side))); }} /></li>)}
            </ul>
          </div>
        );
      })}
    </div>
  );
}

function ArtButton({ art, module, disabled, onPick }: { art: Art; module: typeof import("../../features/designs/art"); disabled: boolean; onPick: () => void }) {
  return (
    <button type="button" disabled={disabled} aria-label={`إضافة رسم ${art.name}`} title={art.name} onClick={onPick} className={cx(tile, "grid aspect-square w-full place-items-center")}>
      <svg viewBox="0 0 100 100" aria-hidden="true" className="size-9">
        {module.artPreview(art.code).map((l, i) => l.type === "path" && (
          <path key={i} d={l.d} fill="currentColor" opacity={l.opacity} transform={`translate(${String((l.x - l.w * 0.5) * 100)} ${String((l.y - l.h * 0.5) * 100)}) scale(${String(l.w)} ${String(l.h)})`} />
        ))}
      </svg>
    </button>
  );
}

// ───────────── pictures, SVG and PDF ─────────────

const ACCEPT = ".png,.jpg,.jpeg,.svg,.pdf";
interface PdfChoice {
  file: File;
  pages: number;
  page: number;
}

/** Uploads a picture to the organization's private files and returns its layer. */
export async function storeImage(orgId: string, file: File, keep: (id: string, bitmap: ImageBitmap) => void): Promise<Extract<Layer, { type: "image" }>> {
  const bitmap = await createImageBitmap(file).catch(() => null);
  if (!bitmap) throw new SvgError("تعذر فتح هذه الصورة. جرّب صورة أخرى PNG أو JPEG.");
  const stored = await api.files.upload(orgId, file, "general");
  keep(stored.id, bitmap);
  return imageLayer(stored.id, bitmap.width, bitmap.height);
}

function Files({ s, full }: { s: Studio; full: boolean }) {
  const queryClient = useQueryClient();
  const uploads = useUploads(s.orgId);
  const input = useRef<HTMLInputElement>(null);
  const [busy, setBusy] = useState(false);
  const [pdf, setPdf] = useState<PdfChoice | null>(null);
  const [partial, setPartial] = useState<{ text: string; file: File } | null>(null);
  const keep = (id: string, bitmap: ImageBitmap) => {
    queryClient.setQueryData(designImageKey(s.orgId, id), bitmap);
    void queryClient.invalidateQueries({ queryKey: uploadsKey(s.orgId) });
  };
  const run = async (work: () => Promise<void>) => {
    setBusy(true);
    s.fail(null);
    try {
      await work();
    } catch (e) {
      s.fail(e instanceof SvgError ? e.message : e instanceof Error && e.name === "PasswordException" ? "هذا الملف محمي بكلمة مرور. احفظ نسخة بدونها ثم ارفعها." : messageFor(e));
    } finally {
      setBusy(false);
    }
  };
  const take = (file: File) => run(async () => {
    setPartial(null);
    const name = file.name.toLowerCase();
    if (file.size > MAX_UPLOAD_BYTES) throw new SvgError("حجم الملف أكبر من 10 ميجابايت.");
    if (name.endsWith(".svg")) {
      const drawing = readSvg(await file.text());
      s.add(svgLayers(drawing, s.sheet, file.name.replace(/\.svg$/i, ""), MAX_LAYERS - s.layers.length));
      if (drawing.skipped.length > 0) setPartial({ text: `أضفنا الأشكال، ولم نستطع قراءة: ${drawing.skipped.join("، ")}.`, file });
    } else if (name.endsWith(".pdf")) {
      const { openPdf } = await import("../../features/designs/pdfImport");
      const opened = await openPdf(file).catch((e: unknown) => {
        if (e instanceof Error && e.name === "PasswordException") throw e;
        throw new SvgError("تعذر فتح ملف PDF. تأكد أنه سليم ثم حاول مرة أخرى.");
      });
      const pages = opened.numPages;
      await opened.loadingTask.destroy();
      if (pages > 1) setPdf({ file, pages, page: 1 });
      else await addPdf(file, 1);
    } else if (/\.(png|jpe?g)$/.test(name)) s.add([await storeImage(s.orgId, file, keep)]);
    else throw new SvgError("المسموح: PNG أو JPEG أو SVG أو PDF.");
  });
  const addPdf = async (file: File, page: number) => {
    const { openPdf, pdfPage } = await import("../../features/designs/pdfImport");
    const opened = await openPdf(file);
    try {
      const picture = await pdfPage(opened, page, file.name);
      // The original first: without it the picture alone would lose the real colours.
      const source = await api.files.upload(s.orgId, file, "rfq");
      const layer = await storeImage(s.orgId, picture, keep);
      s.add([{ ...layer, name: `${file.name.slice(0, 40)} · ${String(page)}`, source_file_id: source.id, source_page: page }]);
      setPdf(null);
    } finally {
      await opened.loadingTask.destroy();
    }
  };
  /** The browser's own picture of an SVG, for what cannot be read as outlines. */
  const asPicture = (file: File) => run(async () => {
    const url = URL.createObjectURL(new Blob([file], { type: "image/svg+xml" }));
    try {
      const image = new Image();
      image.src = url;
      await image.decode().catch(() => { throw new SvgError("تعذر تحويل هذا الملف إلى صورة."); });
      const [iw, ih] = [image.naturalWidth || 1000, image.naturalHeight || 1000];
      const k = 3000 / Math.max(iw, ih);
      const [canvas, ctx] = canvasOf(iw * k, ih * k);
      ctx?.drawImage(image, 0, 0, canvas.width, canvas.height);
      const blob = await new Promise<Blob | null>((done) => { canvas.toBlob(done, "image/png"); });
      if (!blob) throw new SvgError("تعذر تحويل هذا الملف إلى صورة.");
      const layer = await storeImage(s.orgId, new File([blob], file.name.replace(/\.svg$/i, ".png"), { type: "image/png" }), keep);
      s.setLayers([...s.layers.filter((l) => !s.ids.has(l.id)), layer]);
      s.select([layer.id]);
      setPartial(null);
    } finally {
      URL.revokeObjectURL(url);
    }
  });
  const items = uploads.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="flex flex-col gap-3">
      <input ref={input} type="file" accept={ACCEPT} className="sr-only" tabIndex={-1} aria-label="ملف للتصميم" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ""; if (file) void take(file); }} />
      <Button block loading={busy} disabled={full} onClick={() => { input.current?.click(); }}><UploadIcon size={18} />ارفع صورة أو SVG أو PDF</Button>
      <p className={hint}>حتى 10 ميجابايت. اللوجو أفضل بصيغة SVG، أو PNG بخلفية شفافة. يمكنك أيضاً لصق صورة بـ <bdi dir="ltr">Ctrl+V</bdi>.</p>
      {partial && (
        <Notice tone="warning" action={<Button variant="secondary" className="h-9" loading={busy} onClick={() => void asPicture(partial.file)}>أضفه كصورة كاملة بدلاً منها</Button>}>{partial.text}</Notice>
      )}
      {pdf && (
        <div className="flex flex-col gap-2 rounded-control border border-outline-variant p-3">
          <span className="truncate text-label font-semibold">{pdf.file.name}</span>
          <NumberField label={`الصفحة (من 1 إلى ${String(pdf.pages)})`} min={1} max={pdf.pages} value={pdf.page} onSet={(page) => { setPdf({ ...pdf, page: Math.round(page) }); }} />
          <Button loading={busy} onClick={() => void run(() => addPdf(pdf.file, pdf.page))}>أضف الصفحة</Button>
        </div>
      )}
      <p className={hint}>صفحة PDF تظهر كصورة داخل التصميم، والملف الأصلي يُرسل للمصنع مع الطلب. استخدم ملفات تملك حق استخدامها.</p>
      <h3 className="mt-1 text-label font-semibold">صورك المرفوعة</h3>
      {uploads.isPending ? <Spinner label="جارٍ تحميل صورك" /> : items.length === 0 ? <p className={hint}>لا توجد صور بعد.</p> : (
        <ul className="grid grid-cols-4 gap-2 lg:grid-cols-3">
          {items.map((f) => <li key={f.id}><Upload orgId={s.orgId} id={f.id} name={f.filename} disabled={full} onPick={(layer) => { s.add([layer]); }} /></li>)}
        </ul>
      )}
      {uploads.hasNextPage && <Button variant="secondary" loading={uploads.isFetchingNextPage} onClick={() => void uploads.fetchNextPage()}>عرض المزيد</Button>}
    </div>
  );
}

const pictureDoc = (id: string): Doc => ({ ...newDoc("food_wrap"), sides: { sheet: { background: null, pattern: null, layers: [imageLayer(id, 1, 1)] } } });
function Upload({ orgId, id, name, disabled, onPick }: { orgId: string; id: string; name: string; disabled: boolean; onPick: (layer: Layer) => void }) {
  const doc = useMemo(() => pictureDoc(id), [id]);
  const { images } = useDesignImages(orgId, doc);
  const image = images.get(id);
  const canvas = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const el = canvas.current;
    const ctx = el?.getContext("2d");
    if (!el || !ctx || !image) return;
    const k = Math.min(el.width / image.width, el.height / image.height);
    ctx.clearRect(0, 0, el.width, el.height);
    ctx.drawImage(image, (el.width - image.width * k) / 2, (el.height - image.height * k) / 2, image.width * k, image.height * k);
  }, [image]);
  return (
    <button type="button" disabled={disabled || !image} aria-label={`إضافة ${name}`} title={name} onClick={() => { if (image) onPick({ ...imageLayer(id, image.width, image.height), name: name.slice(0, 60) }); }} className={cx(tile, "w-full overflow-hidden p-1")}>
      <canvas ref={canvas} width={160} height={160} aria-hidden="true" className="aspect-square w-full" />
    </button>
  );
}

// ───────────── brand kit ─────────────

function Brand({ s, full }: { s: Studio; full: boolean }) {
  const queryClient = useQueryClient();
  const query = useBrandKit(s.orgId);
  const [busy, setBusy] = useState(false);
  const [color, setColor] = useState("#1577e0");
  if (query.isPending) return <Spinner label="جارٍ تحميل هوية العلامة" />;
  if (query.isError) return <Notice tone="error">{messageFor(query.error)}</Notice>;
  const { kit, version } = query.data;
  const save = async (next: Partial<BrandKitContent>) => {
    setBusy(true);
    s.fail(null);
    try {
      queryClient.setQueryData(brandKey(s.orgId), await api.brandKit.save(s.orgId, version, { ...kit, ...next }));
    } catch (e) {
      s.fail(messageFor(e));
      void query.refetch();
    } finally {
      setBusy(false);
    }
  };
  const fromDesign = colorsOf(s.doc).filter((c) => !kit.colors.some((k) => k.color === c));
  const picture = s.chosen.length === 1 && s.chosen[0]?.type === "image" ? s.chosen[0] : null;
  const known = picture && kit.logos.some((l) => l.file_id === picture.file_id);
  return (
    <div className="flex flex-col gap-5">
      <p className={hint}>ألوان وخطوط ولوجوهات منشأتك، يستخدمها كل الفريق. ألوانك تظهر أول كل قائمة ألوان.</p>
      <div className="flex flex-col gap-2">
        <h3 className="text-label font-semibold">الألوان ({kit.colors.length}/24)</h3>
        <ul className="flex flex-col gap-1">
          {kit.colors.map((c, i) => (
            <li key={c.color} className="flex items-center gap-2">
              <span className="size-8 shrink-0 rounded-sm border border-outline" style={{ backgroundColor: c.color }} />
              <span className="min-w-0 flex-1 truncate text-body-sm">{c.name || <bdi dir="ltr">{c.color}</bdi>}</span>
              <IconButton label={`حذف اللون ${c.color}`} disabled={busy} onClick={() => void save({ colors: kit.colors.filter((_, n) => n !== i) })}><TrashIcon size={16} /></IconButton>
            </li>
          ))}
        </ul>
        <div className="flex gap-2">
          <input type="color" aria-label="لون جديد لعلامتك" value={color} onChange={(e) => { setColor(e.target.value.toLowerCase()); }} className="h-10 w-12 cursor-pointer rounded-control border border-outline bg-surface-lowest p-1" />
          <Button variant="secondary" className="h-10 flex-1" disabled={busy || kit.colors.length >= 24 || kit.colors.some((c) => c.color === color)} onClick={() => void save({ colors: [...kit.colors, { name: "", color }] })}><PlusIcon size={16} />أضف اللون</Button>
        </div>
        {fromDesign.length > 0 && <Button variant="ghost" className="h-9" disabled={busy || kit.colors.length >= 24} onClick={() => void save({ colors: [...kit.colors, ...fromDesign.map((c) => ({ name: "", color: c }))].slice(0, 24) })}>أضف ألوان هذا التصميم ({fromDesign.length})</Button>}
      </div>
      <div className="flex flex-col gap-3">
        <h3 className="text-label font-semibold">الخطوط</h3>
        {([["heading_font", "خط العناوين"], ["body_font", "خط الكلام"]] as const).map(([key, label]) => (
          <SelectField key={key} label={label} disabled={busy} value={kit[key] ?? ""} onChange={(e) => void save({ [key]: e.target.value || null })}>
            <option value="">بدون اختيار</option>
            {Object.entries(FONTS).map(([code, f]) => <option key={code} value={code}>{f?.name}</option>)}
          </SelectField>
        ))}
        <Button variant="secondary" className="h-10" disabled={!kit.heading_font && !kit.body_font} onClick={() => {
          // The larger half of the texts on each side counts as headings.
          s.change({ ...s.doc, sides: Object.fromEntries(Object.entries(s.doc.sides).map(([side, art]) => {
            const most = Math.max(0, ...art.layers.map((l) => (l.type === "text" ? l.size : 0)));
            return [side, { ...art, layers: art.layers.map((l) => (l.type === "text" && editable(l) ? { ...l, font: (l.size >= most * 0.7 ? kit.heading_font : kit.body_font) ?? l.font } : l)) }];
          })) });
        }}>طبّق الخطوط على التصميم</Button>
      </div>
      <div className="flex flex-col gap-2">
        <h3 className="text-label font-semibold">اللوجوهات ({kit.logos.length}/12)</h3>
        <ul className="grid grid-cols-3 gap-2">
          {kit.logos.map((logo) => (
            <li key={logo.file_id} className="relative">
              <Upload orgId={s.orgId} id={logo.file_id} name={logo.name} disabled={full} onPick={(l) => { s.add([l]); }} />
              <span className="absolute end-0 top-0"><IconButton label={`حذف ${logo.name} من الهوية`} disabled={busy} onClick={() => void save({ logos: kit.logos.filter((l) => l.file_id !== logo.file_id) })}><TrashIcon size={14} /></IconButton></span>
            </li>
          ))}
        </ul>
        <Button variant="secondary" className="h-10" disabled={busy || !picture || Boolean(known) || kit.logos.length >= 12} onClick={() => { if (picture) void save({ logos: [...kit.logos, { name: picture.name ?? "لوجو", file_id: picture.file_id }] }); }}>احفظ الصورة المختارة كلوجو</Button>
        {!picture && <p className={hint}>اختر صورة على التصميم أولاً لتحفظها هنا.</p>}
      </div>
    </div>
  );
}

// ───────────── background ─────────────

function Background({ s }: { s: Studio }) {
  const { doc, side, change } = s;
  const art = artOf(doc, side);
  const pattern = art.pattern;
  const setPattern = (next: Pattern | null, key?: string) => { change(withSide(doc, side, { pattern: next }), key); };
  return (
    <div className="flex flex-col gap-4">
      <GradientField value={art.gradient ?? null} from={art.background ?? "#0b2545"} onChange={(gradient, key) => { change(withSide(doc, side, { gradient, ...(gradient ? { background: gradient.stops[0]?.color ?? null } : {}) }), key); }} />
      {!art.gradient && <ColorField label="لون الوجه" value={art.background ?? null} clear="لون الخامة" onChange={(background, key) => { change(withSide(doc, side, { background }), key); }} />}
      <Choices
        label="النقشة"
        value={pattern?.kind ?? "none"}
        options={[["none", "بدون نقشة"], ...Object.entries(PATTERNS).map(([k, v]): [string, string] => [k, v ?? ""])]}
        onChange={(kind) => { setPattern(kind === "none" ? null : { color: pattern?.color ?? inkOn(doc, side), scale: pattern?.scale ?? 0.12, kind }); }}
      />
      {pattern && (
        <>
          <ColorField label="لون النقشة" value={pattern.color} onChange={(color, key) => { if (color) setPattern({ ...pattern, color }, key); }} />
          <Slider label="حجم النقشة" min={3} max={50} unit="%" value={pattern.scale * 100} onChange={(v, key) => { setPattern({ ...pattern, scale: v / 100 }, key); }} />
        </>
      )}
      {sidesOf(doc).length > 1 && (
        <>
          <Button variant="secondary" onClick={() => { change({ ...doc, sides: Object.fromEntries(sidesOf(doc).map((x) => [x, { ...artOf(doc, x), background: art.background ?? null, gradient: art.gradient ?? null, pattern: art.pattern ?? null }])) }); }}>نفس الخلفية لكل الأوجه</Button>
          <Button variant="secondary" onClick={() => { change(copyToAll(doc, side)); }}><LayersIcon size={18} />انسخ هذا الوجه كاملاً للباقي</Button>
        </>
      )}
    </div>
  );
}

// ───────────── size, structure and margins ─────────────

function SizePanel({ s }: { s: Studio }) {
  const { doc, change } = s;
  const info = PRODUCTS[doc.product];
  const print = doc.print;
  return (
    <div className="flex flex-col gap-4">
      {STRUCTURES[doc.product].length > 1 && (
        <div className="flex flex-col gap-2">
          <span className="text-label font-semibold">شكل {info.name}</span>
          <Choices label="شكل المنتج" value={structureOf(doc).code} options={STRUCTURES[doc.product].map((x) => [x.code, x.name])} onChange={(structure) => { change({ ...doc, structure }); }} />
        </div>
      )}
      <div className="flex flex-col gap-2">
        <span className="text-label font-semibold">الخامة</span>
        <Choices label="الخامة" value={doc.material} options={Object.entries(MATERIALS).map(([k, m]): [Doc["material"], string] => [k as Doc["material"], m.name])} onChange={(material) => { change({ ...doc, material }); }} />
      </div>
      {info.fields.map(([key, label]) => (
        // A key per value: undo and templates refill the field.
        <SizeField key={`${key}-${String(doc.size[key])}`} label={`${label} (مم)`} value={doc.size[key]} onSet={(mm) => { change({ ...doc, size: { ...doc.size, [key]: mm } }); }} />
      ))}
      {doc.dieline ? (
        <p className={hint}>المقاس من ملف المصنع «{doc.dieline.name}»: <bdi dir="ltr">{doc.size.length_mm} × {doc.size.width_mm}</bdi> مم. لتغييره ارفع ملفاً جديداً من صفحة الأدوات.</p>
      ) : (
        <p className={hint}>المقاس من الخارج بالمليمتر، من 10 إلى 2000. الشكل والمفرود توضيحيان؛ قالب القص الحقيقي يأتي من المصنع.</p>
      )}
      <div className="flex flex-col gap-3 border-t border-outline-variant pt-4">
        <Toggle label="هوامش الطباعة" on={Boolean(print)} onChange={(on) => { change({ ...doc, print: on ? { bleed_mm: 0, safe_mm: 0, from_factory: false } : null }); }} />
        {print ? (
          <>
            <div className="flex gap-2">
              <NumberField label="زيادة القص (مم)" min={0} max={30} step={0.5} value={print.bleed_mm} onSet={(bleed_mm) => { change({ ...doc, print: { ...print, bleed_mm } }); }} />
              <NumberField label="مسافة الأمان (مم)" min={0} max={50} step={0.5} value={print.safe_mm} onSet={(safe_mm) => { change({ ...doc, print: { ...print, safe_mm } }); }} />
            </div>
            <Toggle label="هذه الأرقام من المصنع" on={print.from_factory} onChange={(from_factory) => { change({ ...doc, print: { ...print, from_factory } }); }} />
            <p className={hint}>الأحمر حول الوجه يُقص، والأخضر المتقطع حد الأمان للكلام.</p>
          </>
        ) : (
          <p className={hint}>كل مصنع له أرقامه، لذلك لا نضع رقماً من عندنا. اسأل المصنع ثم اكتبها هنا.</p>
        )}
      </div>
    </div>
  );
}

function SizeField({ label, value, onSet }: { label: string; value: number; onSet: (mm: number) => void }) {
  const [text, setText] = useState(String(value));
  const mm = Number(text);
  const valid = Number.isInteger(mm) && mm >= 10 && mm <= 2000;
  const commit = () => { if (valid && mm !== value) onSet(mm); };
  return (
    <TextField
      label={label}
      inputMode="numeric"
      value={text}
      error={valid ? undefined : "رقم صحيح من 10 إلى 2000."}
      onChange={(e) => { setText(e.target.value); }}
      onBlur={commit}
      onKeyDown={(e) => { if (e.key === "Enter") commit(); }}
    />
  );
}

// ───────────── finishing ─────────────

function FinishPanel({ s }: { s: Studio }) {
  const { doc, change, chosen } = s;
  const used = finishesOf(doc);
  const current = chosen.length > 0 && chosen.every((l) => l.finish === chosen[0]?.finish) ? (chosen[0]?.finish ?? "none") : "";
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <span className="text-label font-semibold">طلاء العبوة كلها</span>
        <Choices label="طلاء العبوة كلها" value={doc.coating ?? "none"} options={[["none", "بدون"], ...Object.entries(COATINGS)]} onChange={(c) => { change({ ...doc, coating: c === "none" ? null : (c as NonNullable<Doc["coating"]>) }); }} />
      </div>
      <div className="flex flex-col gap-2">
        <span className="text-label font-semibold">تشطيب العنصر المختار</span>
        {chosen.length === 0 ? <p className={hint}>اختر عنصراً على التصميم، مثل اللوجو، لتضع عليه فويل أو بروز.</p> : (
          <Choices label="تشطيب العنصر المختار" value={current} options={[["none", "بدون"], ...Object.entries(FINISHES)]} onChange={(f) => { s.setLayers(s.layers.map((l) => (s.ids.has(l.id) ? { ...l, finish: f === "none" ? null : (f as Finish) } : l))); }} />
        )}
      </div>
      {used.length > 0 && <p className="text-body-sm">المستخدم في التصميم: {used.map((f) => FINISHES[f]).join("، ")}</p>}
      <TextAreaField label="ملاحظات التشطيب للمصنع" rows={3} maxLength={500} value={doc.finish_notes ?? ""} onChange={(e) => { change({ ...doc, finish_notes: e.target.value || null }, "finish-notes"); }} />
      <p className={hint}>ألوان الفويل على الشاشة تقريبية. ملف المصنع فيه صفحة لكل تشطيب توضح مكانه، والمصنع يؤكد ما يقدّمه.</p>
    </div>
  );
}

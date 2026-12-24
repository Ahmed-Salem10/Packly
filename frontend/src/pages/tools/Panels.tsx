import { useCallback, useState } from "react";
import { FileDropzone } from "../../components/FileDropzone";
import { SelectField, TextAreaField } from "../../components/forms";
import { CopyIcon, ImageIcon, LayersIcon, RulerIcon, ShapesIcon, TextIcon, TrashIcon, UpIcon, BrushIcon, ChevronDownIcon } from "../../components/icons";
import { Button, Notice, TextField, cx } from "../../components/ui";
import type { Images } from "../../features/designs/draw";
import { FONTS } from "../../features/designs/fonts";
import type { Doc, Layer, Side, Template } from "../../features/designs/model";
import {
  MATERIALS, MAX_LAYERS, PALETTES, PATTERNS, PRODUCTS, SHAPE_NAMES, TEMPLATES, applyTemplate, artOf, copyToAll,
  describeLayer, moveLayer, newDoc, shapeLayer, sideSize, sidesOf, textLayer, withLayer, withSide,
} from "../../features/designs/model";
import { SHAPES } from "../../features/designs/shapes";
import { IMAGE_TYPES } from "../../features/files/upload";
import { ColorField, Choices, IconButton, Slider } from "./controls";
import { ModelPicture } from "./Model";
import { scaled } from "./Stage";

interface PanelProps {
  doc: Doc;
  side: Side;
  /** Changes with the same key join into one undo step. */
  onChange: (doc: Doc, key?: string) => void;
}

const TABS = [
  ["templates", "قوالب", BrushIcon],
  ["background", "الخلفية", LayersIcon],
  ["text", "نص", TextIcon],
  ["images", "صور", ImageIcon],
  ["shapes", "أشكال", ShapesIcon],
  ["size", "المقاس", RulerIcon],
] as const;
type Tab = (typeof TABS)[number][0];

export function ToolPanel(props: PanelProps & { brand: string; onAdd: (layer: Layer) => void; onUpload: (file: File) => void; uploading: boolean }) {
  const { doc, side, onAdd, onUpload, uploading } = props;
  const [tab, setTab] = useState<Tab>("templates");
  const [rejected, setRejected] = useState<string | null>(null);
  const full = artOf(doc, side).layers.length >= MAX_LAYERS;
  return (
    <section aria-label="أدوات التصميم" className="flex flex-col gap-4">
      <div role="group" aria-label="نوع الأداة" className="grid grid-cols-6 gap-1 lg:grid-cols-3">
        {TABS.map(([code, label, Icon]) => (
          <button
            key={code}
            type="button"
            aria-pressed={tab === code}
            onClick={() => { setTab(code); }}
            className={cx(
              "flex min-w-0 flex-col items-center gap-1 rounded-control px-1 py-2 text-label-sm font-semibold",
              tab === code ? "bg-primary-container text-on-primary-container" : "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
            )}
          >
            <Icon size={20} />
            {label}
          </button>
        ))}
      </div>
      {full && (tab === "text" || tab === "images" || tab === "shapes") && (
        <Notice tone="info">وصل هذا الوجه إلى {MAX_LAYERS} عنصراً، وهو الحد الأقصى. احذف عنصراً لتضيف غيره.</Notice>
      )}
      {tab === "templates" && <Templates {...props} />}
      {tab === "background" && <Background {...props} />}
      {tab === "text" && (
        <div className="flex flex-col gap-2">
          <Button block disabled={full} onClick={() => { onAdd(textLayer("عنوان كبير", { size: 0.18 })); }}>إضافة عنوان</Button>
          <Button block variant="secondary" disabled={full} onClick={() => { onAdd(textLayer("اكتب وصف المنتج هنا", { size: 0.08, bold: false })); }}>إضافة نص</Button>
          <Button block variant="secondary" disabled={full} onClick={() => { onAdd(textLayer("YOUR BRAND", { font: "playfair", size: 0.12, spacing: 0.12 })); }}>إضافة نص إنجليزي</Button>
          <p className="text-body-sm text-on-surface-variant">اختر النص على الرسم لتغيير الكلام والخط واللون.</p>
        </div>
      )}
      {tab === "images" && (
        <div className="flex flex-col gap-3">
          {rejected && <Notice tone="error">{rejected}</Notice>}
          <FileDropzone
            label="ارفع اللوجو أو صورة"
            hint="PNG أو JPEG حتى 10 ميجابايت. استخدم PNG بخلفية شفافة للوجو."
            types={IMAGE_TYPES}
            busy={uploading}
            disabled={full}
            onFiles={(files) => {
              setRejected(null);
              if (files[0]) onUpload(files[0]);
            }}
            onRejected={setRejected}
          />
          <p className="text-body-sm text-on-surface-variant">استخدم صوراً تملك حق استخدامها. الصورة تُحفظ في ملفات منشأتك الخاصة.</p>
        </div>
      )}
      {tab === "shapes" && (
        <ul className="grid grid-cols-6 gap-2 lg:grid-cols-4">
          {Object.entries(SHAPE_NAMES).map(([code, name]) => (
            <li key={code}>
              <button
                type="button"
                disabled={full}
                aria-label={`إضافة ${name ?? ""}`}
                title={name}
                onClick={() => { onAdd(shapeLayer(code, code === "line" ? { w: 0.6, h: 0.3 } : {})); }}
                className="grid aspect-square w-full place-items-center rounded-control border border-outline-variant bg-surface-low text-on-surface hover:border-primary disabled:opacity-40"
              >
                <svg viewBox="0 0 100 100" aria-hidden="true" className="size-8">
                  <path d={SHAPES[code]} fill="currentColor" fillRule="evenodd" />
                </svg>
              </button>
            </li>
          ))}
        </ul>
      )}
      {tab === "size" && <SizePanel {...props} />}
    </section>
  );
}

function Templates({ doc, brand, onChange }: PanelProps & { brand: string }) {
  const [index, setIndex] = useState(0);
  const palette = PALETTES[index];
  if (!palette) return null;
  const pick = (template: Template) => { onChange(applyTemplate(doc, template, palette, brand)); };
  return (
    <div className="flex flex-col gap-4">
      <fieldset>
        <legend className="mb-2 text-label font-semibold">الألوان</legend>
        <div className="grid grid-cols-4 gap-2">
          {PALETTES.map((p, i) => (
            <button
              key={p.name}
              type="button"
              aria-label={p.name}
              title={p.name}
              aria-pressed={i === index}
              onClick={() => { setIndex(i); }}
              className={cx("flex h-9 overflow-hidden rounded-control border", i === index ? "border-primary outline-2 outline-offset-1 outline-primary" : "border-outline")}
            >
              {[p.base, p.ink, p.accent].map((c) => <span key={c} className="h-full flex-1" style={{ backgroundColor: c }} />)}
            </button>
          ))}
        </div>
      </fieldset>
      <ul className="grid grid-cols-3 gap-2 lg:grid-cols-2">
        {TEMPLATES.map((t) => (
          <li key={t.code}>
            <TemplateButton product={doc.product} material={doc.material} template={t} paletteIndex={index} brand={brand} onPick={() => { pick(t); }} />
          </li>
        ))}
      </ul>
      <p className="text-body-sm text-on-surface-variant">القالب يستبدل التصميم الحالي على كل الأوجه، ويمكنك التراجع عنه.</p>
    </div>
  );
}

const NO_IMAGES: Images = new Map();
function TemplateButton({ product, material, template, paletteIndex, brand, onPick }: { product: Doc["product"]; material: Doc["material"]; template: Template; paletteIndex: number; brand: string; onPick: () => void }) {
  const make = useCallback(() => {
    const palette = PALETTES[paletteIndex];
    const doc = { ...newDoc(product), material };
    return palette ? applyTemplate(doc, template, palette, brand) : doc;
  }, [product, material, template, paletteIndex, brand]);
  const [sample, setSample] = useState({ make, doc: make() });
  if (sample.make !== make) setSample({ make, doc: make() });
  return (
    <button type="button" onClick={onPick} className="flex w-full flex-col items-center gap-1 rounded-control border border-outline-variant bg-surface-low p-2 text-body-sm font-semibold hover:border-primary">
      <ModelPicture doc={sample.doc} images={NO_IMAGES} label="" className="h-20 w-full" />
      {template.name}
    </button>
  );
}

function Background({ doc, side, onChange }: PanelProps) {
  const art = artOf(doc, side);
  const pattern = art.pattern;
  return (
    <div className="flex flex-col gap-4">
      <ColorField
        label="لون الوجه"
        value={art.background ?? null}
        clear="لون الخامة"
        onChange={(background, key) => { onChange(withSide(doc, side, { background }), key); }}
      />
      <div className="flex flex-col gap-2">
        <span className="text-label font-semibold">النقشة</span>
        <Choices
          label="النقشة"
          value={pattern?.kind ?? "none"}
          options={[["none", "بدون"], ...Object.entries(PATTERNS).map(([k, v]): [string, string] => [k, v ?? ""])]}
          onChange={(kind) => {
            onChange(withSide(doc, side, {
              pattern: kind === "none" ? null : { color: pattern?.color ?? "#ffffff", scale: pattern?.scale ?? 0.12, kind },
            }));
          }}
        />
      </div>
      {pattern && (
        <>
          <ColorField
            label="لون النقشة"
            value={pattern.color}
            onChange={(color, key) => { if (color) onChange(withSide(doc, side, { pattern: { ...pattern, color } }), key); }}
          />
          <Slider
            label="حجم النقشة" min={3} max={50} unit="%" value={pattern.scale * 100}
            onChange={(v, key) => { onChange(withSide(doc, side, { pattern: { ...pattern, scale: v / 100 } }), key); }}
          />
        </>
      )}
      {sidesOf(doc).length > 1 && (
        <Button
          variant="secondary"
          onClick={() => {
            onChange({ ...doc, sides: Object.fromEntries(sidesOf(doc).map((s) => [s, { ...artOf(doc, s), background: art.background ?? null, pattern: art.pattern ?? null }])) });
          }}
        >
          نفس الخلفية لكل الأوجه
        </Button>
      )}
    </div>
  );
}

function SizePanel({ doc, onChange }: PanelProps) {
  const info = PRODUCTS[doc.product];
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <span className="text-label font-semibold">الخامة</span>
        <Choices
          label="الخامة"
          value={doc.material}
          options={Object.entries(MATERIALS).map(([k, m]): [Doc["material"], string] => [k as Doc["material"], m.name])}
          onChange={(material) => { onChange({ ...doc, material }); }}
        />
      </div>
      {info.fields.map(([key, label]) => (
        // A key per value: undo and templates refill the field.
        <SizeField key={`${key}-${String(doc.size[key])}`} label={`${label} (مم)`} value={doc.size[key]} onSet={(mm) => { onChange({ ...doc, size: { ...doc.size, [key]: mm } }); }} />
      ))}
      <p className="text-body-sm text-on-surface-variant">المقاس من الخارج بالمليمتر، من 10 إلى 2000. الرسم يتغير مع المقاس.</p>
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

/** The chosen element's own controls. */
export function LayerPanel({ doc, side, layer, onChange, onRemove, onDuplicate }: PanelProps & { layer: Layer; onRemove: () => void; onDuplicate: () => void }) {
  const set = (change: Parameters<typeof withLayer>[3], key?: string) => {
    onChange(withLayer(doc, side, layer.id, change), key && `${key}-${layer.id}`);
  };
  const { w, h } = sideSize(doc, side);
  const unit = Math.min(w, h);
  return (
    <section aria-label="العنصر المختار" className="flex flex-col gap-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="min-w-0 truncate text-label font-bold">{describeLayer(layer)}</h2>
        <span className="flex">
          <IconButton label="نسخة من العنصر" onClick={onDuplicate}><CopyIcon size={18} /></IconButton>
          <IconButton label="حذف العنصر" onClick={onRemove}><TrashIcon size={18} /></IconButton>
        </span>
      </div>
      {layer.type === "text" && (
        <>
          <TextAreaField label="الكلام" rows={2} maxLength={300} value={layer.text} onChange={(e) => { set({ text: e.target.value }, "text"); }} />
          <SelectField label="الخط" value={layer.font} onChange={(e) => { set({ font: e.target.value }); }}>
            {Object.entries(FONTS).map(([code, f]) => <option key={code} value={code}>{f?.name}</option>)}
          </SelectField>
          <div className="flex gap-1.5">
            <button
              type="button"
              aria-pressed={layer.bold}
              disabled={!FONTS[layer.font]?.bold}
              onClick={() => { set({ bold: !layer.bold }); }}
              className={cx("h-9 rounded-control border px-3 text-body-sm font-bold disabled:opacity-40", layer.bold ? "border-primary bg-primary text-on-primary" : "border-outline-variant text-on-surface-variant")}
            >
              عريض
            </button>
            <div className="flex-1">
              <Choices label="المحاذاة" value={layer.align} options={[["start", "بداية"], ["center", "وسط"], ["end", "نهاية"]]} onChange={(align) => { set({ align }); }} />
            </div>
          </div>
          <Slider label="حجم الخط" min={2} max={80} unit="%" value={layer.size * 100} onChange={(v, key) => { set({ size: v / 100 }, key); }} />
          <Slider label="المسافة بين الحروف الإنجليزية" min={0} max={60} unit="%" value={layer.spacing * 100} onChange={(v, key) => { set({ spacing: v / 100 }, key); }} />
        </>
      )}
      {layer.type !== "image" && (
        <ColorField label="اللون" value={layer.color} onChange={(color, key) => { if (color) set({ color }, key); }} />
      )}
      {layer.type === "image" && (
        <Slider
          label="الحجم" min={5} max={300} unit="%" value={Math.max(layer.w, layer.h) * 100}
          onChange={(v, key) => { set(scaled(layer, v / 100 / Math.max(layer.w, layer.h)), key); }}
        />
      )}
      {layer.type === "shape" && (
        <>
          <Slider label="العرض" min={1} max={300} unit="%" value={layer.w * 100} onChange={(v, key) => { set({ w: v / 100 }, key); }} />
          <Slider label="الارتفاع" min={1} max={300} unit="%" value={layer.h * 100} onChange={(v, key) => { set({ h: v / 100 }, key); }} />
        </>
      )}
      <Slider label="الدوران" min={-180} max={180} unit="°" value={layer.rotation} onChange={(rotation, key) => { set({ rotation }, key); }} />
      <Slider label="الوضوح" min={5} max={100} unit="%" value={layer.opacity * 100} onChange={(v, key) => { set({ opacity: v / 100 }, key); }} />
      <div className="grid grid-cols-2 gap-2">
        <Button variant="secondary" onClick={() => { set({ x: 0.5 }); }}>توسيط أفقي</Button>
        <Button variant="secondary" onClick={() => { set({ y: 0.5 }); }}>توسيط رأسي</Button>
      </div>
      {layer.type !== "text" && (
        <p className="text-body-sm text-on-surface-variant">
          المقاس على العبوة: <bdi dir="ltr">{Math.round(layer.w * unit)} × {Math.round(layer.h * unit)}</bdi> مم
        </p>
      )}
    </section>
  );
}

export function LayerList({ doc, side, selected, onSelect, onChange }: PanelProps & { selected: string | null; onSelect: (id: string) => void }) {
  const layers = [...artOf(doc, side).layers].reverse();
  return (
    <section aria-label="العناصر" className="flex flex-col gap-2">
      <h2 className="text-label font-bold">العناصر</h2>
      {layers.length === 0 ? (
        <p className="text-body-sm text-on-surface-variant">أضف نصاً أو لوجو أو شكلاً، وسيظهر هنا.</p>
      ) : (
        <ul className="flex max-h-60 flex-col gap-1 overflow-y-auto">
          {layers.map((layer, i) => (
            <li key={layer.id} className={cx("flex items-center rounded-control", layer.id === selected && "bg-primary-container text-on-primary-container")}>
              <button type="button" aria-pressed={layer.id === selected} onClick={() => { onSelect(layer.id); }} className="min-w-0 flex-1 truncate px-2.5 py-2 text-start text-body-sm font-semibold">
                {describeLayer(layer)}
              </button>
              <IconButton label={`لأعلى: ${describeLayer(layer)}`} disabled={i === 0} onClick={() => { onChange(moveLayer(doc, side, layer.id, 1)); }}><UpIcon size={16} /></IconButton>
              <IconButton label={`لأسفل: ${describeLayer(layer)}`} disabled={i === layers.length - 1} onClick={() => { onChange(moveLayer(doc, side, layer.id, -1)); }}><ChevronDownIcon size={16} /></IconButton>
            </li>
          ))}
        </ul>
      )}
      {sidesOf(doc).length > 1 && layers.length > 0 && (
        <Button variant="secondary" onClick={() => { onChange(copyToAll(doc, side)); }}>
          <CopyIcon size={18} />
          انسخ هذا الوجه لكل الأوجه
        </Button>
      )}
    </section>
  );
}

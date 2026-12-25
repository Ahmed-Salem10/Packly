import type { ReactNode } from "react";
import { SelectField, TextAreaField } from "../../components/forms";
import { CopyIcon, TrashIcon } from "../../components/icons";
import { Button } from "../../components/ui";
import type { Join } from "../../features/designs/booleans";
import { join, joinable } from "../../features/designs/booleans";
import { layerBox } from "../../features/designs/draw";
import { FONTS } from "../../features/designs/fonts";
import type { Align, Order } from "../../features/designs/layers";
import { align, distribute, flip, group, pasted, reorder, scaled, ungroup } from "../../features/designs/layers";
import type { Finish, Layer, LayerChange } from "../../features/designs/model";
import { FINISHES, MAX_LAYERS, describeLayer } from "../../features/designs/model";
import { Choices, ColorField, GradientField, IconButton, NumberField, Section, Slider, StrokeField, Toggle } from "./controls";
import {
  AlignBottomIcon, AlignCenterIcon, AlignLeftIcon, AlignMiddleIcon, AlignRightIcon, AlignTopIcon, BackwardIcon, FlipXIcon, FlipYIcon, FrontIcon, GroupIcon,
  LockIcon, SpreadXIcon, SpreadYIcon, UngroupIcon, UnlockIcon,
} from "./icons";
import type { Studio } from "./studio";

const ALIGN: [Align, string, typeof FrontIcon][] = [
  ["left", "محاذاة لليسار", AlignLeftIcon], ["center", "توسيط أفقي", AlignCenterIcon], ["right", "محاذاة لليمين", AlignRightIcon],
  ["top", "محاذاة لأعلى", AlignTopIcon], ["middle", "توسيط رأسي", AlignMiddleIcon], ["bottom", "محاذاة لأسفل", AlignBottomIcon],
];
const JOINS: [Join, string][] = [["unite", "دمج"], ["subtract", "طرح"], ["intersect", "تقاطع"], ["exclude", "استبعاد"]];

/** Everything about the chosen element or elements. */
export function Properties({ s }: { s: Studio }) {
  const { chosen, layers, ids, sheet } = s;
  const one = chosen.length === 1 ? chosen[0] : undefined;
  const locked = chosen.some((l) => l.locked);
  const grouped = chosen.some((l) => l.group);
  const all = (change: LayerChange, key?: string) => { s.setLayers(layers.map((l) => (ids.has(l.id) ? ({ ...l, ...change } as Layer) : l)), key); };
  if (chosen.length === 0) return null;
  return (
    <section aria-label="العنصر المختار" className="flex flex-col gap-4">
      <div className="flex items-center gap-1">
        <h2 className="min-w-0 flex-1 truncate text-label font-bold">{one ? describeLayer(one) : `${String(chosen.length)} عناصر مختارة`}</h2>
        <IconButton label={locked ? "فك القفل" : "قفل في مكانه"} onClick={() => { all({ locked: locked ? null : true }); }}>{locked ? <LockIcon size={18} /> : <UnlockIcon size={18} />}</IconButton>
        <IconButton label="نسخة من العنصر" disabled={layers.length + chosen.length > MAX_LAYERS} onClick={() => { s.add(pasted(chosen)); }}><CopyIcon size={18} /></IconButton>
        <IconButton label="حذف العنصر" disabled={locked} onClick={s.remove}><TrashIcon size={18} /></IconButton>
      </div>
      <div role="group" aria-label="المحاذاة والترتيب" className="grid grid-cols-6 justify-items-center rounded-control bg-surface-low p-1">
        {ALIGN.map(([how, label, Icon]) => (
          <IconButton key={how} label={label} disabled={locked} onClick={() => { s.setLayers(align(sheet, layers, ids, how)); }}><Icon size={18} /></IconButton>
        ))}
        <IconButton label="توزيع أفقي متساوٍ" disabled={chosen.length < 3} onClick={() => { s.setLayers(distribute(sheet, layers, ids, "x")); }}><SpreadXIcon size={18} /></IconButton>
        <IconButton label="توزيع رأسي متساوٍ" disabled={chosen.length < 3} onClick={() => { s.setLayers(distribute(sheet, layers, ids, "y")); }}><SpreadYIcon size={18} /></IconButton>
        <IconButton label="قلب أفقي" disabled={locked} onClick={() => { s.setLayers(flip(sheet, layers, ids, "x")); }}><FlipXIcon size={18} /></IconButton>
        <IconButton label="قلب رأسي" disabled={locked} onClick={() => { s.setLayers(flip(sheet, layers, ids, "y")); }}><FlipYIcon size={18} /></IconButton>
        {([["front", "للأمام", FrontIcon], ["back", "للخلف", BackwardIcon]] as [Order, string, typeof FrontIcon][]).map(([to, label, Icon]) => (
          <IconButton key={to} label={`إحضار ${label} تماماً`} onClick={() => { s.setLayers(reorder(layers, ids, to)); }}><Icon size={18} /></IconButton>
        ))}
      </div>
      {(chosen.length > 1 || grouped) && (
        <div className="flex gap-2">
          <Button variant="secondary" className="h-9 flex-1 whitespace-nowrap px-2" disabled={chosen.length < 2 || (grouped && chosen.every((l) => l.group === chosen[0]?.group))} onClick={() => { s.setLayers(group(layers, ids)); }}><GroupIcon size={18} />تجميع</Button>
          <Button variant="secondary" className="h-9 flex-1 whitespace-nowrap px-2" disabled={!grouped} onClick={() => { s.setLayers(ungroup(layers, ids)); }}><UngroupIcon size={18} />فك التجميع</Button>
        </div>
      )}
      {chosen.length > 1 && chosen.every(joinable) && (
        <Section title="دمج الأشكال">
          <div className="grid grid-cols-2 gap-2">
            {JOINS.map(([how, label]) => (
              <Button
                key={how}
                variant="secondary"
                className="h-9"
                disabled={locked}
                onClick={() => void join(chosen, how, sheet).then((made) => {
                  if (!made) s.fail("لا توجد نتيجة لهذا الدمج. جرّب أشكالاً متداخلة.");
                  else {
                    const top = layers.findLastIndex((l) => ids.has(l.id));
                    s.setLayers([...layers.slice(0, top + 1).filter((l) => !ids.has(l.id)), made, ...layers.slice(top + 1)]);
                    s.select([made.id]);
                  }
                }, () => { s.fail("تعذر دمج هذه الأشكال."); })}
              >
                {label}
              </Button>
            ))}
          </div>
          <p className="text-body-sm text-on-surface-variant">الشكل الأسفل هو الأساس، ويأخذ الناتج لونه.</p>
        </Section>
      )}
      {one && !locked && <One s={s} layer={one} set={(change, key) => { all(change, key && `${key}-${one.id}`); }} />}
      {!one && !locked && chosen.every((l) => l.type !== "image") && (
        <Section title="اللون">
          <ColorField label="لون كل العناصر المختارة" value={null} onChange={(color, key) => { if (color) all({ color, gradient: null }, key); }} />
        </Section>
      )}
      <Section title="التشطيب والشفافية" open={chosen.some((l) => l.finish)}>
        <SelectField label="تشطيب خاص" value={one?.finish ?? ""} onChange={(e) => { all({ finish: (e.target.value || null) as Finish | null }); }}>
          <option value="">بدون</option>
          {Object.entries(FINISHES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </SelectField>
        <Slider label="الوضوح" min={5} max={100} unit="%" value={(one ?? chosen[0])?.opacity === undefined ? 100 : ((one ?? chosen[0])?.opacity ?? 1) * 100} onChange={(v, key) => { all({ opacity: v / 100 }, key); }} />
      </Section>
    </section>
  );
}

function One({ s, layer, set }: { s: Studio; layer: Layer; set: (change: LayerChange, key?: string) => void }) {
  const { sheet } = s;
  const unit = Math.min(sheet.w, sheet.h);
  const box = layerBox(sheet.ctx, layer, unit);
  const resize = (axis: "w" | "h", mm: number) => {
    if (layer.type === "text") set(axis === "w" ? { width: mm / unit } : scaled(layer, mm / box.h));
    // Pictures keep their proportions; shapes may be stretched.
    else if (layer.type === "image") set(scaled(layer, mm / (axis === "w" ? box.w : box.h)));
    else set({ [axis]: mm / unit });
  };
  const size: ReactNode = (
    <Section title="المكان والمقاس (مم)">
      <div className="grid grid-cols-3 gap-2">
        <NumberField label="من اليسار" min={-2000} max={4000} step={0.5} value={layer.x * sheet.w} onSet={(v) => { set({ x: Math.min(1.5, Math.max(-0.5, v / sheet.w)) }); }} />
        <NumberField label="من أعلى" min={-2000} max={4000} step={0.5} value={layer.y * sheet.h} onSet={(v) => { set({ y: Math.min(1.5, Math.max(-0.5, v / sheet.h)) }); }} />
        <NumberField label="الدوران°" min={-180} max={180} value={layer.rotation} onSet={(rotation) => { set({ rotation }); }} />
        <NumberField label="العرض" min={0.5} max={unit * 6} step={0.5} value={box.w} onSet={(v) => { resize("w", v); }} />
        <NumberField label="الارتفاع" min={0.5} max={unit * 6} step={0.5} value={box.h} onSet={(v) => { resize("h", v); }} />
      </div>
    </Section>
  );
  if (layer.type === "text")
    return (
      <>
        <Section title="النص">
          <TextAreaField label="الكلام" rows={2} maxLength={300} dir="auto" value={layer.text} onChange={(e) => { set({ text: e.target.value }, "text"); }} />
          <SelectField label="الخط" value={layer.font} onChange={(e) => { set({ font: e.target.value }); }}>
            {([["عربي وإنجليزي", false], ["إنجليزي فقط", true]] as const).map(([title, latin]) => (
              <optgroup key={title} label={title}>
                {Object.entries(FONTS).map(([code, f]) => f && Boolean(f.latin) === latin && <option key={code} value={code}>{f.name}</option>)}
              </optgroup>
            ))}
          </SelectField>
          {FONTS[layer.font]?.latin && /[\u0600-\u06ff]/.test(layer.text) && <p className="text-body-sm text-on-surface-variant">هذا الخط إنجليزي، والحروف العربية تظهر بخط Cairo.</p>}
          <div className="flex gap-1.5">
            <Toggle label="عريض" on={layer.bold} disabled={!FONTS[layer.font]?.bold} onChange={(bold) => { set({ bold }); }} />
            <div className="flex-1"><Choices label="المحاذاة" value={layer.align} options={[["start", "بداية"], ["center", "وسط"], ["end", "نهاية"]]} onChange={(a) => { set({ align: a }); }} /></div>
          </div>
          <Slider label="حجم الخط" min={2} max={150} unit="%" value={layer.size * 100} onChange={(v, key) => { set({ size: v / 100 }, key); }} />
          <p className="text-body-sm text-on-surface-variant">على العبوة: <bdi dir="ltr">{(((layer.size * unit) / 25.4) * 72).toFixed(1)} pt</bdi></p>
          <Slider label="المسافة بين السطور" min={80} max={250} unit="%" value={(layer.line_height ?? 1.35) * 100} onChange={(v, key) => { set({ line_height: v / 100 }, key); }} />
          <Slider label="المسافة بين الحروف الإنجليزية" min={0} max={60} unit="%" value={layer.spacing * 100} onChange={(v, key) => { set({ spacing: v / 100 }, key); }} />
          <Choices label="اتجاه النص" value={layer.direction ?? "auto"} options={[["auto", "تلقائي"], ["rtl", "من اليمين"], ["ltr", "من اليسار"]]} onChange={(d) => { set({ direction: d === "auto" ? null : (d) }); }} />
          <Toggle label={layer.width ? "النص يلتف داخل عرض ثابت" : "تثبيت العرض ليلتف النص"} on={Boolean(layer.width)} onChange={(on) => { set({ width: on ? Math.min(6, Math.max(0.05, Math.min(box.w, sheet.w * 0.9) / unit)) : null }); }} />
        </Section>
        <Paint layer={layer} set={set} />
        {size}
      </>
    );
  if (layer.type === "image")
    return (
      <>
        {size}
        <Crop layer={layer} set={set} />
        {layer.source_file_id && <p className="text-body-sm text-on-surface-variant">هذه صورة من ملف PDF. الملف الأصلي يصل للمصنع مع الطلب.</p>}
      </>
    );
  return (
    <>
      <Paint layer={layer} set={set} />
      {size}
    </>
  );
}

function Paint({ layer, set }: { layer: Exclude<Layer, { type: "image" }>; set: (change: LayerChange, key?: string) => void }) {
  return (
    <>
      <Section title="اللون">
        <GradientField value={layer.gradient ?? null} from={layer.color ?? "#1577e0"} onChange={(gradient, key) => { set({ gradient }, key); }} />
        {!layer.gradient && (
          <ColorField
            label="اللون"
            value={layer.color}
            {...(layer.type === "path" && layer.stroke ? { clear: "بدون تعبئة" } : {})}
            onChange={(color, key) => { if (color) set({ color }, key); else if (layer.type === "path") set({ color: null }, key); }}
          />
        )}
      </Section>
      <Section title="الحد الخارجي" open={Boolean(layer.stroke)}>
        <StrokeField value={layer.stroke ?? null} onChange={(stroke, key) => { if (stroke || layer.type !== "path" || layer.color || layer.gradient) set({ stroke }, key); }} />
      </Section>
    </>
  );
}

function Crop({ layer, set }: { layer: Extract<Layer, { type: "image" }>; set: (change: LayerChange, key?: string) => void }) {
  const crop = layer.crop ?? { x: 0, y: 0, w: 1, h: 1 };
  // Each edge cuts the picture and the layer together, so nothing stretches.
  const cut = (edge: "left" | "right" | "top" | "bottom", v: number, key: string) => {
    const [r, b] = [crop.x + crop.w, crop.y + crop.h];
    const x = edge === "left" ? Math.min(v, r - 0.05) : crop.x;
    const y = edge === "top" ? Math.min(v, b - 0.05) : crop.y;
    const w = (edge === "right" ? Math.max(1 - v, x + 0.05) : r) - x;
    const h = (edge === "bottom" ? Math.max(1 - v, y + 0.05) : b) - y;
    const whole = x < 0.001 && y < 0.001 && w > 0.999 && h > 0.999;
    set({ crop: whole ? null : { x, y, w: Math.min(w, 1 - x), h: Math.min(h, 1 - y) }, w: Math.min(6, (layer.w / crop.w) * w), h: Math.min(6, (layer.h / crop.h) * h) }, key);
  };
  return (
    <Section title="قص الصورة" open={Boolean(layer.crop)}>
      {([["left", "من اليسار", crop.x], ["right", "من اليمين", 1 - crop.x - crop.w], ["top", "من أعلى", crop.y], ["bottom", "من أسفل", 1 - crop.y - crop.h]] as const).map(([edge, label, value]) => (
        <Slider key={edge} label={label} min={0} max={95} unit="%" value={value * 100} onChange={(v, key) => { cut(edge, v / 100, key); }} />
      ))}
      <Slider label="حواف دائرية" min={0} max={50} unit="%" value={(layer.radius ?? 0) * 100} onChange={(v, key) => { set({ radius: v > 0 ? v / 100 : null }, key); }} />
    </Section>
  );
}

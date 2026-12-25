import type { ReactNode } from "react";
import { createContext, useContext, useId, useState } from "react";
import { cx } from "../../components/ui";
import { ChevronDownIcon } from "../../components/icons";
import type { Gradient, Stroke } from "../../features/designs/model";

const SWATCHES = [
  "#ffffff", "#f6ead7", "#ffc928", "#ff8a1f", "#ef4b3e", "#e5677f", "#c4692d", "#4a2c17",
  "#a9cf7b", "#1f8a5b", "#1f5a43", "#2fb4c8", "#1577e0", "#0b2545", "#5b3aa8", "#161616",
];
/** The brand's own colours, shown before the ready ones. */
export const BrandColors = createContext<string[]>([]);
const HEX = /^#[0-9a-f]{6}$/;

/** Ready colours, any colour from the picker, or a typed code. */
export function ColorField({ label, value, onChange, clear }: { label: string; value: string | null; onChange: (color: string | null, key: string) => void; clear?: string }) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const brand = useContext(BrandColors);
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="mb-2 text-label font-semibold">{label}</legend>
      <div className="grid grid-cols-8 gap-1.5">
        {[...brand.map((c) => [c, "لون علامتك"] as const), ...SWATCHES.map((c) => [c, "لون"] as const)].map(([color, kind]) => (
          <button
            key={kind + color}
            type="button"
            aria-label={`${kind} ${color}`}
            title={kind === "لون" ? undefined : kind}
            aria-pressed={value === color}
            onClick={() => { onChange(color, `${id}-${color}`); }}
            style={{ backgroundColor: color }}
            className={cx(
              "aspect-square rounded-sm border",
              value === color ? "border-primary outline-2 outline-offset-1 outline-primary" : "border-outline",
            )}
          />
        ))}
      </div>
      <div className="flex items-center gap-2">
        <input
          type="color"
          aria-label={`${label}: اختيار حر`}
          value={value ?? "#ffffff"}
          onChange={(e) => { onChange(e.target.value.toLowerCase(), id); }}
          className="h-10 w-12 shrink-0 cursor-pointer rounded-control border border-outline bg-surface-lowest p-1"
        />
        <input
          type="text"
          dir="ltr"
          aria-label={`${label}: كود اللون`}
          placeholder="#1577e0"
          maxLength={7}
          value={typed ?? value ?? ""}
          onChange={(e) => {
            const next = e.target.value.toLowerCase();
            setTyped(next);
            if (HEX.test(next)) onChange(next, id);
          }}
          onBlur={() => { setTyped(null); }}
          className="h-10 w-0 min-w-0 flex-1 rounded-control border border-outline bg-surface-lowest px-3 text-body"
        />
        {clear && value !== null && (
          <button type="button" onClick={() => { onChange(null, `${id}-clear`); }} className="h-10 shrink-0 rounded-control px-2 text-body-sm font-semibold text-primary hover:bg-surface-low">
            {clear}
          </button>
        )}
      </div>
    </fieldset>
  );
}

export function Slider({ label, value, min, max, step = 1, unit = "", onChange }: { label: string; value: number; min: number; max: number; step?: number; unit?: string; onChange: (value: number, key: string) => void }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-1">
      <div className="flex justify-between text-body-sm">
        <label htmlFor={id} className="font-semibold">{label}</label>
        <span className="text-on-surface-variant tabular-nums"><bdi dir="ltr">{Math.round(value)}{unit}</bdi></span>
      </div>
      <input
        id={id}
        type="range"
        dir="ltr"
        min={min}
        max={max}
        step={step}
        value={Math.min(max, Math.max(min, value))}
        onChange={(e) => { onChange(Number(e.target.value), id); }}
        className="h-6 w-full accent-primary"
      />
    </div>
  );
}

export function Choices<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: [T, ReactNode][]; onChange: (value: T) => void }) {
  return (
    <div role="group" aria-label={label} className="flex flex-wrap gap-1.5">
      {options.map(([option, text]) => (
        <button
          key={option}
          type="button"
          aria-pressed={value === option}
          onClick={() => { onChange(option); }}
          className={cx(
            "h-9 flex-1 whitespace-nowrap rounded-control border px-3 text-body-sm font-semibold transition-colors duration-[var(--duration-state)]",
            value === option
              ? "border-primary bg-primary text-on-primary"
              : "border-outline-variant bg-surface-lowest text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
          )}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

export function IconButton({ label, onClick, disabled = false, children }: { label: string; onClick: () => void; disabled?: boolean; children: ReactNode }) {
  return (
    <button
      type="button"
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className="grid size-9 shrink-0 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low hover:text-on-surface disabled:cursor-not-allowed disabled:opacity-40"
    >
      {children}
    </button>
  );
}

export function NumberField({ label, value, min, max, step = 1, onSet }: { label: string; value: number; min: number; max: number; step?: number; onSet: (value: number) => void }) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  const commit = () => {
    const v = Number(typed);
    if (typed !== null && typed.trim() !== "" && Number.isFinite(v)) {
      const next = Math.min(max, Math.max(min, v));
      if (next !== value) onSet(next);
    }
    setTyped(null);
  };
  return (
    <div className="flex min-w-0 flex-1 flex-col gap-1">
      <label htmlFor={id} className="text-label-sm font-semibold text-on-surface-variant">{label}</label>
      <input
        id={id}
        dir="ltr"
        inputMode="decimal"
        value={typed ?? String(Math.round(value / step) * step === value ? value : Number(value.toFixed(1)))}
        onChange={(e) => { setTyped(e.target.value); }}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") commit();
          const by = { ArrowUp: step, ArrowDown: -step }[e.key];
          if (by) {
            e.preventDefault();
            setTyped(null);
            onSet(Math.min(max, Math.max(min, Number((value + by).toFixed(2)))));
          }
        }}
        className="h-9 w-full min-w-0 rounded-control border border-outline bg-surface-lowest px-2 text-body tabular-nums"
      />
    </div>
  );
}

export function Toggle({ label, on, disabled = false, onChange }: { label: string; on: boolean; disabled?: boolean; onChange: (on: boolean) => void }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      disabled={disabled}
      onClick={() => { onChange(!on); }}
      className={cx("h-9 rounded-control border px-3 text-body-sm font-semibold disabled:opacity-40", on ? "border-primary bg-primary text-on-primary" : "border-outline-variant bg-surface-lowest text-on-surface-variant hover:bg-surface-low")}
    >
      {label}
    </button>
  );
}

const GRADIENTS: [string, string][] = [["#0b2545", "#1577e0"], ["#a8791f", "#f7e199"], ["#ef4b3e", "#ffc928"], ["#5b3aa8", "#e5677f"], ["#1f5a43", "#a9cf7b"], ["#ffffff", "#c9d6e6"]];

/** One colour, or a blend of two that runs at an angle. */
export function GradientField({ value, from, onChange }: { value: Gradient | null; from: string; onChange: (g: Gradient | null, key: string) => void }) {
  const id = useId();
  const set = (g: Gradient, key: string) => { onChange(g, `${id}-${key}`); };
  const ends = [value?.stops[0]?.color ?? from, value?.stops.at(-1)?.color ?? "#1577e0"] as const;
  return (
    <div className="flex flex-col gap-3">
      <Choices
        label="التدرّج"
        value={value?.kind ?? "none"}
        options={[["none", "لون واحد"], ["linear", "تدرّج خطي"], ["radial", "دائري"]]}
        onChange={(kind) => {
          if (kind === "none") onChange(null, `${id}-none`);
          else set({ kind: kind, angle: value?.angle ?? 45, stops: value?.stops ?? [{ at: 0, color: from }, { at: 1, color: "#1577e0" }] }, "kind");
        }}
      />
      {value && (
        <>
          <div className="grid grid-cols-6 gap-1.5">
            {GRADIENTS.map(([a, b]) => (
              <button
                key={a + b}
                type="button"
                aria-label={`تدرّج ${a} إلى ${b}`}
                onClick={() => { set({ ...value, stops: [{ at: 0, color: a }, { at: 1, color: b }] }, "ready"); }}
                style={{ backgroundImage: `linear-gradient(135deg, ${a}, ${b})` }}
                className="h-8 rounded-sm border border-outline"
              />
            ))}
          </div>
          <div className="flex items-center gap-3 text-body-sm font-semibold">
            {([["من", 0], ["إلى", 1]] as const).map(([name, i]) => (
              <label key={name} className="flex flex-1 items-center gap-2">
                {name}
                <input
                  type="color"
                  value={ends[i]}
                  onChange={(e) => {
                    const color = e.target.value.toLowerCase();
                    set({ ...value, stops: value.stops.map((s, n) => (n === (i === 0 ? 0 : value.stops.length - 1) ? { ...s, color } : s)) }, `end${String(i)}`);
                  }}
                  className="h-9 min-w-0 flex-1 cursor-pointer rounded-control border border-outline bg-surface-lowest p-1"
                />
              </label>
            ))}
          </div>
          {value.kind === "linear" && <Slider label="زاوية التدرّج" min={-180} max={180} unit="°" value={value.angle} onChange={(angle) => { set({ ...value, angle }, "angle"); }} />}
        </>
      )}
    </div>
  );
}

/** An outline around the shape or the letters. */
export function StrokeField({ value, onChange }: { value: Stroke | null; onChange: (s: Stroke | null, key: string) => void }) {
  const id = useId();
  return (
    <div className="flex flex-col gap-3">
      <Choices
        label="الحد الخارجي"
        value={!value ? "none" : value.dashed ? "dashed" : "solid"}
        options={[["none", "بدون حد"], ["solid", "متصل"], ["dashed", "متقطع"]]}
        onChange={(kind) => { onChange(kind === "none" ? null : { color: value?.color ?? "#ffffff", width: value?.width ?? 0.01, dashed: kind === "dashed" }, `${id}-kind`); }}
      />
      {value && (
        <>
          <ColorField label="لون الحد" value={value.color} onChange={(color, key) => { if (color) onChange({ ...value, color }, key); }} />
          <Slider label="سُمك الحد" min={1} max={100} value={value.width * 500} onChange={(v, key) => { onChange({ ...value, width: v / 500 }, key); }} />
        </>
      )}
    </div>
  );
}

export function Section({ title, children, open = true }: { title: string; children: ReactNode; open?: boolean }) {
  return (
    <details open={open} className="group border-t border-outline-variant pt-3 first:border-0 first:pt-0">
      <summary className="mb-3 flex cursor-pointer list-none items-center justify-between rounded-sm text-label font-bold [&::-webkit-details-marker]:hidden">
        {title}
        <ChevronDownIcon size={18} className="shrink-0 text-on-surface-variant transition-transform group-open:rotate-180 motion-reduce:transition-none" />
      </summary>
      <div className="flex flex-col gap-3 pb-1">{children}</div>
    </details>
  );
}

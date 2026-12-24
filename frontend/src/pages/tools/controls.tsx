import type { ReactNode } from "react";
import { useId, useState } from "react";
import { cx } from "../../components/ui";

const SWATCHES = [
  "#ffffff", "#f6ead7", "#ffc928", "#ff8a1f", "#ef4b3e", "#e5677f", "#c4692d", "#4a2c17",
  "#a9cf7b", "#1f8a5b", "#1f5a43", "#2fb4c8", "#1577e0", "#0b2545", "#5b3aa8", "#161616",
];
const HEX = /^#[0-9a-f]{6}$/;

/** Ready colours, any colour from the picker, or a typed code. */
export function ColorField({ label, value, onChange, clear }: { label: string; value: string | null; onChange: (color: string | null, key: string) => void; clear?: string }) {
  const id = useId();
  const [typed, setTyped] = useState<string | null>(null);
  return (
    <fieldset className="flex min-w-0 flex-col gap-2">
      <legend className="mb-2 text-label font-semibold">{label}</legend>
      <div className="grid grid-cols-8 gap-1.5">
        {SWATCHES.map((color) => (
          <button
            key={color}
            type="button"
            aria-label={`لون ${color}`}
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

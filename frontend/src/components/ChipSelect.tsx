import { useId } from "react";
import { CheckIcon } from "./icons";
import { cx } from "./ui";

export interface ChipOption {
  code: string;
  label: string;
  /** false: no longer offered. It can stay selected but cannot be newly chosen. */
  active: boolean;
}

/**
 * Multiple choice from a controlled list, as a group of checkboxes styled as
 * chips (requirements 7: a deactivated value stays on existing entries,
 * marked, and cannot be newly selected).
 */
export function ChipSelect({
  legend,
  options,
  value,
  onChange,
  max,
  hint,
  error,
  disabled = false,
}: {
  legend: string;
  options: ChipOption[];
  value: string[];
  onChange: (next: string[]) => void;
  max?: number;
  hint?: string;
  error?: string | undefined;
  disabled?: boolean;
}) {
  const id = useId();
  const selected = new Set(value);
  // Selected values the list no longer offers are still shown, so they can be removed.
  const shown = [
    ...options,
    ...value.filter((code) => !options.some((o) => o.code === code)).map((code) => ({ code, label: code, active: false })),
  ];
  const full = max !== undefined && value.length >= max;
  const toggle = (code: string, on: boolean) => {
    onChange(on ? [...value, code] : value.filter((c) => c !== code));
  };
  return (
    <fieldset
      className="flex flex-col gap-2"
      aria-describedby={[hint ? `${id}-hint` : null, error ? `${id}-error` : null].filter(Boolean).join(" ") || undefined}
    >
      <legend className="mb-1 text-label font-semibold text-on-surface">{legend}</legend>
      {hint && (
        <p id={`${id}-hint`} className="text-body-sm text-on-surface-variant">
          {hint}
        </p>
      )}
      <ul className="flex flex-wrap gap-2">
        {shown.map((o) => {
          const checked = selected.has(o.code);
          const blocked = disabled || (!checked && (!o.active || full));
          return (
            <li key={o.code}>
              <label
                className={cx(
                  "inline-flex min-h-9 cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-body-sm",
                  "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary",
                  checked
                    ? o.active
                      ? "border-primary bg-primary-container text-on-primary-container"
                      : "border-warning bg-warning-container text-on-warning-container"
                    : "border-outline bg-surface-lowest text-on-surface hover:border-outline-strong",
                  blocked && "cursor-not-allowed opacity-60",
                )}
              >
                <input
                  type="checkbox"
                  className="sr-only"
                  checked={checked}
                  disabled={blocked}
                  onChange={(e) => {
                    toggle(o.code, e.currentTarget.checked);
                  }}
                />
                {checked && <CheckIcon size={14} />}
                {o.label}
                {!o.active && <span className="text-label-sm">(لم تعد متاحة)</span>}
              </label>
            </li>
          );
        })}
      </ul>
      {error && (
        <p id={`${id}-error`} className="text-body-sm text-on-error-container">
          {error}
        </p>
      )}
    </fieldset>
  );
}

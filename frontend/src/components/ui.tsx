import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import { forwardRef, useId } from "react";
import { AlertIcon, CheckIcon } from "./icons";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-primary text-on-primary hover:bg-primary-hover disabled:bg-primary/50 shadow-[0_1px_2px_rgb(62_0_142/0.25)]",
  secondary:
    "bg-surface-lowest text-on-surface border border-outline hover:border-outline-strong hover:bg-surface-low disabled:text-on-surface-variant",
  ghost: "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
  danger: "bg-surface-lowest text-error border border-error/40 hover:bg-error-container",
};

export const Button = forwardRef<
  HTMLButtonElement,
  ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: Variant;
    loading?: boolean;
    block?: boolean;
  }
>(function Button(
  { variant = "primary", loading = false, block = false, className, children, disabled, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type="button"
      {...rest}
      disabled={disabled === true || loading}
      aria-busy={loading || undefined}
      className={cx(
        "inline-flex h-11 items-center justify-center gap-2 rounded-control px-4 text-label font-semibold",
        "transition-colors duration-[var(--duration-state)] ease-out disabled:cursor-not-allowed",
        VARIANTS[variant],
        block && "w-full",
        className,
      )}
    >
      {loading && <Spinner />}
      {children}
    </button>
  );
});

export function Spinner({ label }: { label?: string }) {
  return (
    <span
      role={label ? "status" : undefined}
      aria-label={label}
      className="inline-block size-4 animate-spin rounded-full border-2 border-current border-e-transparent"
    />
  );
}

export const TextField = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & {
    label: string;
    hint?: ReactNode;
    error?: string | undefined;
    endAdornment?: ReactNode;
  }
>(function TextField({ label, hint, error, className, id, endAdornment, ...rest }, ref) {
  const autoId = useId();
  const inputId = id ?? autoId;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ");
  return (
    <div className={cx("flex flex-col gap-1.5", className)}>
      <label htmlFor={inputId} className="text-label font-semibold text-on-surface">
        {label}
      </label>
      <div className="relative">
        <input
          ref={ref}
          id={inputId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          {...rest}
          className={cx(
            "h-11 w-full rounded-control border bg-surface-lowest px-3 text-body text-on-surface",
            "placeholder:text-on-surface-variant/80 transition-colors duration-[var(--duration-state)]",
            "focus:border-primary focus:outline-2 focus:outline-offset-0 focus:outline-primary/25",
            error ? "border-error" : "border-outline hover:border-outline-strong",
            endAdornment ? "pe-11" : undefined,
          )}
        />
        {endAdornment && (
          <span className="absolute inset-y-0 end-0 flex items-center pe-3 text-on-surface-variant">
            {endAdornment}
          </span>
        )}
      </div>
      {hint && !error && (
        <p id={hintId} className="text-body-sm text-on-surface-variant">
          {hint}
        </p>
      )}
      {error && (
        <p id={errorId} className="flex items-center gap-1.5 text-body-sm text-on-error-container">
          <AlertIcon size={16} className="shrink-0" />
          {error}
        </p>
      )}
    </div>
  );
});

export function Notice({
  tone,
  children,
  action,
}: {
  tone: "error" | "info" | "success" | "warning";
  children: ReactNode;
  action?: ReactNode;
}) {
  const styles = {
    error: "bg-error-container text-on-error-container border-error/25",
    warning: "bg-warning-container text-on-warning-container border-warning/25",
    success: "bg-success-container text-on-success-container border-success/25",
    info: "bg-primary-container text-on-primary-container border-primary/20",
  }[tone];
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={cx("flex items-start gap-2.5 rounded-control border px-3.5 py-3 text-body", styles)}
    >
      {tone === "success" ? (
        <CheckIcon size={18} className="mt-0.5 shrink-0" />
      ) : (
        <AlertIcon size={18} className="mt-0.5 shrink-0" />
      )}
      <div className="flex-1">{children}</div>
      {action}
    </div>
  );
}

export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <section
      className={cx(
        "rounded-card border border-outline-variant bg-surface-lowest shadow-[var(--shadow-card)]",
        className,
      )}
    >
      {children}
    </section>
  );
}

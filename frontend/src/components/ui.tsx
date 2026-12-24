import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode } from "react";
import { forwardRef, useId } from "react";
import { AlertIcon, CheckIcon } from "./icons";

export function cx(...parts: (string | false | null | undefined)[]): string {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

const VARIANTS: Record<Variant, string> = {
  primary:
    "bg-primary text-on-primary hover:bg-primary-hover disabled:bg-primary/50 shadow-[0_1px_2px_rgb(16_37_68/0.2)]",
  secondary:
    "bg-surface-lowest text-on-surface border border-outline hover:border-outline-strong hover:bg-surface-low disabled:text-on-surface-variant",
  ghost: "text-on-surface-variant hover:bg-surface-low hover:text-on-surface",
  danger:
    "bg-surface-lowest text-error border border-error/40 hover:bg-error-container hover:text-on-error-container",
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
            "h-11 w-full rounded-control border bg-surface-lowest px-3 text-field text-on-surface",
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

/** Button look for links (navigation must stay a real link). */
export function buttonClass(variant: Variant = "primary", block = false): string {
  return cx(
    "inline-flex h-11 items-center justify-center gap-2 rounded-control px-4 text-label font-semibold",
    "transition-colors duration-[var(--duration-state)] ease-out",
    VARIANTS[variant],
    block && "w-full",
  );
}

export type BadgeTone = "neutral" | "primary" | "success" | "warning" | "error";

export function Badge({ tone = "neutral", children }: { tone?: BadgeTone; children: ReactNode }) {
  const styles = {
    neutral: "bg-surface-low text-on-surface-variant",
    primary: "bg-primary-container text-on-primary-container",
    success: "bg-success-container text-on-success-container",
    warning: "bg-warning-container text-on-warning-container",
    error: "bg-error-container text-on-error-container",
  }[tone];
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-label-sm font-semibold", styles)}>
      {children}
    </span>
  );
}

/** Nothing here yet: what will appear, and the next step if there is one. */
export function EmptyState({
  icon,
  title,
  text,
  action,
}: {
  icon: ReactNode;
  title: string;
  text?: string | undefined;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 px-6 py-10 text-center">
      <span className="grid size-12 place-items-center rounded-full bg-surface-low text-on-surface-variant">{icon}</span>
      <div className="flex max-w-md flex-col gap-1">
        <p className="text-title font-semibold">{title}</p>
        {text && <p className="text-body text-on-surface-variant">{text}</p>}
      </div>
      {action}
    </div>
  );
}

/** Placeholder block while data loads; the container sets aria-busy. */
export function Skeleton({ className }: { className?: string }) {
  return <span aria-hidden="true" className={cx("block animate-pulse rounded-control bg-surface-low", className)} />;
}

/** A radio input rendered as a selectable card (keyboard: arrow keys, Space). */
export const RadioCard = forwardRef<
  HTMLInputElement,
  InputHTMLAttributes<HTMLInputElement> & { title: string; description: string; icon?: ReactNode }
>(function RadioCard({ title, description, icon, className, ...rest }, ref) {
  return (
    <label
      className={cx(
        "relative flex cursor-pointer items-start gap-3 rounded-card border border-outline bg-surface-lowest p-4",
        "transition-colors duration-[var(--duration-state)] hover:border-outline-strong",
        "has-[:checked]:border-primary has-[:checked]:bg-primary-container/40",
        "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary",
        className,
      )}
    >
      {/* Transparent, covering the card: the pointer and the keyboard reach the real input. */}
      <input ref={ref} type="radio" {...rest} className="peer absolute inset-0 size-full cursor-pointer appearance-none rounded-card opacity-0" />
      {icon && (
        <span className="grid size-10 shrink-0 place-items-center rounded-control bg-surface-low text-on-surface-variant peer-checked:bg-primary peer-checked:text-on-primary">
          {icon}
        </span>
      )}
      <span className="flex flex-col gap-0.5">
        <span className="text-label font-semibold text-on-surface">{title}</span>
        <span className="text-body-sm text-on-surface-variant">{description}</span>
      </span>
    </label>
  );
});

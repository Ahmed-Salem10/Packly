import type { ReactNode } from "react";
import { useId } from "react";
import { IMAGE_TYPES, acceptFor, precheck } from "../features/files/upload";
import { shrinkLogo } from "../features/organizations/logo";
import { PlusIcon } from "./icons";
import { Spinner, cx } from "./ui";

/** A round picture with an upload badge; the native file input stays in the tab order. */
export function LogoPicker({
  label,
  hint,
  error,
  busy = false,
  onPick,
  onRejected,
  action,
  children,
}: {
  label: string;
  hint: string;
  error?: string | undefined;
  busy?: boolean;
  onPick: (file: File) => void;
  onRejected: (message: string) => void;
  /** Beside the hint, for example a button that removes the logo. */
  action?: ReactNode;
  /** The picture itself, filling the circle. */
  children: ReactNode;
}) {
  const id = useId();
  return (
    <div className="flex items-center gap-4">
      <label
        className={cx(
          "relative size-20 shrink-0 rounded-full",
          "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary",
          busy ? "cursor-progress" : "cursor-pointer",
        )}
      >
        <span className="sr-only">{label}</span>
        <input
          type="file"
          className="sr-only"
          accept={acceptFor(IMAGE_TYPES)}
          disabled={busy}
          aria-describedby={`${id}-hint`}
          onChange={(e) => {
            const file = e.currentTarget.files?.[0];
            e.currentTarget.value = ""; // the same file can be picked again
            if (!file) return;
            const problem = precheck(file, IMAGE_TYPES);
            if (problem) onRejected(problem);
            else void shrinkLogo(file).then(onPick);
          }}
        />
        {children}
        <span
          aria-hidden="true"
          className="absolute -bottom-0.5 -end-0.5 grid size-7 place-items-center rounded-full border-2 border-surface-lowest bg-primary text-on-primary"
        >
          {busy ? <Spinner label="" /> : <PlusIcon size={14} />}
        </span>
      </label>
      <div className="flex min-w-0 flex-col items-start gap-1">
        <span aria-hidden="true" className="text-label font-semibold">{label}</span>
        <p
          id={`${id}-hint`}
          role={error ? "alert" : undefined}
          className={cx("text-body-sm", error ? "text-on-error-container" : "text-on-surface-variant")}
        >
          {error ?? hint}
        </p>
        {action}
      </div>
    </div>
  );
}

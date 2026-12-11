import { useEffect, useId, useRef, useState } from "react";
import { acceptFor, precheck } from "../features/files/upload";
import { PlusIcon } from "./icons";
import { cx, Spinner } from "./ui";

/**
 * A file picker that also accepts drag and drop. The real `<input type=file>`
 * stays in the tab order (visually hidden), so the keyboard and screen
 * readers use the native control; the drop area is only a convenience.
 * Files that fail the client checks are reported and never sent.
 */
export function FileDropzone({
  label,
  hint,
  types,
  multiple = false,
  busy = false,
  disabled = false,
  onFiles,
  onRejected,
}: {
  label: string;
  hint: string;
  types: readonly string[];
  multiple?: boolean;
  busy?: boolean;
  disabled?: boolean;
  onFiles: (files: File[]) => void;
  onRejected: (message: string) => void;
}) {
  const id = useId();
  const [over, setOver] = useState(false);
  const take = (list: FileList | null) => {
    const files = Array.from(list ?? []).slice(0, multiple ? undefined : 1);
    const accepted: File[] = [];
    for (const file of files) {
      const problem = precheck(file, types);
      if (problem) onRejected(`${file.name}: ${problem}`);
      else accepted.push(file);
    }
    if (accepted.length > 0) onFiles(accepted);
  };
  // Drag and drop is a pointer convenience only; the keyboard and screen
  // readers use the native input. Listeners are attached here, not as JSX
  // props, because the label is not itself an interactive control.
  const zone = useRef<HTMLLabelElement>(null);
  const takeRef = useRef(take);
  useEffect(() => {
    takeRef.current = take;
  });
  const blocked = disabled || busy;
  useEffect(() => {
    const el = zone.current;
    if (!el) return;
    const over = (e: DragEvent) => {
      e.preventDefault();
      setOver(true);
    };
    const leave = () => {
      setOver(false);
    };
    const drop = (e: DragEvent) => {
      e.preventDefault();
      setOver(false);
      if (!blocked) takeRef.current(e.dataTransfer?.files ?? null);
    };
    el.addEventListener("dragover", over);
    el.addEventListener("dragleave", leave);
    el.addEventListener("drop", drop);
    return () => {
      el.removeEventListener("dragover", over);
      el.removeEventListener("dragleave", leave);
      el.removeEventListener("drop", drop);
    };
  }, [blocked]);
  return (
    <label
      ref={zone}
      htmlFor={id}
      className={cx(
        "flex cursor-pointer flex-col items-center gap-2 rounded-card border-2 border-dashed px-4 py-6 text-center",
        "has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-primary",
        over ? "border-primary bg-primary-container/40" : "border-outline bg-surface-lowest hover:border-outline-strong",
        (disabled || busy) && "cursor-not-allowed opacity-70",
      )}
    >
      <input
        id={id}
        type="file"
        className="sr-only"
        accept={acceptFor(types)}
        multiple={multiple}
        disabled={disabled || busy}
        aria-describedby={`${id}-hint`}
        onChange={(e) => {
          take(e.currentTarget.files);
          e.currentTarget.value = ""; // the same file can be chosen again
        }}
      />
      <span className="grid size-10 place-items-center rounded-full bg-surface-low text-on-surface-variant" aria-hidden="true">
        {busy ? <Spinner /> : <PlusIcon size={20} />}
      </span>
      <span className="text-label font-semibold text-on-surface">{busy ? "جارٍ الرفع والفحص…" : label}</span>
      <span id={`${id}-hint`} className="text-body-sm text-on-surface-variant">
        {hint}
      </span>
    </label>
  );
}

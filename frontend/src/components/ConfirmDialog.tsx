import * as Dialog from "@radix-ui/react-dialog";
import type { ReactNode, RefObject } from "react";
import { useRef } from "react";
import { Button, Notice } from "./ui";

/**
 * A modal confirmation (Step 2.5 design 12.2). While `pending`, it cannot be
 * dismissed (Escape, outside click and both buttons are disabled) and the
 * confirm button shows a spinner. Destructive dialogs start focus on cancel;
 * Radix traps focus; on close, focus returns to `returnFocusRef` (for dialogs
 * opened from a menu item that no longer exists) or else to the element that
 * had focus when the dialog opened. Errors are shown inside the dialog as an alert.
 */
export function ConfirmDialog({
  open,
  onOpenChange,
  title,
  description,
  confirmLabel,
  cancelLabel = "إلغاء",
  tone = "danger",
  pending = false,
  error = null,
  confirmDisabled = false,
  onConfirm,
  returnFocusRef,
  children,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: string;
  description: ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  tone?: "danger" | "primary";
  pending?: boolean;
  error?: string | null;
  confirmDisabled?: boolean;
  onConfirm: () => void;
  returnFocusRef?: RefObject<HTMLElement | null>;
  children?: ReactNode;
}) {
  const opener = useRef<HTMLElement | null>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const confirmRef = useRef<HTMLButtonElement>(null);
  const block = (e: Event) => {
    if (pending) e.preventDefault();
  };
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(next) => {
        if (!pending) onOpenChange(next);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content
          onOpenAutoFocus={(e) => {
            // Still the element that opened the dialog: focus has not moved yet.
            opener.current = document.activeElement instanceof HTMLElement ? document.activeElement : null;
            e.preventDefault();
            (tone === "danger" ? cancelRef : confirmRef).current?.focus();
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            const target = returnFocusRef?.current ?? opener.current;
            if (target?.isConnected) target.focus();
          }}
          onEscapeKeyDown={(e) => {
            // An open calendar takes the first Escape.
            if (document.querySelector("[data-picker]")) e.preventDefault();
            else block(e);
          }}
          onPointerDownOutside={block}
          onInteractOutside={block}
          className="fixed inset-x-0 top-1/2 z-50 mx-auto flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-[30rem] -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-[var(--shadow-raised)]"
        >
          <Dialog.Title className="text-title font-bold text-on-surface">{title}</Dialog.Title>
          <Dialog.Description className="text-body text-on-surface-variant">
            {description}
          </Dialog.Description>
          {children}
          {error && <Notice tone="error">{error}</Notice>}
          <div className="flex flex-col-reverse gap-2 pt-2 sm:flex-row sm:justify-end">
            <Button
              ref={cancelRef}
              variant="secondary"
              disabled={pending}
              onClick={() => { onOpenChange(false); }}
            >
              {cancelLabel}
            </Button>
            <Button
              ref={confirmRef}
              variant={tone === "danger" ? "danger" : "primary"}
              loading={pending}
              disabled={confirmDisabled}
              onClick={onConfirm}
            >
              {confirmLabel}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

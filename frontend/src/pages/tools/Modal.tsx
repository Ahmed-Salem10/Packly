import * as Dialog from "@radix-ui/react-dialog";
import type { ReactNode } from "react";
import { CloseIcon } from "../../components/icons";
import { cx } from "../../components/ui";

/** A window over the design for one job: export, history, checks. */
export function Modal({ open, onClose, title, text, wide = false, children }: { open: boolean; onClose: () => void; title: string; text: string; wide?: boolean; children: ReactNode }) {
  return (
    <Dialog.Root open={open} onOpenChange={(next) => { if (!next) onClose(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content className={cx("fixed inset-x-0 top-1/2 z-50 mx-auto flex max-h-[90dvh] w-[calc(100%-2rem)] -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-card border border-outline-variant bg-surface-lowest p-5 shadow-[var(--shadow-raised)] sm:p-6", wide ? "max-w-[56rem]" : "max-w-[34rem]")}>
          <div className="flex items-start gap-3">
            <div className="flex min-w-0 flex-1 flex-col gap-1">
              <Dialog.Title className="text-title font-bold">{title}</Dialog.Title>
              <Dialog.Description className="text-body-sm text-on-surface-variant">{text}</Dialog.Description>
            </div>
            <Dialog.Close aria-label="إغلاق" className="grid size-9 shrink-0 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low"><CloseIcon size={20} /></Dialog.Close>
          </div>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

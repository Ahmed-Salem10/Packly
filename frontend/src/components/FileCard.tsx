import type { ReactNode } from "react";
import { formatBytes } from "../features/files/upload";
import { DownloadIcon, FileIcon, ImageIcon } from "./icons";
import { cx } from "./ui";

export const isImageName = (name: string) => /\.(png|jpe?g)$/i.test(name);

const CARD = "flex min-w-0 items-center gap-3 rounded-control border border-outline-variant bg-surface-low p-2.5";

function FileFace({ filename, size, note, thumbnail }: { filename: string; size?: number | null | undefined; note?: string | null | undefined; thumbnail?: ReactNode }) {
  const kind = isImageName(filename) ? "صورة" : /\.pdf$/i.test(filename) ? "PDF" : "ملف";
  return (
    <>
      <span aria-hidden="true" className="grid size-12 shrink-0 place-items-center overflow-hidden rounded-sm bg-primary-container text-on-primary-container">
        {thumbnail ?? (kind === "صورة" ? <ImageIcon size={22} /> : <FileIcon size={22} />)}
      </span>
      <span className="flex min-w-0 flex-1 flex-col text-start">
        <span className="truncate text-label font-semibold text-on-surface" title={filename}>
          <bdi>{filename}</bdi>
        </span>
        <span className="text-body-sm font-normal text-on-surface-variant">
          {[kind, size ? formatBytes(size) : null, note].filter(Boolean).join(" · ")}
        </span>
      </span>
    </>
  );
}

/** A file in a form, with its own controls after it. */
export function FileCard({ children, ...face }: Parameters<typeof FileFace>[0] & { children?: ReactNode }) {
  return (
    <div className={cx(CARD, "flex-wrap sm:flex-nowrap")}>
      <div className="flex min-w-0 grow basis-full items-center gap-3 sm:basis-0">
        <FileFace {...face} />
      </div>
      {children}
    </div>
  );
}

/** A file to download: the whole card is the button. */
export function FileDownload({ onDownload, ...face }: Omit<Parameters<typeof FileFace>[0], "thumbnail"> & { onDownload: () => void }) {
  return (
    <button
      type="button"
      aria-label={`تنزيل ${face.filename}${face.note ? ` (${face.note})` : ""}`}
      onClick={onDownload}
      className={cx(CARD, "w-full transition-colors duration-[var(--duration-state)] hover:border-primary")}
    >
      <FileFace {...face} />
      <DownloadIcon size={18} className="shrink-0 text-on-surface-variant" />
    </button>
  );
}

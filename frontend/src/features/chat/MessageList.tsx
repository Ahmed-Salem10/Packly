import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useState } from "react";
import type { OrderMessage } from "../../api/http";
import { FileDownload } from "../../components/FileCard";
import { cx, Notice, Skeleton } from "../../components/ui";
import { messageFor } from "../../lib/messages";
import { CAIRO } from "../cairoTime";
import { saveBlob } from "../files/ProtectedImage";

const DAY = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { timeZone: CAIRO, day: "numeric", month: "long", year: "numeric" });
const TIME = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { timeZone: CAIRO, hour: "numeric", minute: "2-digit" });

type Load = (fileId: string) => Promise<Blob>;

function dayOf(iso: string): string {
  const day = DAY.format(new Date(iso));
  if (day === DAY.format(new Date())) return "النهارده";
  return day === DAY.format(new Date(Date.now() - 86_400_000)) ? "امبارح" : day;
}

function Picture({ id, name, load, onOpen }: { id: string; name: string; load: Load; onOpen: () => void }) {
  const image = useQuery({
    queryKey: ["message-file", id],
    queryFn: async () => URL.createObjectURL(await load(id)),
    staleTime: Infinity,
    gcTime: Infinity,
  });
  if (image.isError) return null; // the file's own button is below it
  if (!image.data) return <Skeleton className="h-40 w-56 max-w-full" />;
  return (
    <button type="button" onClick={onOpen} aria-label={`تنزيل الصورة ${name}`} className="block overflow-hidden rounded-control">
      <img src={image.data} alt={name} className="max-h-64 max-w-full object-contain" />
    </button>
  );
}

/**
 * The messages of one order, oldest first. `mine` is the reader's side (its
 * messages are at the start of the line); the Packly owner has none, and sees
 * who wrote each one.
 */
export function MessageList({
  items,
  mine,
  names,
  readByOther = 0,
  load,
}: {
  items: OrderMessage[];
  mine: "buyer" | "factory" | null;
  names: { buyer: string; factory: string };
  readByOther?: number;
  load: Load;
}) {
  const [error, setError] = useState<string | null>(null);
  const save = (id: string, name: string) => {
    setError(null);
    load(id)
      .then((blob) => {
        saveBlob(blob, name);
      })
      .catch((e: unknown) => {
        setError(messageFor(e));
      });
  };
  const rows: ReactNode[] = [];
  let day = "";
  for (const m of items) {
    const today = dayOf(m.sent_at);
    if (today !== day) {
      day = today;
      rows.push(
        <li key={`d${String(m.seq)}`} className="self-center rounded-full bg-surface-low px-3 py-0.5 text-body-sm text-on-surface-variant">
          {today}
        </li>,
      );
    }
    const own = m.side === (mine ?? "buyer");
    const picture = m.file?.content_type.startsWith("image/") === true;
    rows.push(
      <li key={m.seq} className={cx("flex max-w-[85%] flex-col gap-1", own ? "items-start self-start" : "items-end self-end")}>
        <div
          className={cx(
            "flex max-w-full flex-col gap-2 rounded-card px-3.5 py-2.5 text-body",
            own && mine
              ? "rounded-ss-sm bg-primary text-on-primary"
              : cx("border border-outline-variant bg-surface-lowest", own ? "rounded-ss-sm" : "rounded-ee-sm"),
          )}
        >
          <span className={cx("text-body-sm font-semibold", own && mine ? "text-on-primary" : "text-primary")}>
            {[m.sender_name, own && mine ? null : names[m.side]].filter(Boolean).join("، ")}
          </span>
          {m.file && picture && (
            <Picture
              id={m.file.file_id}
              name={m.file.filename}
              load={load}
              onOpen={() => {
                if (m.file) save(m.file.file_id, m.file.filename);
              }}
            />
          )}
          {m.file && !picture && (
            <FileDownload
              filename={m.file.filename}
              size={m.file.size_bytes}
              onDownload={() => {
                if (m.file) save(m.file.file_id, m.file.filename);
              }}
            />
          )}
          {m.body && (
            <p dir="auto" className="whitespace-pre-line [overflow-wrap:anywhere]">
              {m.body}
            </p>
          )}
        </div>
        <span className="text-body-sm text-on-surface-variant">
          <time dateTime={m.sent_at}>{TIME.format(new Date(m.sent_at))}</time>
          {own && mine && (m.seq <= readByOther ? "، اتقرت" : "، اتبعتت")}
        </span>
      </li>,
    );
  }
  return (
    <>
      {error && <Notice tone="error">{error}</Notice>}
      <ol aria-label="الرسائل" className="flex flex-col gap-3">
        {rows}
      </ol>
    </>
  );
}

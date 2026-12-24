import type { ReactNode } from "react";
import type { BadgeTone } from "./ui";
import { Badge } from "./ui";

export interface TimelineEvent {
  key: string;
  title: string;
  status: { text: string; tone: BadgeTone };
  /** ISO time. */
  at: string;
  details?: ReactNode;
}

const DATE = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { dateStyle: "medium", timeStyle: "short" });

export function formatDate(iso: string): string {
  return DATE.format(new Date(iso));
}

/** A newest-first history of requests and decisions. */
export function StatusTimeline({ events, label }: { events: TimelineEvent[]; label: string }) {
  if (events.length === 0) return <p className="text-body-sm text-on-surface-variant">لا يوجد سجل بعد.</p>;
  return (
    <ol aria-label={label} className="flex flex-col">
      {events.map((e, i) => (
        <li key={e.key} className="relative flex gap-3 pb-5 last:pb-0">
          {i < events.length - 1 && (
            <span aria-hidden="true" className="absolute start-[0.4375rem] top-4 h-full w-px bg-outline-variant" />
          )}
          <span aria-hidden="true" className="mt-1.5 size-3.5 shrink-0 rounded-full border-2 border-primary bg-surface-lowest" />
          <div className="flex min-w-0 flex-col gap-1">
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-label font-semibold">{e.title}</span>
              <Badge tone={e.status.tone}>{e.status.text}</Badge>
            </div>
            <time dateTime={e.at} className="text-label-sm text-on-surface-variant">
              {formatDate(e.at)}
            </time>
            {e.details && <div className="text-body-sm text-on-surface-variant">{e.details}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}

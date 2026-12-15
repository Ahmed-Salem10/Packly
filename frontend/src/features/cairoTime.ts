/**
 * Cairo wall time ↔ instant (Phase 5, architecture section 11).
 *
 * Deadlines are entered and shown in Cairo time whatever the browser's zone.
 * The offset comes from `Intl.DateTimeFormat` for `Africa/Cairo` (the
 * browser's tz data). A wall time that does not exist (the spring change) is
 * refused; one that occurs twice (the autumn change) maps to its second
 * occurrence. The server stores instants and shows its own Cairo time
 * (`quote_deadline_cairo`, computed by PostgreSQL); this helper only turns the
 * person's input into an instant with an explicit offset.
 */

export const CAIRO = "Africa/Cairo";

const PARTS = new Intl.DateTimeFormat("en-US", {
  timeZone: CAIRO,
  hourCycle: "h23",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

interface Wall {
  year: number;
  month: number;
  day: number;
  hour: number;
  minute: number;
}

function wallOf(instantMs: number): Wall & { second: number } {
  const get = (type: string) =>
    Number(
      PARTS.formatToParts(new Date(instantMs)).find((p) => p.type === type)
        ?.value ?? "0",
    );
  return {
    year: get("year"),
    month: get("month"),
    day: get("day"),
    hour: get("hour"),
    minute: get("minute"),
    second: get("second"),
  };
}

/** Cairo's offset from UTC at an instant, in minutes. */
export function cairoOffsetMinutes(instantMs: number): number {
  const w = wallOf(instantMs);
  const asUtc = Date.UTC(
    w.year,
    w.month - 1,
    w.day,
    w.hour,
    w.minute,
    w.second,
  );
  return Math.round((asUtc - Math.floor(instantMs / 1000) * 1000) / 60_000);
}

function parseWall(date: string, time: string): Wall | null {
  const d = /^(\d{4})-(\d{2})-(\d{2})$/.exec(date);
  const t = /^(\d{2}):(\d{2})$/.exec(time);
  if (!d || !t) return null;
  const wall = {
    year: Number(d[1]),
    month: Number(d[2]),
    day: Number(d[3]),
    hour: Number(t[1]),
    minute: Number(t[2]),
  };
  if (wall.month < 1 || wall.month > 12 || wall.day < 1 || wall.day > 31)
    return null;
  if (wall.hour > 23 || wall.minute > 59) return null;
  return wall;
}

function sameWall(a: Wall, b: Wall): boolean {
  return (
    a.year === b.year &&
    a.month === b.month &&
    a.day === b.day &&
    a.hour === b.hour &&
    a.minute === b.minute
  );
}

/**
 * The instant of a Cairo wall time, or null when that time does not exist in
 * Cairo (or the input is malformed). Ambiguous times give the later instant.
 */
export function cairoWallToInstant(date: string, time: string): Date | null {
  const wall = parseWall(date, time);
  if (!wall) return null;
  const asUtc = Date.UTC(
    wall.year,
    wall.month - 1,
    wall.day,
    wall.hour,
    wall.minute,
  );
  const offsets = new Set(
    [-86_400_000, 0, 86_400_000].map((shift) =>
      cairoOffsetMinutes(asUtc + shift),
    ),
  );
  const matches = [...offsets]
    .map((offset) => asUtc - offset * 60_000)
    .filter((instant) => sameWall(wallOf(instant), wall))
    .sort((a, b) => a - b);
  const last = matches.at(-1);
  return last === undefined ? null : new Date(last);
}

const pad = (n: number) => String(n).padStart(2, "0");

/** RFC 3339 with Cairo's explicit offset, as the API requires. */
export function toCairoIso(instant: Date): string {
  const ms = instant.getTime();
  const w = wallOf(ms);
  const offset = cairoOffsetMinutes(ms);
  const sign = offset >= 0 ? "+" : "-";
  const abs = Math.abs(offset);
  return (
    `${String(w.year)}-${pad(w.month)}-${pad(w.day)}T${pad(w.hour)}:${pad(w.minute)}:${pad(w.second)}` +
    `${sign}${pad(Math.floor(abs / 60))}:${pad(abs % 60)}`
  );
}

/** The Cairo date and time inputs ("YYYY-MM-DD", "HH:mm") for an instant. */
export function cairoInputs(iso: string | null | undefined): {
  date: string;
  time: string;
} {
  if (!iso) return { date: "", time: "" };
  const w = wallOf(new Date(iso).getTime());
  return {
    date: `${String(w.year)}-${pad(w.month)}-${pad(w.day)}`,
    time: `${pad(w.hour)}:${pad(w.minute)}`,
  };
}

/** "2026-05-01 12:00 (بتوقيت القاهرة)" for display. */
export function formatCairo(iso: string | null | undefined): string {
  if (!iso) return "—";
  const { date, time } = cairoInputs(iso);
  return `${date} ${time} (بتوقيت القاهرة)`;
}

/** Remaining time until `deadline`, measured against the server's clock. */
export function remaining(deadline: string, serverTime: string): string {
  const ms = new Date(deadline).getTime() - new Date(serverTime).getTime();
  if (ms <= 0) return "انتهى الموعد";
  const hours = Math.floor(ms / 3_600_000);
  if (hours >= 48) return `متبقٍ ${String(Math.floor(hours / 24))} يوم`;
  if (hours >= 1) return `متبقٍ ${String(hours)} ساعة`;
  return `متبقٍ ${String(Math.max(1, Math.floor(ms / 60_000)))} دقيقة`;
}

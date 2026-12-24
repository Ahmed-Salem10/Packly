/** Calendar dates as "YYYY-MM-DD" and times as "HH:mm", with no time zone. */
import { latinDigits } from "../auth/fields";

const pad = (n: number) => String(n).padStart(2, "0");
const at = (iso: string) => new Date(`${iso}T00:00:00Z`);
const isoOf = (d: Date) => d.toISOString().slice(0, 10);

const LONG = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" });
const MONTH = new Intl.DateTimeFormat("ar-EG-u-nu-latn", { month: "long", year: "numeric", timeZone: "UTC" });

export const longDate = (iso: string) => LONG.format(at(iso));
export const monthTitle = (iso: string) => MONTH.format(at(iso));

/** What a person types: 2026-12-30 or 30/12/2026, in Arabic or Latin digits. */
export function parseDate(text: string): string | null {
  const t = latinDigits(text.trim());
  const ymd = /^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/.exec(t);
  const dmy = /^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$/.exec(t);
  const [y, m, d] = ymd ? [ymd[1], ymd[2], ymd[3]] : dmy ? [dmy[3], dmy[2], dmy[1]] : [];
  if (!y || !m || !d) return null;
  const iso = `${y}-${pad(Number(m))}-${pad(Number(d))}`;
  const date = at(iso);
  // 31 February becomes another day (or none): refuse it.
  return !Number.isNaN(date.getTime()) && isoOf(date) === iso ? iso : null;
}

/** 9:30 or 09:30, on the 24-hour clock. */
export function parseTime(text: string): string | null {
  const m = /^(\d{1,2}):(\d{2})$/.exec(latinDigits(text.trim()));
  if (!m || Number(m[1]) > 23 || Number(m[2]) > 59) return null;
  return `${pad(Number(m[1]))}:${m[2] ?? ""}`;
}

export function addDays(iso: string, days: number): string {
  const d = at(iso);
  d.setUTCDate(d.getUTCDate() + days);
  return isoOf(d);
}

/** The same day in another month, or that month's last day. */
export function addMonths(iso: string, months: number): string {
  const d = at(iso);
  const day = d.getUTCDate();
  d.setUTCDate(1);
  d.setUTCMonth(d.getUTCMonth() + months);
  const last = new Date(Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 0)).getUTCDate();
  d.setUTCDate(Math.min(day, last));
  return isoOf(d);
}

/** Six weeks from the Saturday on or before the first of the month. */
export function monthWeeks(iso: string): string[][] {
  const first = `${iso.slice(0, 7)}-01`;
  const start = addDays(first, -((at(first).getUTCDay() + 1) % 7));
  return Array.from({ length: 6 }, (_, w) => Array.from({ length: 7 }, (_, d) => addDays(start, w * 7 + d)));
}

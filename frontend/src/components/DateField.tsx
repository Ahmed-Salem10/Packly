import type { KeyboardEvent, ReactNode } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { cairoInputs } from "../features/cairoTime";
import { addDays, addMonths, longDate, monthTitle, monthWeeks, parseDate, parseTime } from "../lib/dates";
import { CalendarIcon, ChevronDownIcon, ClockIcon } from "./icons";
import { TextField, cx } from "./ui";

const WEEKDAYS = [
  ["س", "السبت"], ["ح", "الأحد"], ["ن", "الاثنين"], ["ث", "الثلاثاء"], ["ر", "الأربعاء"], ["خ", "الخميس"], ["ج", "الجمعة"],
] as const;
const TIMES = Array.from({ length: 48 }, (_, i) => `${String(Math.floor(i / 2)).padStart(2, "0")}:${i % 2 ? "30" : "00"}`);

interface FieldProps {
  label: string;
  /** Empty, or complete and valid. */
  value: string;
  onChange: (value: string) => void;
  error?: string | undefined;
  className?: string;
}

/**
 * A field that is typed into or filled from a panel. Half-typed text stays
 * in the field only while it has the focus: what is shown afterwards is
 * always the value that will be sent.
 */
function PickerField({
  label, value, onChange, error, className, parse, show, placeholder, open, onOpen, openLabel, icon, panel,
}: FieldProps & {
  parse: (text: string) => string | null;
  show: (value: string) => string;
  placeholder: string;
  open: boolean;
  onOpen: (open: boolean) => void;
  openLabel: string;
  icon: ReactNode;
  panel: ReactNode;
}) {
  const [draft, setDraft] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const editing = draft !== null;
  // Taking the focus swaps "30 ديسمبر 2026" for "2026-12-30", which drops the
  // selection: without this, what is typed next is added to the old value.
  useLayoutEffect(() => {
    if (editing) input.current?.select();
  }, [editing]);
  const root = useRef<HTMLDivElement>(null);
  return (
    <div ref={root} className={cx("min-w-0", className)}>
      <TextField
        ref={input}
        label={label}
        error={error}
        autoComplete="off"
        placeholder={placeholder}
        value={draft ?? (value ? show(value) : "")}
        onFocus={() => {
          setDraft(value);
        }}
        onBlur={() => {
          setDraft(null);
        }}
        onChange={(e) => {
          setDraft(e.target.value);
          onChange(parse(e.target.value) ?? "");
        }}
        onKeyDown={(e) => {
          // Enter submits the form: not while the text is not a value yet.
          if (e.key === "Enter" && draft?.trim() && !parse(draft)) e.preventDefault();
        }}
        endAdornment={
          <button
            type="button"
            aria-label={openLabel}
            aria-haspopup="dialog"
            aria-expanded={open}
            onClick={() => {
              onOpen(!open);
            }}
            className="-me-2 grid size-9 place-items-center rounded-sm text-on-surface-variant hover:bg-surface-low hover:text-on-surface"
          >
            {icon}
          </button>
        }
      />
      {open && (
        <Panel
          anchor={root}
          label={openLabel}
          onClose={() => {
            onOpen(false);
          }}
        >
          {panel}
        </Panel>
      )}
    </div>
  );
}

/** Older browsers (and jsdom) show the panel as an ordinary element. */
const TOP_LAYER = "showPopover" in HTMLElement.prototype;

/** In the top layer, so that no card or dialog cuts it off. */
function Panel({ anchor, label, onClose, children }: { anchor: React.RefObject<HTMLElement | null>; label: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useLayoutEffect(() => {
    const panel = ref.current;
    const field = anchor.current;
    if (!panel || !field) return;
    if (TOP_LAYER) panel.showPopover();
    const place = () => {
      const f = (field.querySelector("input") ?? field).getBoundingClientRect();
      const { offsetWidth: w, offsetHeight: h } = panel;
      const below = f.bottom + 6;
      const top = below + h <= window.innerHeight ? below : f.top - 6 - h;
      panel.style.top = `${String(Math.max(8, top))}px`;
      panel.style.left = `${String(Math.min(Math.max(8, f.right - w), window.innerWidth - w - 8))}px`;
    };
    place();
    const first = panel.querySelector<HTMLElement>("[data-autofocus]");
    first?.focus({ preventScroll: true });
    // Only the list inside the panel scrolls to it, never the page.
    const list = first?.closest("ul");
    if (first && list) list.scrollTop += first.getBoundingClientRect().top - list.getBoundingClientRect().top - list.clientHeight / 2;
    const outside = (e: Event) => {
      if (e.target instanceof Node && !field.contains(e.target)) close.current();
    };
    const escape = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") close.current();
    };
    document.addEventListener("keydown", escape);
    document.addEventListener("pointerdown", outside);
    document.addEventListener("focusin", outside);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      // Closing from inside gives the focus back to the field's button.
      if (panel.contains(document.activeElement)) field.querySelector("button")?.focus();
      document.removeEventListener("keydown", escape);
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("focusin", outside);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [anchor]);
  return (
    <div
      ref={ref}
      {...(TOP_LAYER ? { popover: "manual" as const } : {})}
      role="dialog"
      aria-label={label}
      data-picker=""
      className="fixed inset-auto z-50 m-0 rounded-card border border-outline-variant bg-surface-lowest p-3 text-on-surface shadow-(--shadow-menu)"
    >
      {children}
    </div>
  );
}

/** A date, "YYYY-MM-DD". `min` greys out earlier days in the calendar. */
export function DateField({ min, ...field }: FieldProps & { min?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <PickerField
      {...field}
      parse={parseDate}
      show={longDate}
      placeholder="يوم/شهر/سنة"
      open={open}
      onOpen={setOpen}
      openLabel="فتح التقويم"
      icon={<CalendarIcon size={18} />}
      panel={
        <Calendar
          value={field.value}
          min={min}
          onPick={(day) => {
            field.onChange(day);
            setOpen(false);
          }}
        />
      }
    />
  );
}

/** Today in Cairo: the first day a deadline can be on. */
export const cairoToday = () => cairoInputs(new Date().toISOString()).date;

function Calendar({ value, min, onPick }: { value: string; min: string | undefined; onPick: (day: string) => void }) {
  const today = cairoToday();
  const [day, setDay] = useState(value || (min && min > today ? min : today));
  const grid = useRef<HTMLTableElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (moved.current) grid.current?.querySelector<HTMLElement>("[tabindex='0']")?.focus({ preventScroll: true });
    moved.current = false;
  }, [day]);
  const keys = (e: KeyboardEvent) => {
    // Right to left: the next day is on the left.
    const next = {
      ArrowLeft: () => addDays(day, 1),
      ArrowRight: () => addDays(day, -1),
      ArrowDown: () => addDays(day, 7),
      ArrowUp: () => addDays(day, -7),
      PageDown: () => addMonths(day, 1),
      PageUp: () => addMonths(day, -1),
    }[e.key];
    if (!next) return;
    e.preventDefault();
    moved.current = true;
    setDay(next());
  };
  const step = (label: string, months: number, turn: string) => (
    <button
      type="button"
      aria-label={label}
      onClick={() => {
        setDay(addMonths(day, months));
      }}
      className="grid size-9 place-items-center rounded-control text-on-surface-variant hover:bg-surface-low hover:text-on-surface"
    >
      <ChevronDownIcon size={18} className={turn} />
    </button>
  );
  return (
    <div className="flex w-70 flex-col gap-2">
      <div className="flex items-center justify-between">
        {step("الشهر السابق", -1, "-rotate-90")}
        <span aria-live="polite" className="text-label font-bold">
          {monthTitle(day)}
        </span>
        {step("الشهر التالي", 1, "rotate-90")}
      </div>
      <table ref={grid} aria-label={monthTitle(day)} className="w-full table-fixed border-collapse">
        <thead>
          <tr>
            {WEEKDAYS.map(([short, name]) => (
              <th key={name} scope="col" abbr={name} className="pb-1 text-body-sm font-semibold text-on-surface-variant">
                {short}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {monthWeeks(day).map((week) => (
            <tr key={week[0]}>
              {week.map((d) => {
                const chosen = d === value;
                return (
                  <td key={d} className="p-0.5 text-center">
                    {d.slice(0, 7) === day.slice(0, 7) && (
                      <button
                        type="button"
                        tabIndex={d === day ? 0 : -1}
                        {...(d === day ? { "data-autofocus": "" } : {})}
                        aria-label={longDate(d)}
                        aria-pressed={chosen}
                        aria-current={d === today ? "date" : undefined}
                        // Still reachable with the arrows, unlike `disabled`.
                        aria-disabled={min !== undefined && d < min}
                        onKeyDown={keys}
                        onClick={() => {
                          if (min === undefined || d >= min) onPick(d);
                        }}
                        className={cx(
                          "grid h-9 w-full place-items-center rounded-control text-body tabular-nums",
                          chosen
                            ? "bg-primary font-bold text-on-primary"
                            : "hover:bg-surface-low aria-disabled:cursor-not-allowed aria-disabled:opacity-40",
                          !chosen && d === today && "font-bold text-primary ring-1 ring-primary ring-inset",
                        )}
                      >
                        {Number(d.slice(8))}
                      </button>
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** A time on the 24-hour clock, "HH:mm": typed, or picked by the half hour. */
export function TimeField(field: FieldProps) {
  const [open, setOpen] = useState(false);
  const start = TIMES.includes(field.value) ? field.value : "12:00";
  return (
    <PickerField
      {...field}
      parse={parseTime}
      show={(v) => v}
      placeholder="12:00"
      open={open}
      onOpen={setOpen}
      openLabel="اختيار الساعة"
      icon={<ClockIcon size={18} />}
      panel={
        <ul className="grid max-h-64 w-60 grid-cols-3 gap-1 overflow-y-auto">
          {TIMES.map((t) => (
            <li key={t}>
              <button
                type="button"
                {...(t === start ? { "data-autofocus": "" } : {})}
                aria-pressed={t === field.value}
                onClick={() => {
                  field.onChange(t);
                  setOpen(false);
                }}
                className={cx(
                  "h-9 w-full rounded-control text-body tabular-nums",
                  t === field.value ? "bg-primary font-bold text-on-primary" : "hover:bg-surface-low",
                )}
              >
                {t}
              </button>
            </li>
          ))}
        </ul>
      }
    />
  );
}

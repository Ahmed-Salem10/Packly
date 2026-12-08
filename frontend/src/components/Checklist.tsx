import { Link } from "react-router";
import { AlertIcon, CheckIcon } from "./icons";
import { cx } from "./ui";

export interface ChecklistItem {
  key: string;
  label: string;
  done: boolean;
  required: boolean;
  /** Where the item is resolved; shown while it is missing. */
  to?: string | undefined;
}

/** Required and recommended items, each done or missing (requirements 6). */
export function Checklist({ items, label }: { items: ChecklistItem[]; label: string }) {
  const required = items.filter((i) => i.required);
  const done = required.filter((i) => i.done).length;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-body-sm text-on-surface-variant" aria-live="polite">
        {`اكتمل ${String(done)} من ${String(required.length)} من العناصر المطلوبة`}
      </p>
      <ul aria-label={label} className="flex flex-col gap-2">
        {items.map((item) => (
          <li key={item.key} className="flex items-start gap-2.5">
            <span
              className={cx(
                "mt-0.5 grid size-5 shrink-0 place-items-center rounded-full",
                item.done ? "bg-success text-on-primary" : item.required ? "bg-warning-container text-on-warning-container" : "bg-surface-low text-on-surface-variant",
              )}
              aria-hidden="true"
            >
              {item.done ? <CheckIcon size={12} /> : <AlertIcon size={12} />}
            </span>
            <span className="flex flex-col gap-0.5">
              <span className="text-body">
                {item.label}
                <span className="sr-only">{item.done ? " — مكتمل" : " — غير مكتمل"}</span>
              </span>
              <span className="text-label-sm text-on-surface-variant">
                {item.required ? "مطلوب" : "مقترح"}
                {!item.done && item.to && (
                  <>
                    {" · "}
                    <Link to={item.to} className="font-semibold text-primary underline-offset-2 hover:underline">
                      أكمله الآن
                    </Link>
                  </>
                )}
              </span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

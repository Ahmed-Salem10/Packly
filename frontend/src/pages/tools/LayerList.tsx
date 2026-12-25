import { useState } from "react";
import { EyeIcon, EyeOffIcon, UpIcon } from "../../components/icons";
import { cx } from "../../components/ui";
import { reorder, withGroups } from "../../features/designs/layers";
import type { Layer } from "../../features/designs/model";
import { describeLayer } from "../../features/designs/model";
import { IconButton } from "./controls";
import { GroupIcon, LockIcon, UnlockIcon } from "./icons";
import type { Studio } from "./studio";

/** The side's elements, nearest the viewer first. */
export function LayerList({ s }: { s: Studio }) {
  const { layers, ids } = s;
  const [renaming, setRenaming] = useState<string | null>(null);
  const change = (id: string, to: Partial<Layer>) => { s.setLayers(layers.map((l) => (l.id === id ? ({ ...l, ...to } as Layer) : l))); };
  return (
    <section aria-label="العناصر" className="flex flex-col gap-2">
      <h2 className="text-label font-bold">العناصر ({layers.length})</h2>
      {layers.length === 0 ? (
        <p className="text-body-sm text-on-surface-variant">لا توجد عناصر على هذا الوجه بعد.</p>
      ) : (
        <ul className="flex flex-col gap-0.5">
          {layers.toReversed().map((layer) => {
            const name = describeLayer(layer);
            const on = ids.has(layer.id);
            return (
              <li key={layer.id} className={cx("flex items-center rounded-control ps-1", on ? "bg-primary-container text-on-primary-container" : "hover:bg-surface-low", layer.hidden && "opacity-60")}>
                {layer.group && <GroupIcon size={14} className="mx-1 shrink-0 text-on-surface-variant" />}
                {renaming === layer.id ? (
                  <input
                    aria-label="اسم العنصر"
                    autoFocus // eslint-disable-line jsx-a11y/no-autofocus -- opened by the person, by double click
                    defaultValue={layer.name ?? ""}
                    maxLength={60}
                    onBlur={(e) => { change(layer.id, { name: e.target.value.trim() || null }); setRenaming(null); }}
                    onKeyDown={(e) => { if (e.key === "Enter" || e.key === "Escape") e.currentTarget.blur(); }}
                    className="h-9 w-0 min-w-0 flex-1 rounded-sm border border-primary bg-surface-lowest px-2 text-body-sm"
                  />
                ) : (
                  <button
                    type="button"
                    aria-pressed={on}
                    title="اضغط مرتين لتغيير الاسم"
                    onClick={(e) => {
                      const own = withGroups(layers, [layer.id]);
                      if (e.shiftKey || e.ctrlKey || e.metaKey) s.select(on ? [...ids].filter((id) => !own.includes(id)) : [...ids, ...own]);
                      else s.select(own);
                    }}
                    onDoubleClick={() => { if (!s.readOnly) setRenaming(layer.id); }}
                    className="h-9 min-w-0 flex-1 truncate px-2 text-start text-body-sm font-semibold"
                  >
                    {name}
                  </button>
                )}
                {!s.readOnly && (
                  <>
                    <IconButton label={`${name}: للأمام`} disabled={layer === layers.at(-1)} onClick={() => { s.setLayers(reorder(layers, new Set([layer.id]), "forward")); }}><UpIcon size={16} /></IconButton>
                    <IconButton label={`${name}: للخلف`} disabled={layer === layers[0]} onClick={() => { s.setLayers(reorder(layers, new Set([layer.id]), "backward")); }}><UpIcon size={16} className="rotate-180" /></IconButton>
                    <IconButton label={layer.hidden ? `إظهار ${name}` : `إخفاء ${name}`} onClick={() => { change(layer.id, { hidden: layer.hidden ? null : true }); }}>{layer.hidden ? <EyeOffIcon size={16} /> : <EyeIcon size={16} />}</IconButton>
                    <IconButton label={layer.locked ? `فك قفل ${name}` : `قفل ${name}`} onClick={() => { change(layer.id, { locked: layer.locked ? null : true }); }}>{layer.locked ? <LockIcon size={16} /> : <UnlockIcon size={16} className="opacity-60" />}</IconButton>
                  </>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

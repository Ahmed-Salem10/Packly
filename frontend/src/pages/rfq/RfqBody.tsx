import type { ReactNode } from "react";
import type { Rfq } from "../../api/http";
import { FileDownload } from "../../components/FileCard";
import { Button, Card } from "../../components/ui";
import { formatCairo } from "../../features/cairoTime";
import { unitLabel } from "../../features/rfq/labels";

/**
 * The RFQ's fields, items and attachments, as the buyer and an invited
 * factory see them (Step 5.2: shared by both sides). ``onDownload`` fetches
 * an attachment through the caller's own route.
 */
export function RfqBody({
  rfq,
  onDownload,
  onOpenDesign,
  children,
}: {
  rfq: Rfq;
  onDownload: (fileId: string, filename: string) => void;
  /** The buyer can open the frozen design; a factory has its PDF. */
  onOpenDesign?: (versionId: string) => void;
  children?: ReactNode;
}) {
  return (
    <>
      <Card className="p-5">
        <dl className="grid gap-3 md:grid-cols-2">
          <Field label="نوع التغليف" value={rfq.packaging_type?.label_ar} />
          <Field
            label="محافظة التسليم"
            value={rfq.delivery_governorate?.label_ar}
          />
          <Field label="عنوان التسليم" value={rfq.delivery_address} />
          <Field
            label="تاريخ التسليم المطلوب"
            value={rfq.target_delivery_date}
          />
          <Field
            label="آخر موعد للعروض"
            value={formatCairo(rfq.quote_deadline)}
          />
          <Field label="العملة" value="جنيه مصري (EGP)" />
        </dl>
        {rfq.description && (
          <p className="mt-4 whitespace-pre-line text-body">
            {rfq.description}
          </p>
        )}
      </Card>

      <section aria-label="البنود" className="flex flex-col gap-3">
        <h2 id="items-title" className="text-title font-semibold">
          البنود
        </h2>
        {rfq.items.length === 0 ? (
          <p className="text-body text-on-surface-variant">لا توجد بنود بعد.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-body">
              <thead>
                <tr className="text-start text-label">
                  <th scope="col" className="p-2 text-start">
                    #
                  </th>
                  <th scope="col" className="p-2 text-start">
                    البند
                  </th>
                  <th scope="col" className="p-2 text-start">
                    الكمية
                  </th>
                  <th scope="col" className="p-2 text-start">
                    الخامة
                  </th>
                  <th scope="col" className="p-2 text-start">
                    المقاس (مم)
                  </th>
                </tr>
              </thead>
              <tbody>
                {rfq.items.map((item) => (
                  <tr key={item.id} className="border-t border-outline">
                    <td className="p-2">{item.position}</td>
                    <td className="p-2">
                      {item.name}
                      <span className="block text-body-sm text-on-surface-variant">
                        {item.packaging_type.label_ar}
                        {item.product_type
                          ? ` · ${item.product_type.label_ar}`
                          : ""}
                      </span>
                      <Details item={item} />
                    </td>
                    <td className="p-2">
                      {item.quantity} {unitLabel(item.unit)}
                    </td>
                    <td className="p-2">{item.material.label_ar}</td>
                    <td className="p-2">
                      {[item.length_mm, item.width_mm, item.height_mm]
                        .filter((v) => v !== null)
                        .join(" × ") || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {rfq.designs.length > 0 && (
        <section aria-label="التصميم المرفق" className="flex flex-col gap-2">
          <h2 className="text-title font-semibold">التصميم المرفق</h2>
          <ul className="flex flex-col gap-2">
            {rfq.designs.map((d) => (
              <li key={d.version_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-card border border-outline-variant bg-surface-lowest p-4">
                <div className="min-w-0 flex-1 basis-60">
                  <p className="text-label font-semibold">{d.name} · النسخة {d.number}</p>
                  <p className="text-body-sm text-on-surface-variant">
                    نسخة ثابتة من {formatCairo(d.created_at)}، لا تتغير بأي تعديل لاحق. رقم التحقق <bdi dir="ltr">{d.sha256.slice(0, 12)}</bdi> مكتوب في ملف التصميم المرفق.
                  </p>
                </div>
                {onOpenDesign && <Button variant="secondary" className="h-10" onClick={() => { onOpenDesign(d.version_id); }}>افتح النسخة</Button>}
              </li>
            ))}
          </ul>
        </section>
      )}

      {rfq.attachments.length > 0 && (
        <section aria-label="المرفقات" className="flex flex-col gap-2">
          <h2 id="files-title" className="text-title font-semibold">
            المرفقات
          </h2>
          <ul className="grid gap-2 md:grid-cols-2">
            {rfq.attachments.map((a) => (
              <li key={a.file_id}>
                <FileDownload
                  filename={a.filename}
                  size={a.size_bytes}
                  note={a.item_position ? `البند ${String(a.item_position)}` : null}
                  onDownload={() => {
                    onDownload(a.file_id, a.filename);
                  }}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
      {children}
    </>
  );
}

/** What the table has no column for, when the buyer gave it. */
function Details({ item }: { item: Rfq["items"][number] }) {
  const lines: [string, string | null | undefined][] = [
    ["الطباعة", item.printing_method?.label_ar],
    ["عدد الألوان", item.colors_count?.toString()],
    ["التشطيبات", item.finishes.map((f) => f.label_ar).join("، ")],
    ...item.attributes.map((a): [string, string] => [a.name, a.value]),
    ["الجودة", item.quality_requirements],
    ["ملاحظات", item.notes],
  ];
  const known = lines.filter(([, value]) => value);
  if (known.length === 0) return null;
  return (
    <ul className="mt-1.5 flex min-w-48 flex-col gap-0.5 text-body-sm">
      {known.map(([label, value]) => (
        <li key={label} className="whitespace-pre-line break-words">
          <span className="text-on-surface-variant">{label}:</span> {value}
        </li>
      ))}
    </ul>
  );
}

function Field({
  label,
  value,
}: {
  label: string;
  value: string | null | undefined;
}) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-body-sm text-on-surface-variant">{label}</dt>
      <dd className="text-body">{value ?? "—"}</dd>
    </div>
  );
}

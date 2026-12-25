import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../../api/http";
import type { DesignVersionSummary } from "../../api/http";
import { DownloadIcon } from "../../components/icons";
import { Badge, Button, EmptyState, Notice, Spinner, TextField, cx } from "../../components/ui";
import { designPdf, designPng, realSizeDpi, realSizePdf, saveFile, sidePng, sideSvg } from "../../features/designs/exportDesign";
import { artOf, isPlain, sideName, sidesOf } from "../../features/designs/model";
import type { Finding, Level } from "../../features/designs/preflight";
import { versionsKey, useVersions } from "../../features/designs/queries";
import { formatCairo } from "../../features/cairoTime";
import { messageFor } from "../../lib/messages";
import { ApiError } from "../../api/http";
import { Toggle } from "./controls";
import { HistoryIcon } from "./icons";
import { Modal } from "./Modal";
import type { Angle } from "./Model";
import type { Studio } from "./studio";
import { VersionView } from "./VersionView";

export const fileFailure = (e: unknown) => (e instanceof ApiError ? messageFor(e) : "تعذر تجهيز الملف. أغلق البرامج الثقيلة وحاول مرة أخرى.");

// ───────────── export ─────────────

export function ExportDialog({ s, name, angle, onClose }: { s: Studio; name: string; angle: Angle; onClose: () => void }) {
  const { doc, side, images } = s;
  const [busy, setBusy] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [clear, setClear] = useState(false);
  const printed = sidesOf(doc).filter((x) => !isPlain(artOf(doc, x)));
  const dpi = Math.min(300, ...printed.map((x) => realSizeDpi(doc, x)));
  const here = sideName(doc, side);
  const run = async (key: string, make: () => Promise<File>) => {
    setBusy(key);
    setFailure(null);
    // Lets the button show its spinner before the drawing starts.
    await new Promise((done) => { setTimeout(done, 30); });
    try {
      saveFile(await make());
    } catch (e) {
      setFailure(fileFailure(e));
    } finally {
      setBusy(null);
    }
  };
  const rows: [string, string, string, () => Promise<File>][] = [
    ["reference", "ملف المصنع المرجعي (PDF)", "الشكل والمفرود وكل وجه، وصفحة لكل تشطيب. نفس الملف الذي يُرسل مع طلب السعر.", () => designPdf(name, doc, images)],
    ["real", "مقاس حقيقي (PDF)", `كل وجه بمقاسه${doc.print ? " مع زيادة القص وعلاماته" : ""}، بدقة ${String(dpi)} نقطة في البوصة، ألوان RGB. المصنع يجهّزه للطباعة.`, () => realSizePdf(name, doc, images)],
    ["model", "صورة المجسم (PNG)", "بنفس الزاوية التي اخترتها، للمشاركة أو المتجر.", () => designPng(name, doc, images, angle.yaw, angle.pitch, clear ? null : "#eef3fa")],
    ["side", `وجه «${here}» (PNG)`, "التصميم مسطحاً بجودة عالية.", () => sidePng(name, doc, side, images, 3000, clear)],
    ["svg", `وجه «${here}» (SVG)`, "الأشكال تبقى خطوطاً قابلة للتعديل. النصوص والصور والنقوش تُحفظ كصور عالية الدقة.", () => sideSvg(name, doc, side, images)],
  ];
  return (
    <Modal open onClose={onClose} title="تصدير التصميم" text="كل الملفات تُجهز على جهازك. لا يوجد هنا ملف طباعة نهائي؛ المصنع يراجع القص والألوان.">
      {failure && <Notice tone="error">{failure}</Notice>}
      <ul className="flex flex-col divide-y divide-outline-variant">
        {rows.map(([key, title, text, make]) => (
          <li key={key} className="flex items-center gap-3 py-3">
            <div className="min-w-0 flex-1">
              <h3 className="text-label font-semibold">{title}</h3>
              <p className="text-body-sm text-on-surface-variant">{text}</p>
            </div>
            <Button variant="secondary" className="h-10 shrink-0" aria-label={`تنزيل ${title}`} loading={busy === key} disabled={busy !== null || (key === "real" && printed.length === 0 && !doc.dieline)} onClick={() => void run(key, make)}>
              <DownloadIcon size={18} />
            </Button>
          </li>
        ))}
      </ul>
      <Toggle label="صور PNG بخلفية شفافة" on={clear} onChange={setClear} />
    </Modal>
  );
}

// ───────────── checks and sending ─────────────

const LEVEL: Record<Level, [string, "error" | "warning" | "neutral"]> = { stop: ["يمنع الإرسال", "error"], warn: ["راجعه", "warning"], note: ["للمصنع", "neutral"] };

export function CheckDialog({ findings, sending, busy, failure, onShow, onSend, onClose }: {
  findings: Finding[]; sending: boolean; busy: boolean; failure: string | null; onShow: (f: Finding) => void; onSend: (() => void) | null; onClose: () => void;
}) {
  const stop = findings.some((f) => f.level === "stop");
  const warns = findings.filter((f) => f.level === "warn").length;
  return (
    <Modal open onClose={() => { if (!busy) onClose(); }} title={sending ? "مراجعة قبل الإرسال" : "فحص التصميم"} text="فحص تلقائي لما نراه في التصميم. لا يغني عن مراجعة المصنع لقالب القص والألوان والتشطيب.">
      {failure && <Notice tone="error">{failure}</Notice>}
      <p role="status" className="text-label font-semibold">{stop ? "هناك ما يمنع الإرسال." : warns > 0 ? `لا يوجد ما يمنع الإرسال، و${String(warns)} ملاحظة تستحق المراجعة.` : "لا توجد مشاكل ظاهرة."}</p>
      <ul className="flex flex-col gap-2">
        {findings.map((f, i) => {
          const [label, tone] = LEVEL[f.level];
          return (
            <li key={`${f.code}-${f.layerId ?? ""}-${String(i)}`} className="flex items-start gap-2 rounded-control bg-surface-low p-3 text-body-sm">
              <Badge tone={tone}>{label}</Badge>
              <span className="min-w-0 flex-1 break-words">{f.text}</span>
              {f.layerId && <button type="button" disabled={busy} onClick={() => { onShow(f); }} className="shrink-0 font-semibold text-primary hover:underline">أرني</button>}
            </li>
          );
        })}
      </ul>
      {onSend && (
        <div className="flex flex-col gap-2 border-t border-outline-variant pt-4">
          <p className="text-body-sm text-on-surface-variant">نحفظ نسخة ثابتة من التصميم الآن ونرفقها بالطلب. أي تعديل بعدها لا يغيّر ما وصل للمصنع.</p>
          <Button loading={busy} disabled={stop} onClick={onSend}>ثبّت النسخة وأكمل طلب السعر</Button>
        </div>
      )}
    </Modal>
  );
}

// ───────────── version history ─────────────

const KIND: Record<DesignVersionSummary["kind"], [string, "primary" | "neutral" | "success"]> = { auto: ["تلقائية", "neutral"], manual: ["حفظتها بنفسك", "primary"], submitted: ["أُرسلت لطلب سعر", "success"] };

export function VersionsDialog({ s, base, onRestored, onClose }: { s: Studio; base: () => Promise<number | null>; onRestored: () => void; onClose: () => void }) {
  const queryClient = useQueryClient();
  const versions = useVersions(s.orgId, s.designId);
  const [chosen, setChosen] = useState<DesignVersionSummary | null>(null);
  const [label, setLabel] = useState("");
  const [busy, setBusy] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const run = async (work: (version: number) => Promise<void>) => {
    setBusy(true);
    setFailure(null);
    try {
      const version = await base();
      if (version === null) setFailure("احفظ التصميم أولاً. راجع اتصالك بالإنترنت ثم حاول مرة أخرى.");
      else await work(version);
    } catch (e) {
      setFailure(messageFor(e));
    } finally {
      setBusy(false);
    }
  };
  const items = versions.data?.items ?? [];
  return (
    <Modal open wide onClose={() => { if (!busy) onClose(); }} title="نسخ التصميم" text="نسخ ثابتة لا تتغير. الرجوع لنسخة يحفظ شغلك الحالي كنسخة أولاً.">
      {failure && <Notice tone="error">{failure}</Notice>}
      {!s.readOnly && (
        <form
          className="flex flex-wrap items-end gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            void run(async (version) => {
              await api.designs.freeze(s.orgId, s.designId, version, "manual", label.trim() || null);
              setLabel("");
              await queryClient.invalidateQueries({ queryKey: versionsKey(s.orgId, s.designId) });
            });
          }}
        >
          <div className="min-w-0 flex-1 basis-56"><TextField label="اسم النسخة (اختياري)" maxLength={100} value={label} onChange={(e) => { setLabel(e.target.value); }} /></div>
          <Button type="submit" variant="secondary" loading={busy}>احفظ نسخة الآن</Button>
        </form>
      )}
      {versions.isPending ? <Spinner label="جارٍ تحميل النسخ" /> : versions.isError ? <Notice tone="error">{messageFor(versions.error)}</Notice> : items.length === 0 ? (
        <EmptyState icon={<HistoryIcon size={22} />} title="لا توجد نسخ بعد" text="تُحفظ نسخة عند الإرسال للمصنع، أو عندما تحفظها بنفسك." />
      ) : (
        <div className="grid items-start gap-4 md:grid-cols-[1fr_1.2fr]">
          <ul aria-label="النسخ المحفوظة" className="flex max-h-[50vh] flex-col gap-1 overflow-y-auto">
            {items.map((v) => (
              <li key={v.id}>
                <button type="button" aria-pressed={chosen?.id === v.id} onClick={() => { setChosen(v); }} className={cx("flex w-full flex-col gap-1 rounded-control border p-3 text-start", chosen?.id === v.id ? "border-primary bg-primary-container text-on-primary-container" : "border-outline-variant hover:bg-surface-low")}>
                  <span className="flex flex-wrap items-center gap-2 text-label font-semibold">النسخة {v.number}{v.label && `: ${v.label}`}<Badge tone={KIND[v.kind][1]}>{KIND[v.kind][0]}</Badge></span>
                  <span className="text-body-sm">{formatCairo(v.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
          {chosen ? (
            <div className="flex flex-col gap-3">
              <VersionView key={chosen.id} orgId={s.orgId} versionId={chosen.id} />
              {!s.readOnly && (
                <Button loading={busy} onClick={() => void run(async (version) => {
                  await api.designs.restore(s.orgId, s.designId, version, chosen.id);
                  void queryClient.invalidateQueries({ queryKey: versionsKey(s.orgId, s.designId) });
                  onRestored();
                })}>ارجع للنسخة {chosen.number}</Button>
              )}
            </div>
          ) : <p className="text-body-sm text-on-surface-variant">اختر نسخة لتشاهدها.</p>}
        </div>
      )}
    </Modal>
  );
}

// ───────────── shortcuts ─────────────

const KEYS: [string, string][] = [
  ["Ctrl + Z / Ctrl + Y", "تراجع / إعادة"], ["Ctrl + C / X / V", "نسخ / قص / لصق"], ["Ctrl + D", "نسخة من المختار"], ["Alt + سحب", "تحريك نسخة"],
  ["Ctrl + A", "اختيار كل العناصر"], ["Shift + ضغطة", "إضافة عنصر للاختيار"], ["Ctrl + G / Ctrl + Shift + G", "تجميع / فك التجميع"],
  ["الأسهم / Shift + الأسهم", "تحريك 1 مم / 10 مم"], ["Delete", "حذف"], ["[ / ]", "للخلف / للأمام"], ["Ctrl + + / − / 0", "تكبير / تصغير / الوجه كاملاً"],
  ["Ctrl + عجلة الماوس", "تكبير عند المؤشر"], ["Space + سحب", "تحريك مساحة العمل"], ["Ctrl أثناء السحب", "بدون التصاق بالخطوط"], ["Shift أثناء التدوير", "زوايا 15°"], ["Esc", "إلغاء الاختيار"],
];
export function KeysDialog({ onClose }: { onClose: () => void }) {
  return (
    <Modal open onClose={onClose} title="اختصارات لوحة المفاتيح" text="تعمل باللغتين العربية والإنجليزية. على ماك استخدم Cmd بدلاً من Ctrl.">
      <dl className="grid grid-cols-[auto_1fr] gap-x-5 gap-y-2 text-body-sm">
        {KEYS.map(([key, text]) => (
          <div key={key} className="contents">
            <dt className="font-semibold"><bdi>{key}</bdi></dt>
            <dd>{text}</dd>
          </div>
        ))}
      </dl>
    </Modal>
  );
}

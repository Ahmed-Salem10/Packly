import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import type { BuyerInvitation, DirectoryEntry } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { SelectField } from "../../components/forms";
import { Badge, Button, Notice, TextField } from "../../components/ui";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { messageFor } from "../../lib/messages";
import { newKey } from "./common";

/** At most 20 factories per invitation request (E14). */
export const PICK_LIMIT = 20;

const NOT_ELIGIBLE: Record<string, string> = {
  unknown: "ليس مصنعاً في الدليل",
  not_verified: "غير موثق",
  not_listed: "غير مُدرج في الدليل",
  // The buyer is not told why Packly or the factory stopped new requests.
  suspended: "لا يستقبل طلبات جديدة حالياً",
  rfq_blocked: "لا يستقبل طلبات جديدة حالياً",
  subscription_ended: "لا يستقبل طلبات جديدة حالياً",
};

/** Per-factory reasons a refusal carries (F-03), keyed by organization id. */
export function refusalReasons(e: unknown): Record<string, string> {
  if (!(e instanceof ApiError) || !e.details || typeof e.details !== "object") return {};
  const details = e.details as Record<string, unknown>;
  if (e.code === "factory_not_eligible" && details.factories && typeof details.factories === "object") {
    return Object.fromEntries(
      Object.entries(details.factories as Record<string, string>).map(([id, why]) => [
        id,
        NOT_ELIGIBLE[why] ?? why,
      ]),
    );
  }
  const ids = Array.isArray(details.organization_ids) ? (details.organization_ids as string[]) : [];
  const why =
    e.code === "conflict_of_interest"
      ? "يشترك في عضو مع منشأتك"
      : e.code === "invitation_exists"
        ? "مدعو بالفعل"
        : null;
  return why ? Object.fromEntries(ids.map((id) => [id, why])) : {};
}

/**
 * The buyer picks verified, listed factories from the directory and invites
 * them (E12, E14). Filters: name, packaging type, governorate. The key is
 * kept for one selection so a retry cannot invite twice.
 */
export function FactoryPickerDialog({
  open,
  onOpenChange,
  orgId,
  rfqId,
  invitedIds,
  onInvited,
  initialPackagingTypeId = "",
  initialGovernorateId = "",
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  orgId: string;
  rfqId: string;
  invitedIds: Set<string>;
  onInvited: (created: BuyerInvitation[]) => void;
  /** Filters to start from (the suggestions' empty state, Phase 6A.6). */
  initialPackagingTypeId?: string;
  initialGovernorateId?: string;
}) {
  const vocabulary = useVocabulary();
  const [q, setQ] = useState("");
  const [packagingTypeId, setPackagingTypeId] = useState(initialPackagingTypeId);
  const [governorateId, setGovernorateId] = useState(initialGovernorateId);
  const [selected, setSelected] = useState<DirectoryEntry[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const key = useRef(newKey());

  const search = useQuery({
    queryKey: ["factory-directory", orgId, "verified", q.trim(), packagingTypeId, governorateId],
    enabled: open,
    queryFn: () =>
      api.directory(orgId, {
        verified: true, // only a verified factory can be invited
        ...(q.trim() ? { q: q.trim() } : {}),
        ...(packagingTypeId ? { packagingTypeId } : {}),
        ...(governorateId ? { governorateId } : {}),
      }),
  });

  const toggle = (entry: DirectoryEntry) => {
    setError(null);
    setSelected((current) =>
      current.some((s) => s.organization_id === entry.organization_id)
        ? current.filter((s) => s.organization_id !== entry.organization_id)
        : current.length >= PICK_LIMIT
          ? current
          : [...current, entry],
    );
    key.current = newKey(); // a different selection is a different request
  };

  const submit = async () => {
    if (pending || selected.length === 0) return;
    setPending(true);
    setError(null);
    setReasons({});
    try {
      const created = await api.rfqs.invite(
        orgId,
        rfqId,
        selected.map((s) => s.organization_id),
        key.current,
      );
      key.current = newKey();
      setSelected([]);
      onInvited(created);
    } catch (e) {
      setError(messageFor(e));
      setReasons(refusalReasons(e));
    } finally {
      setPending(false);
    }
  };

  const atLimit = selected.length >= PICK_LIMIT;

  return (
    <Dialog.Root
      open={open}
      onOpenChange={(o) => {
        if (!pending) onOpenChange(o);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-scrim/50" />
        <Dialog.Content
          className="fixed inset-x-0 top-8 z-50 mx-auto flex max-h-[90dvh] w-[calc(100%-2rem)] max-w-[44rem] flex-col gap-4 overflow-y-auto rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-[var(--shadow-raised)]"
        >
          <Dialog.Title className="text-title font-bold text-on-surface">دعوة مصانع</Dialog.Title>
          <Dialog.Description className="text-body text-on-surface-variant">
            تظهر هنا المصانع الموثقة فقط، لأن الدعوة متاحة لها وحدها. اختر حتى {PICK_LIMIT} مصنعاً في المرة.
          </Dialog.Description>
          <div className="grid gap-3 md:grid-cols-3">
            <TextField
              label="اسم المصنع"
              value={q}
              maxLength={100}
              onChange={(e) => {
                setQ(e.target.value);
              }}
            />
            <SelectField
              label="نوع التغليف"
              value={packagingTypeId}
              onChange={(e) => {
                setPackagingTypeId(e.target.value);
              }}
            >
              <option value="">الكل</option>
              {valuesOf(vocabulary.data, "packaging_type").map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label_ar}
                </option>
              ))}
            </SelectField>
            <SelectField
              label="المحافظة"
              value={governorateId}
              onChange={(e) => {
                setGovernorateId(e.target.value);
              }}
            >
              <option value="">الكل</option>
              {valuesOf(vocabulary.data, "governorate").map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label_ar}
                </option>
              ))}
            </SelectField>
          </div>

          {search.isPending ? (
            <p role="status" className="text-body text-on-surface-variant">
              جارٍ البحث في الدليل…
            </p>
          ) : search.isError ? (
            <Notice tone="error">{messageFor(search.error)}</Notice>
          ) : search.data.items.length === 0 ? (
            <p className="text-body text-on-surface-variant">لا توجد مصانع مطابقة.</p>
          ) : (
            <ul aria-label="نتائج الدليل" className="flex flex-col gap-2">
              {search.data.items.map((entry) => {
                const id = entry.organization_id;
                const invited = invitedIds.has(id);
                const checked = selected.some((s) => s.organization_id === id);
                const reason = reasons[id];
                return (
                  <li key={id} className="flex flex-col gap-1 rounded-card border border-outline-variant p-3">
                    <label className="flex items-center gap-3">
                      <input
                        type="checkbox"
                        checked={checked}
                        disabled={invited || (!checked && atLimit)}
                        onChange={() => {
                          toggle(entry);
                        }}
                      />
                      <span className="flex flex-col">
                        <span className="font-semibold">{entry.name}</span>
                        <span className="text-body-sm text-on-surface-variant">
                          {[entry.governorate?.label_ar, entry.city].filter(Boolean).join(" · ") || "—"}
                        </span>
                      </span>
                      {invited && <Badge>مدعو</Badge>}
                    </label>
                    {reason && (
                      <p className="text-body-sm text-error" role="alert">
                        {entry.name}: {reason}
                      </p>
                    )}
                  </li>
                );
              })}
            </ul>
          )}

          {atLimit && <Notice tone="info">وصلت إلى {PICK_LIMIT} مصنعاً في هذه الدعوة.</Notice>}
          {error && <Notice tone="error">{error}</Notice>}
          <div className="flex flex-wrap justify-end gap-3">
            <Button
              variant="secondary"
              disabled={pending}
              onClick={() => {
                onOpenChange(false);
              }}
            >
              إلغاء
            </Button>
            <Button
              loading={pending}
              disabled={selected.length === 0}
              onClick={() => void submit()}
            >
              دعوة {selected.length > 0 ? `(${String(selected.length)})` : ""}
            </Button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

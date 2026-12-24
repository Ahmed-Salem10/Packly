import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import type { BuyerInvitation, Rfq, Suggestion, SuggestionItem } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { AlertIcon, CheckIcon, CloseIcon, RefreshIcon } from "../../components/icons";
import { OrgLogo } from "../../components/OrgLogo";
import { Badge, Button, Notice } from "../../components/ui";
import {
  SUGGESTION_FIT,
  SUGGESTION_MATERIAL,
  SUGGESTION_MOQ,
  SUGGESTION_PRODUCT_TYPE,
} from "../../features/rfq/labels";
import { suggestionsKey, useFactorySuggestions } from "../../features/rfq/queries";
import { messageFor } from "../../lib/messages";
import { LoadError } from "../factory/common";
import { newKey } from "./common";
import { PICK_LIMIT, refusalReasons } from "./FactoryPickerDialog";

/** The panel's heading, also its region name (`aria-label`, see test/regions.ts). */
export const SUGGESTIONS_TITLE = "مصانع مقترحة";

/** True when the error means "the feature is off" (the route is 404). */
export function suggestionsOff(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404;
}

function FitIcon({ fit }: { fit: SuggestionItem["fit"] }) {
  const Icon = fit === "confirmed" ? CheckIcon : fit === "none" ? CloseIcon : AlertIcon;
  return <Icon size={14} aria-hidden="true" className="shrink-0" />;
}

function itemDetails(item: SuggestionItem): string {
  return [
    item.product_type ? SUGGESTION_PRODUCT_TYPE[item.product_type] : null,
    item.material ? SUGGESTION_MATERIAL[item.material] : null,
    item.moq ? SUGGESTION_MOQ[item.moq] : null,
  ]
    .filter(Boolean)
    .join(" · ");
}

/**
 * Factories the server suggests for an open RFQ (Phase 6A.6). It shows the
 * server's answer as is (order and statuses): no matching happens here.
 * Nothing is sent to a factory until the buyer selects factories and
 * invites them, through the same keyed invite call as the directory picker
 * (at most 20 at once). Hidden when the feature is off (404).
 */
export function SuggestionsPanel({
  orgId,
  rfq,
  onInvited,
  onBrowse,
}: {
  orgId: string;
  rfq: Rfq;
  onInvited: (created: BuyerInvitation[]) => void;
  onBrowse: () => void;
}) {
  const queryClient = useQueryClient();
  const suggestions = useFactorySuggestions(orgId, rfq.id, true);
  const [selected, setSelected] = useState<string[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const key = useRef(newKey());

  if (suggestions.isError && suggestionsOff(suggestions.error)) return null;

  const positions = new Map(rfq.items.map((i) => [i.id, i]));
  const atLimit = selected.length >= PICK_LIMIT;

  const toggle = (id: string) => {
    setError(null);
    setSelected((current) =>
      current.includes(id)
        ? current.filter((s) => s !== id)
        : current.length >= PICK_LIMIT
          ? current
          : [...current, id],
    );
    key.current = newKey(); // a different selection is a different request
  };

  const invite = async () => {
    if (pending || selected.length === 0) return;
    setPending(true);
    setError(null);
    setReasons({});
    try {
      const created = await api.rfqs.invite(orgId, rfq.id, selected, key.current);
      key.current = newKey();
      setSelected([]);
      onInvited(created);
      // Invited factories are no longer suggested.
      await queryClient.invalidateQueries({ queryKey: suggestionsKey(orgId, rfq.id) });
    } catch (e) {
      setError(messageFor(e));
      setReasons(refusalReasons(e));
    } finally {
      setPending(false);
    }
  };

  const busy =
    suggestions.isError &&
    suggestions.error instanceof ApiError &&
    suggestions.error.code === "suggestions_unavailable";

  return (
    <section
      aria-label={SUGGESTIONS_TITLE}
      className="flex flex-col gap-3 rounded-card border border-outline-variant p-4"
    >
      <div className="flex flex-col gap-1">
        <h3 className="text-label font-semibold">
          {SUGGESTIONS_TITLE}
        </h3>
        <p className="text-body-sm text-on-surface-variant">
          مصانع مُدرجة في الدليل قد تغطي بنود طلبك، مرتبة حسب مدى التغطية. لا تُرسل أي دعوة إلا
          باختيارك.
        </p>
      </div>

      {suggestions.isPending ? (
        <p role="status" className="text-body text-on-surface-variant">
          جارٍ تحميل الاقتراحات…
        </p>
      ) : busy ? (
        <Notice
          tone="warning"
          action={
            <Button
              variant="secondary"
              className="h-9"
              loading={suggestions.isFetching}
              onClick={() => void suggestions.refetch()}
            >
              <RefreshIcon size={16} />
              إعادة المحاولة
            </Button>
          }
        >
          {messageFor(suggestions.error)}
        </Notice>
      ) : suggestions.isError ? (
        <LoadError error={suggestions.error} onRetry={() => void suggestions.refetch()} />
      ) : suggestions.data.suggestions.length === 0 ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <p className="text-body text-on-surface-variant">
            لا توجد مصانع مقترحة لهذا الطلب الآن. يمكنك البحث في دليل المصانع.
          </p>
          <Button variant="secondary" onClick={onBrowse}>
            البحث في الدليل
          </Button>
        </div>
      ) : (
        <>
          <ol aria-label="المصانع المقترحة" className="flex flex-col gap-2">
            {suggestions.data.suggestions.map((s: Suggestion) => {
              const id = s.factory.organization_id;
              const checked = selected.includes(id);
              const reason = reasons[id];
              const place = [s.factory.governorate?.label_ar, s.factory.city]
                .filter(Boolean)
                .join(" · ");
              return (
                <li key={id} className="flex flex-col gap-2 rounded-card border border-outline-variant p-3">
                  <label className="grid grid-cols-[auto_1fr] items-center gap-x-3 gap-y-0.5">
                    <input
                      type="checkbox"
                      checked={checked}
                      disabled={!checked && atLimit}
                      onChange={() => {
                        toggle(id);
                      }}
                    />
                    <span className="flex items-center gap-2 font-semibold">
                      <OrgLogo orgId={id} fileId={s.factory.logo_file_id} type="factory" viewerOrgId={orgId} className="size-9 rounded-control" />
                      {s.factory.name}
                    </span>
                    <span className="col-start-2 text-body-sm text-on-surface-variant">
                      {place || "—"} · يغطي {String(s.summary.covered)} من {String(s.summary.rfq_items)}{" "}
                      {s.summary.rfq_items === 1 ? "بند" : "بنود"}
                    </span>
                  </label>
                  <ul aria-label={`مطابقة البنود: ${s.factory.name}`} className="flex flex-col gap-1.5 ps-7">
                    {s.items.map((item) => {
                      const rfqItem = positions.get(item.item_id);
                      const fit = SUGGESTION_FIT[item.fit];
                      const details = itemDetails(item);
                      return (
                        <li key={item.item_id} className="flex flex-wrap items-center gap-2 text-body-sm">
                          <span className="text-on-surface-variant">
                            البند {rfqItem ? String(rfqItem.position) : "—"}
                            {rfqItem ? `: ${rfqItem.name}` : ""}
                          </span>
                          <Badge tone={fit.tone}>
                            <span className="inline-flex items-center gap-1">
                              <FitIcon fit={item.fit} />
                              {fit.label}
                            </span>
                          </Badge>
                          {details && <span className="text-on-surface-variant">{details}</span>}
                        </li>
                      );
                    })}
                  </ul>
                  {reason && (
                    <p className="text-body-sm text-error" role="alert">
                      {s.factory.name}: {reason}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
          {atLimit && <Notice tone="info">وصلت إلى {PICK_LIMIT} مصنعاً في هذه الدعوة.</Notice>}
          {error && <Notice tone="error">{error}</Notice>}
          <div className="flex flex-wrap justify-end gap-3">
            <Button loading={pending} disabled={selected.length === 0} onClick={() => void invite()}>
              دعوة المصانع المختارة {selected.length > 0 ? `(${String(selected.length)})` : ""}
            </Button>
          </div>
        </>
      )}
    </section>
  );
}

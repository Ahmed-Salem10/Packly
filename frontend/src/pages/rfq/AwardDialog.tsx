import { useQueryClient } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import type { Comparison, ComparisonColumn } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { TextAreaField } from "../../components/forms";
import { formatMoney } from "../../features/quotations/money";
import { ordersKey } from "../../features/orders/queries";
import { unitLabel } from "../../features/rfq/labels";
import { rfqKey, rfqsKey } from "../../features/rfq/queries";
import { messageFor } from "../../lib/messages";
import { newKey } from "./common";

/** The award's conflict of interest (PD5-35), not the verification one. */
const AWARD_CONFLICT = "لا يمكن الترسية على مصنع يشترك معك في عضو من أعضاء منشأتك.";

/**
 * A1 (owner only, after close): award one quotation's current revision. The
 * dialog states what becomes irreversible and lists the RFQ items the
 * quotation does not cover, which the order records as excluded (PD5-54).
 * One request per click; the Idempotency-Key is kept for retries of this
 * award and renewed after a definite answer.
 */
export function AwardDialog({
  orgId,
  comparison,
  column,
  onClose,
}: {
  orgId: string;
  comparison: Comparison;
  column: ComparisonColumn | null;
  onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const key = useRef(newKey());
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rfq = comparison.rfq;

  const excluded = column
    ? rfq.items.filter((item) => column.cells.find((c) => c.rfq_item_id === item.id)?.not_quoted)
    : [];

  const close = () => {
    setError(null);
    setNote("");
    onClose();
  };

  const submit = async () => {
    if (!column || pending) return;
    setPending(true);
    setError(null);
    try {
      const result = await api.rfqs.award(
        orgId,
        rfq.id,
        {
          quotation_id: column.quotation_id,
          revision_id: column.revision.id,
          version: rfq.version,
          ...(note.trim() ? { note: note.trim() } : {}),
        },
        key.current,
      );
      key.current = newKey();
      queryClient.setQueryData(rfqKey(orgId, rfq.id), result.rfq);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: rfqKey(orgId, rfq.id) }),
        queryClient.invalidateQueries({ queryKey: [...rfqsKey(orgId), "list"] }),
        queryClient.invalidateQueries({ queryKey: ordersKey(orgId) }),
      ]);
      void navigate(`/o/${orgId}/orders/${result.order_id}`);
    } catch (e) {
      if (e instanceof ApiError) {
        key.current = newKey(); // a definite refusal: a new attempt is a new request
        // The page is stale (a new revision, a close, another award): reload
        // it and keep the dialog's message.
        if (
          [
            "version_mismatch",
            "revision_superseded",
            "award_exists",
            "rfq_not_closed",
            "quotation_not_submitted",
          ].includes(e.code)
        ) {
          await queryClient.invalidateQueries({ queryKey: rfqKey(orgId, rfq.id) });
        }
        setError(e.code === "conflict_of_interest" ? AWARD_CONFLICT : messageFor(e));
      } else {
        setError(messageFor(e)); // network: keep the key, a retry may replay
      }
    } finally {
      setPending(false);
    }
  };

  return (
    <ConfirmDialog
      open={column !== null}
      onOpenChange={(o) => {
        if (!o) close();
      }}
      title="ترسية الطلب"
      description="تُنشئ الترسية أمر شراء بالقيم المعروضة كما هي، ولا يمكن تعديلها بعد ذلك. لا يمكن ترسية الطلب نفسه على عرض آخر ما دامت هذه الترسية قائمة."
      confirmLabel="ترسية وإصدار أمر الشراء"
      tone="primary"
      pending={pending}
      error={error}
      onConfirm={() => void submit()}
    >
      {column && (
        <div className="flex flex-col gap-3 text-body">
          <p>
            المصنع: <strong>{column.factory.name}</strong> — المراجعة {column.revision.revision_no}
          </p>
          <p>
            الإجمالي شامل الضريبة كما ذكرها المصنع: <strong>{formatMoney(column.revision.total)}</strong>
          </p>
          {excluded.length > 0 ? (
            <div className="flex flex-col gap-1">
              <p className="font-semibold">
                هذا العرض لا يغطي {excluded.length} من {rfq.items.length} بنود، ولن تكون ضمن أمر الشراء:
              </p>
              <ul aria-label="بنود غير مشمولة" className="list-inside list-disc">
                {excluded.map((item) => (
                  <li key={item.id}>
                    {item.position}. {item.name} — {item.quantity} {unitLabel(item.unit)}
                  </li>
                ))}
              </ul>
            </div>
          ) : (
            <p>يغطي العرض كل بنود الطلب.</p>
          )}
          <TextAreaField
            label="ملاحظة داخلية (اختيارية)"
            maxLength={500}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
            }}
          />
        </div>
      )}
    </ConfirmDialog>
  );
}

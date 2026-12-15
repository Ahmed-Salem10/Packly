import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Order, OrderAction, OrderReason } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../components/forms";
import { Button, Notice } from "../../components/ui";
import {
  ORDER_ACTION_LABEL,
  ORDER_ACTION_ORDER,
  ORDER_CANCEL_REASONS,
  ORDER_DECLINE_REASONS,
  ownerActionsAt,
} from "../../features/orders/labels";
import { orderKey, ordersKey } from "../../features/orders/queries";
import { OWNER_ONLY_HINT } from "../../features/rfq/labels";
import { rfqsKey } from "../../features/rfq/queries";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "../organizations/OrgLayout";

/** What each confirmation dialog says (workflows section 6). */
const DIALOG: Record<
  OrderAction,
  { description: string; confirm: string; tone: "primary" | "danger" }
> = {
  confirm: {
    description:
      "بتأكيد الأمر تلتزم منشأتك بتنفيذه بالقيم المعروضة كما هي. يُبلَّغ المشتري فوراً.",
    confirm: "تأكيد الأمر",
    tone: "primary",
  },
  decline: {
    description:
      "يرى المشتري سبب الاعتذار وملاحظتك. ينتهي الأمر ويعود طلب التسعير مغلقاً، فيمكن للمشتري الترسية على عرض آخر.",
    confirm: "الاعتذار عن الأمر",
    tone: "danger",
  },
  start: {
    description: "يُبلَّغ المشتري بأن التنفيذ بدأ.",
    confirm: "بدء التنفيذ",
    tone: "primary",
  },
  request_completion: {
    description:
      "يُطلب من المشتري تأكيد اكتمال الأمر. لا تتغير الحالة ولا يكتمل الأمر تلقائياً؛ يمكن الطلب مرة واحدة.",
    confirm: "إرسال الطلب",
    tone: "primary",
  },
  complete: {
    description: "تؤكد منشأتك استلام الأمر واكتماله. لا يمكن التراجع عن ذلك.",
    confirm: "تأكيد الاكتمال",
    tone: "primary",
  },
  cancel: {
    description:
      "الإلغاء قرار من طرف واحد، يُسجَّل في سجل الأمر بسببه وملاحظته ويُبلَّغ الطرف الآخر. يعود طلب التسعير مغلقاً دون إعادة فتحه.",
    confirm: "إلغاء الأمر",
    tone: "danger",
  },
};

/**
 * Step 5.4 (E36–E40, E43): the order's transitions for the caller. The
 * server's `actions` decide what is enabled; owner-only transitions are shown
 * to members disabled with the owner-only hint, never to viewers. One request
 * per click; a conflict reloads the order and explains why.
 */
export function OrderActions({
  orgId,
  order,
}: {
  orgId: string;
  order: Order;
}) {
  const { role } = useOrgDetail();
  const queryClient = useQueryClient();
  const [action, setAction] = useState<OrderAction | null>(null);
  // The dialog stays mounted (focus returns to its button); its texts follow
  // the last action opened.
  const [shownAction, setShownAction] = useState<OrderAction>("confirm");
  const [reason, setReason] = useState<OrderReason | "">("");
  const [note, setNote] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);

  if (role === "viewer") return null;
  const allowed = new Set(order.actions);
  const disabledOwner =
    role === "owner"
      ? []
      : ownerActionsAt(order).filter((a) => !allowed.has(a));
  const shown = ORDER_ACTION_ORDER.filter(
    (a) => allowed.has(a) || disabledOwner.includes(a),
  );
  // No action left (also after a 409 reload: the other side ended the
  // order): keep the outcome or the refusal visible, the dialog is gone.
  if (shown.length === 0) {
    if (done) return <Notice tone="success">{done}</Notice>;
    return error ? <Notice tone="error">{error}</Notice> : null;
  }

  const afterConfirmation =
    order.status === "confirmed" || order.status === "in_progress";
  const needsReason = shownAction === "decline" || shownAction === "cancel";
  const noteRequired =
    (needsReason && reason === "other") ||
    (shownAction === "cancel" && afterConfirmation);
  const reasons =
    shownAction === "decline" ? ORDER_DECLINE_REASONS : ORDER_CANCEL_REASONS;

  const open = (a: OrderAction) => {
    setError(null);
    setDone(null);
    setReason("");
    setNote("");
    setShownAction(a);
    setAction(a);
  };

  const run = async () => {
    if (pending || action === null) return;
    setPending(true);
    setError(null);
    const trimmed = note.trim();
    try {
      const next = await api.orders.transition(orgId, order.id, action, {
        version: order.version,
        ...(needsReason && reason ? { reason } : {}),
        ...((needsReason || action === "request_completion") && trimmed
          ? { note: trimmed }
          : {}),
      });
      queryClient.setQueryData(orderKey(orgId, order.id), next);
      await queryClient.invalidateQueries({
        queryKey: [...ordersKey(orgId), "list"],
      });
      if (order.role === "buyer")
        await queryClient.invalidateQueries({ queryKey: rfqsKey(orgId) });
      setDone(`تم: ${ORDER_ACTION_LABEL[action]}.`);
      setAction(null);
    } catch (e) {
      if (e instanceof ApiError && e.status === 409)
        await queryClient.invalidateQueries({
          queryKey: orderKey(orgId, order.id),
        });
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  return (
    <div className="flex flex-col gap-3">
      <div
        className="flex flex-wrap gap-3"
        role="group"
        aria-label="إجراءات أمر الشراء"
      >
        {shown.map((a) => {
          const enabled = allowed.has(a);
          return (
            <Button
              key={a}
              variant={
                a === "cancel" || a === "decline"
                  ? "danger"
                  : a === "request_completion"
                    ? "secondary"
                    : "primary"
              }
              disabled={!enabled}
              aria-describedby={enabled ? undefined : "order-owner-hint"}
              onClick={() => {
                open(a);
              }}
            >
              {ORDER_ACTION_LABEL[a]}
            </Button>
          );
        })}
        {disabledOwner.length > 0 && (
          <p
            id="order-owner-hint"
            className="w-full text-body-sm text-on-surface-variant"
          >
            {OWNER_ONLY_HINT}
          </p>
        )}
      </div>
      {done && <Notice tone="success">{done}</Notice>}
      {error && action === null && <Notice tone="error">{error}</Notice>}
      <ConfirmDialog
        open={action !== null}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title={ORDER_ACTION_LABEL[shownAction]}
        description={DIALOG[shownAction].description}
        confirmLabel={DIALOG[shownAction].confirm}
        cancelLabel="رجوع"
        tone={DIALOG[shownAction].tone}
        pending={pending}
        error={error}
        confirmDisabled={
          (needsReason && !reason) || (noteRequired && !note.trim())
        }
        onConfirm={() => void run()}
      >
        {(needsReason || shownAction === "request_completion") && (
          <div className="flex flex-col gap-3">
            {needsReason && (
              <SelectField
                label="السبب"
                value={reason}
                onChange={(e) => {
                  setReason(e.target.value as OrderReason | "");
                }}
              >
                <option value="">اختر السبب</option>
                {reasons.map((r) => (
                  <option key={r.value} value={r.value}>
                    {r.label}
                  </option>
                ))}
              </SelectField>
            )}
            <TextAreaField
              label={noteRequired ? "ملاحظة (مطلوبة)" : "ملاحظة (اختيارية)"}
              maxLength={1000}
              value={note}
              onChange={(e) => {
                setNote(e.target.value);
              }}
            />
          </div>
        )}
      </ConfirmDialog>
    </div>
  );
}

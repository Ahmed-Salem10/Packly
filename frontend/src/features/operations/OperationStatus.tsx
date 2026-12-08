import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { Operation } from "../../api/http";
import { api } from "../../api/http";
import { Button, Notice } from "../../components/ui";
import { messageFor, messageForCode } from "../../lib/messages";
import { operationKey, useOperation } from "./useOperation";

const STATUS_LABEL: Record<Operation["status"], string> = {
  queued: "في الانتظار",
  running: "قيد التنفيذ",
  succeeded: "اكتملت",
  failed: "تعذّر إكمالها",
  cancelled: "أُلغيت",
};

/** Arabic text for a classified failure code; never the raw code. */
export function failureText(code: string | null | undefined): string {
  const known = code ? messageForCode(code) : undefined;
  if (known) return known;
  if (code === "timeout") return "استغرقت العملية وقتاً أطول من المسموح.";
  if (code?.startsWith("provider_")) return "تعذّر الوصول إلى خدمة خارجية. حاول مرة أخرى لاحقاً.";
  return "تعذّر إكمال العملية. حاول مرة أخرى لاحقاً.";
}

export function OperationStatusView({
  operation,
  onCancel,
  cancelling = false,
}: {
  operation: Operation;
  onCancel?: () => void;
  cancelling?: boolean;
}) {
  const { status, progress } = operation;
  const total = progress?.total ?? null;
  const done = progress?.done ?? null;
  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <p className="text-label font-semibold">
        الحالة: {STATUS_LABEL[status]}
        {operation.cancel_requested && status === "running" ? " (جارٍ الإلغاء)" : ""}
      </p>
      {status === "running" && total !== null && done !== null && total > 0 && (
        <div
          role="progressbar"
          aria-label="تقدّم العملية"
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={Math.min(done, total)}
          className="h-2 w-full overflow-hidden rounded-full bg-surface-low"
        >
          <div className="h-full bg-primary" style={{ width: `${Math.round((Math.min(done, total) / total) * 100)}%` }} />
        </div>
      )}
      {status === "failed" && <Notice tone="error">{failureText(operation.error_code)}</Notice>}
      {operation.cancellable && onCancel && (
        <Button variant="secondary" className="h-9 self-start" loading={cancelling} onClick={onCancel}>
          إلغاء العملية
        </Button>
      )}
    </div>
  );
}

/** Live status of an operation with a cancel action where the server allows it. */
export function OperationStatus({ id }: { id: string }) {
  const operation = useOperation(id);
  const queryClient = useQueryClient();
  const [cancelling, setCancelling] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (operation.isPending) return <p className="text-body text-on-surface-variant">جارٍ التحميل…</p>;
  if (operation.isError) return <Notice tone="error">{messageFor(operation.error)}</Notice>;

  const cancel = async () => {
    setCancelling(true);
    setError(null);
    try {
      queryClient.setQueryData(operationKey(id), await api.operations.cancel(id));
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setCancelling(false);
      await queryClient.invalidateQueries({ queryKey: operationKey(id) });
    }
  };

  return (
    <div className="flex flex-col gap-3">
      {error && <Notice tone="error">{error}</Notice>}
      <OperationStatusView operation={operation.data} onCancel={() => void cancel()} cancelling={cancelling} />
    </div>
  );
}

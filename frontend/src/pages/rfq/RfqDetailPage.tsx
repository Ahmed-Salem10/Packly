import { useQueryClient } from "@tanstack/react-query";
import { Suspense, lazy, useRef, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import type { Rfq, RfqCancelReason } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { DateField, TimeField, cairoToday } from "../../components/DateField";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../components/forms";
import { Button, buttonClass, Notice, Spinner } from "../../components/ui";
import {
  cairoInputs,
  cairoWallToInstant,
  formatCairo,
  remaining,
  toCairoIso,
} from "../../features/cairoTime";
import { saveBlob } from "../../features/files/ProtectedImage";
import { CANCEL_REASONS, OWNER_ONLY_HINT } from "../../features/rfq/labels";
import { rfqKey, rfqsKey, useRfq } from "../../features/rfq/queries";
import { messageFor } from "../../lib/messages";
import { LoadError, LoadingCard, PageTitle } from "../factory/common";
import { useOrgDetail } from "../organizations/OrgLayout";
import { Modal } from "../tools/Modal";
import { BuyerOnly, newKey, RfqStatusBadge } from "./common";
import { InvitationsSection } from "./InvitationsSection";
import { QuotationsSection } from "./QuotationsSection";
import { RfqBody } from "./RfqBody";

// The drawing code loads only when the buyer opens the design.
const VersionView = lazy(async () => ({ default: (await import("../tools/VersionView")).VersionView }));

/** `/o/:orgId/rfqs/:rfqId`: the RFQ and its lifecycle actions (R2–R11). */
export function RfqDetailPage() {
  return (
    <BuyerOnly>
      <Detail />
    </BuyerOnly>
  );
}

type Action = "publish" | "close" | "cancel" | "extend" | "delete" | null;

function Detail() {
  const { rfqId = "" } = useParams();
  const { organization } = useOrgDetail();
  const rfq = useRfq(organization.id, rfqId);
  if (rfq.isPending) return <LoadingCard label="جارٍ تحميل طلب التسعير" />;
  if (rfq.isError)
    return <LoadError error={rfq.error} onRetry={() => void rfq.refetch()} />;
  return <RfqView orgId={organization.id} rfq={rfq.data} />;
}

function RfqView({ orgId, rfq }: { orgId: string; rfq: Rfq }) {
  const { role } = useOrgDetail();
  const navigate = useNavigate();
  // Just sent: choosing the factories is what comes next.
  const { state } = useLocation() as { state: unknown };
  const justSent = typeof state === "object" && state !== null && "invite" in state;
  const queryClient = useQueryClient();
  const [action, setAction] = useState<Action>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reason, setReason] = useState<RfqCancelReason>("requirements_changed");
  const [note, setNote] = useState("");
  const [version, setVersion] = useState<string | null>(null);
  const current = cairoInputs(rfq.quote_deadline);
  const [deadline, setDeadline] = useState(current);
  const duplicateKey = useRef(newKey());

  const isOwner = role === "owner";
  const canWrite = role !== "viewer";
  const status = rfq.effective_status;

  const open = (next: Action) => {
    setError(null);
    setAction(next);
  };
  const run = async (
    fn: () => Promise<Rfq | undefined>,
    after?: (r: Rfq | undefined) => void,
  ) => {
    if (pending) return; // one request per click
    setPending(true);
    setError(null);
    try {
      const result = await fn();
      if (result) queryClient.setQueryData(rfqKey(orgId, result.id), result);
      await queryClient.invalidateQueries({
        queryKey: [...rfqsKey(orgId), "list"],
      });
      setAction(null);
      after?.(result);
    } catch (e) {
      if (e instanceof ApiError && e.code === "version_mismatch") {
        await queryClient.invalidateQueries({
          queryKey: rfqKey(orgId, rfq.id),
        });
      }
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  const ownerButton = (
    label: string,
    next: Action,
    tone: "primary" | "danger" | "secondary" = "secondary",
  ) =>
    isOwner ? (
      <Button
        variant={tone}
        onClick={() => {
          open(next);
        }}
      >
        {label}
      </Button>
    ) : canWrite ? (
      <span className="flex flex-col gap-1">
        <Button variant={tone} disabled aria-describedby="owner-only-hint">
          {label}
        </Button>
      </span>
    ) : null;

  const extendInstant = deadline.date
    ? cairoWallToInstant(deadline.date, deadline.time)
    : null;

  return (
    <div className="flex flex-col gap-6">
      <PageTitle
        title={rfq.title}
        description={`طلب تسعير رقم ${String(rfq.number)}`}
        action={<RfqStatusBadge status={status} />}
      />
      {status === "published" && rfq.quote_deadline && (
        <Notice tone="info">
          آخر موعد للعروض: {formatCairo(rfq.quote_deadline)} —{" "}
          {remaining(rfq.quote_deadline, rfq.server_time)}. تتم الترسية بعد
          إغلاق الطلب فقط.
        </Notice>
      )}
      {status === "awarded" && rfq.award && (
        <Notice tone="success">
          تمت ترسية الطلب على «{rfq.award.factory_name}».{" "}
          <Link
            to={`/o/${orgId}/orders/${rfq.award.order_id}`}
            className="font-semibold underline underline-offset-4"
          >
            عرض أمر الشراء رقم {rfq.award.order_number}
          </Link>
        </Notice>
      )}
      {status === "closed" && (
        <Notice tone="info">
          أُغلق الطلب ولم يعد يستقبل العروض. قارن العروض واختر عرضاً للترسية. إذا انتهى أمر شراء سابق
          لهذا الطلب دون إتمام، فلا يُعاد فتح الطلب: يمكنك الترسية على عرض مصنع آخر ما زال صالحاً، ويبقى
          الأمر السابق في{" "}
          <Link to={`/o/${orgId}/orders`} className="font-semibold underline underline-offset-4">
            طلبات الشراء
          </Link>
          .
        </Notice>
      )}
      {status === "cancelled" && (
        <Notice tone="warning">
          أُلغي هذا الطلب:{" "}
          {CANCEL_REASONS.find((r) => r.value === rfq.cancel_reason)?.label}
          {rfq.cancel_note ? ` — ${rfq.cancel_note}` : ""}
        </Notice>
      )}

      {canWrite && (
        <div
          className="flex flex-wrap gap-3"
          role="group"
          aria-label="إجراءات الطلب"
        >
          {status === "draft" && (
            <>
              <Link
                to={`/o/${orgId}/rfqs/${rfq.id}/edit`}
                className={buttonClass("secondary")}
              >
                تعديل المسودة
              </Link>
              {ownerButton("نشر الطلب", "publish", "primary")}
              <Button
                variant="danger"
                onClick={() => {
                  open("delete");
                }}
              >
                حذف المسودة
              </Button>
            </>
          )}
          {status === "published" && (
            <>
              <Button
                variant="secondary"
                onClick={() => {
                  setDeadline(current);
                  open("extend");
                }}
              >
                تمديد آخر موعد
              </Button>
              {ownerButton("إغلاق الطلب الآن", "close")}
            </>
          )}
          {(status === "published" || status === "closed") &&
            ownerButton("إلغاء الطلب", "cancel", "danger")}
          {/* Not on a draft: a copy opens as a draft on this same page, so the
              button would stay under the pointer and each press would add one. */}
          {status !== "draft" && (
            <Button
              variant="secondary"
              loading={pending && action === null}
              onClick={() =>
                void run(
                  () => api.rfqs.duplicate(orgId, rfq.id, duplicateKey.current),
                  (copy) => {
                    duplicateKey.current = newKey();
                    if (copy) void navigate(`/o/${orgId}/rfqs/${copy.id}`);
                  },
                )
              }
            >
              نسخ كمسودة جديدة
            </Button>
          )}
          {!isOwner && (
            <p
              id="owner-only-hint"
              className="w-full text-body-sm text-on-surface-variant"
            >
              النشر والإغلاق والإلغاء: {OWNER_ONLY_HINT}
            </p>
          )}
        </div>
      )}
      {error && action === null && <Notice tone="error">{error}</Notice>}

      {version && (
        <Modal open onClose={() => { setVersion(null); }} title="التصميم المرسل" text="النسخة الثابتة كما وصلت مع هذا الطلب.">
          <Suspense fallback={<Spinner label="جارٍ تحميل النسخة" />}>
            <VersionView orgId={orgId} versionId={version} />
          </Suspense>
        </Modal>
      )}
      <RfqBody
        rfq={rfq}
        onOpenDesign={setVersion}
        onDownload={(fileId, filename) =>
          void api.rfqs
            .attachment(orgId, rfq.id, fileId)
            .then((blob) => {
              saveBlob(blob, filename);
            })
            .catch((e: unknown) => {
              setError(messageFor(e));
            })
        }
      />
      {status !== "draft" && (
        <InvitationsSection
          orgId={orgId}
          rfq={rfq}
          canWrite={canWrite}
          invite={justSent}
          onInviteSeen={() => {
            // Not again after a reload.
            if (justSent) void navigate(".", { replace: true, state: null });
          }}
        />
      )}
      {status !== "draft" && <QuotationsSection orgId={orgId} rfq={rfq} />}

      <ConfirmDialog
        open={action === "publish"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="نشر طلب التسعير"
        description="بعد النشر لا يمكن تعديل المواصفات؛ يمكن فقط تمديد آخر موعد. سيُطلب من المصانع التي تدعوها تقديم عروضها قبل الموعد."
        confirmLabel="نشر"
        tone="primary"
        pending={pending}
        error={error}
        onConfirm={() =>
          void run(() => api.rfqs.publish(orgId, rfq.id, rfq.version))
        }
      />
      <ConfirmDialog
        open={action === "close"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="إغلاق الطلب الآن"
        description="يتوقف استلام العروض وتعديلها فوراً، وتصبح الترسية ممكنة."
        confirmLabel="إغلاق"
        tone="primary"
        pending={pending}
        error={error}
        onConfirm={() =>
          void run(() => api.rfqs.close(orgId, rfq.id, rfq.version))
        }
      />
      <ConfirmDialog
        open={action === "delete"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="حذف المسودة"
        description="تُحذف المسودة وبنودها نهائياً. الملفات المرفوعة تبقى في ملفات المنشأة."
        confirmLabel="حذف"
        pending={pending}
        error={error}
        onConfirm={() =>
          void run(
            () => api.rfqs.remove(orgId, rfq.id, rfq.version),
            () => void navigate(`/o/${orgId}/rfqs`),
          )
        }
      />
      <ConfirmDialog
        open={action === "cancel"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="إلغاء طلب التسعير"
        description="يُبلَّغ المدعوون بالإلغاء، ولا يمكن ترسية الطلب أو إعادة فتحه بعد ذلك."
        confirmLabel="إلغاء الطلب"
        cancelLabel="رجوع"
        pending={pending}
        error={error}
        confirmDisabled={reason === "other" && !note.trim()}
        onConfirm={() =>
          void run(() =>
            api.rfqs.cancel(
              orgId,
              rfq.id,
              rfq.version,
              reason,
              note.trim() || null,
            ),
          )
        }
      >
        <div className="flex flex-col gap-3">
          <SelectField
            label="السبب"
            value={reason}
            onChange={(e) => {
              setReason(e.target.value as RfqCancelReason);
            }}
          >
            {CANCEL_REASONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </SelectField>
          <TextAreaField
            label={reason === "other" ? "ملاحظة (مطلوبة)" : "ملاحظة (اختيارية)"}
            maxLength={500}
            value={note}
            onChange={(e) => {
              setNote(e.target.value);
            }}
          />
        </div>
      </ConfirmDialog>
      <ConfirmDialog
        open={action === "extend"}
        onOpenChange={(o) => {
          if (!o) setAction(null);
        }}
        title="تمديد آخر موعد"
        description="الموعد الجديد يجب أن يكون بعد الموعد الحالي، وخلال 60 يوماً. يُبلَّغ المدعوون بالتمديد."
        confirmLabel="تمديد"
        tone="primary"
        pending={pending}
        error={
          error ??
          (deadline.date && !extendInstant
            ? "هذا الوقت غير موجود في توقيت القاهرة. اختر وقتاً آخر."
            : null)
        }
        confirmDisabled={!extendInstant}
        onConfirm={() => {
          if (extendInstant)
            void run(() =>
              api.rfqs.extend(
                orgId,
                rfq.id,
                rfq.version,
                toCairoIso(extendInstant),
              ),
            );
        }}
      >
        <div className="flex gap-2">
          <DateField
            label="التاريخ (القاهرة)"
            className="flex-1"
            min={cairoToday()}
            value={deadline.date}
            onChange={(date) => {
              setDeadline({ ...deadline, date });
            }}
          />
          <TimeField
            label="الوقت (القاهرة)"
            className="w-36"
            value={deadline.time}
            onChange={(time) => {
              setDeadline({ ...deadline, time });
            }}
          />
        </div>
      </ConfirmDialog>
    </div>
  );
}

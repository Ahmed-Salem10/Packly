import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FactoryProfile } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { Badge, Button, Card, Notice } from "../../components/ui";
import { profileKey } from "../../features/factory/queries";
import { OWNER_ONLY_HINT } from "../../features/rfq/labels";
import { messageFor } from "../../lib/messages";

/**
 * The buyers' factory directory (Step 5.2, E42): every factory is in it from
 * the start, verified or not; only the owner hides it or shows it again.
 * Hiding blocks new invitations only. Invitations need verification.
 */
export function ListingCard({
  orgId,
  profile,
  isOwner,
  verified,
}: {
  orgId: string;
  profile: FactoryProfile;
  isOwner: boolean;
  verified: boolean;
}) {
  const queryClient = useQueryClient();
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const listed = profile.rfq_listing;

  const toggle = async () => {
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      const result = await api.rfqInvitations.setListing(orgId, !listed, profile.version);
      queryClient.setQueryData<FactoryProfile>(profileKey(orgId), (p) =>
        p ? { ...p, rfq_listing: result.listed, version: result.version } : p,
      );
    } catch (e) {
      if (e instanceof ApiError && e.code === "version_mismatch")
        await queryClient.invalidateQueries({ queryKey: profileKey(orgId) });
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };

  return (
    <Card className="flex flex-col gap-3 p-5">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="text-title font-semibold">الظهور في دليل المصانع</h2>
        <Badge tone={listed ? "success" : "neutral"}>{listed ? "مُدرج" : "غير مُدرج"}</Badge>
      </div>
      <p className="text-body text-on-surface-variant">
        لمصنعك صفحة تظهر للمشترين تلقائياً: الاسم واللوجو والمحافظة والمدينة والوصف والمنتجات وصور
        المعرض، دون رقم الهاتف والعنوان. إلغاء الإدراج يخفيها عنهم ويمنع الدعوات الجديدة فقط.
      </p>
      {!verified && <Notice tone="info">يظهر مصنعك للمشترين بعلامة «غير موثق». يمكنهم دعوته لطلبات التسعير بعد توثيقه.</Notice>}
      {isOwner ? (
        <Button
          variant={listed ? "secondary" : "primary"}
          className="self-start"
          loading={pending}
          onClick={() => void toggle()}
        >
          {listed ? "إلغاء الإدراج" : "إدراج المصنع في الدليل"}
        </Button>
      ) : (
        <p className="text-body-sm text-on-surface-variant">تغيير الإدراج: {OWNER_ONLY_HINT}</p>
      )}
      {error && <Notice tone="error">{error}</Notice>}
    </Card>
  );
}

import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";
import type { UnmappedItem } from "../../../api/http";
import { api } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { SelectField } from "../../../components/forms";
import { formatDate } from "../../../components/StatusTimeline";
import { Button, Card, Notice } from "../../../components/ui";
import { LIST_LABEL, VOCABULARY_KEY } from "../../../features/vocabulary/queries";
import { messageFor } from "../../../lib/messages";
import { LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { StaffOnly } from "../StaffOnly";
import { staffListKey } from "./AdminVocabularyPage";

const UNMAPPED_KEY = ["admin", "vocabulary", "unmapped"] as const;

/** `/admin/vocabulary/unmapped` (R-MIG): legacy free text that matched no value. */
export function AdminUnmappedPage() {
  return (
    <StaffOnly>
      <Unmapped />
    </StaffOnly>
  );
}

function Unmapped() {
  const me = useCachedMe();
  const canWrite = me?.staff?.role === "owner";
  const page = useInfiniteQuery({
    queryKey: UNMAPPED_KEY,
    queryFn: ({ pageParam }) => api.staffVocabulary.unmapped(pageParam),
    initialPageParam: null as string | null,
    getNextPageParam: (last) => last.next_cursor ?? null,
  });
  return (
    <div className="flex max-w-4xl flex-col gap-6">
      <PageTitle
        title="قيم قديمة غير مربوطة"
        description="نصوص من النظام السابق لم تطابق أي قيمة في القوائم. اربط كل نص بالقيمة المناسبة."
        action={
          <Link to="/admin/vocabulary" className="text-label font-semibold text-primary hover:underline">
            القوائم المرجعية
          </Link>
        }
      />
      {!canWrite && <Notice tone="info">الربط متاح لمالكي فريق Packly فقط.</Notice>}
      {page.isPending ? (
        <LoadingCard label="جارٍ تحميل القيم" />
      ) : page.isError ? (
        <LoadError error={page.error} onRetry={() => void page.refetch()} />
      ) : page.data.pages.every((p) => p.items.length === 0) ? (
        <Card className="p-6 text-center">
          <p className="text-body text-on-surface-variant">لا توجد قيم قديمة بانتظار الربط.</p>
        </Card>
      ) : (
        <>
          <ul className="flex flex-col gap-3" aria-label="القيم غير المربوطة">
            {page.data.pages.flatMap((p) => p.items).map((item) => (
              <li key={item.id}>
                <Row item={item} canWrite={canWrite} />
              </li>
            ))}
          </ul>
          {page.hasNextPage && (
            <Button variant="secondary" className="self-start" loading={page.isFetchingNextPage} onClick={() => void page.fetchNextPage()}>
              عرض المزيد
            </Button>
          )}
        </>
      )}
    </div>
  );
}

function Row({ item, canWrite }: { item: UnmappedItem; canWrite: boolean }) {
  const queryClient = useQueryClient();
  const list = item.list;
  const values = useQuery({
    queryKey: staffListKey(list ?? "none"),
    queryFn: () => api.staffVocabulary.list(list ?? ""),
    enabled: canWrite && list !== null,
  });
  const [choice, setChoice] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const map = async () => {
    setPending(true);
    setError(null);
    try {
      await api.staffVocabulary.map(item.id, choice);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: UNMAPPED_KEY }),
        queryClient.invalidateQueries({ queryKey: VOCABULARY_KEY }),
      ]);
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="flex flex-col gap-3 p-4">
      <div className="flex flex-col gap-0.5">
        <span className="text-label font-bold break-words">«{item.original_text}»</span>
        <span className="text-label-sm text-on-surface-variant">
          {list ? (LIST_LABEL[list] ?? list) : "قائمة غير محددة"} · {item.source_table}.{item.source_column} · نُقل في {formatDate(item.migrated_at)}
        </span>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {canWrite && list !== null && (
        <div className="flex flex-wrap items-end gap-2">
          <SelectField
            label={`القيمة المطابقة لـ «${item.original_text}»`}
            className="min-w-56"
            value={choice}
            onChange={(e) => {
              setChoice(e.currentTarget.value);
            }}
          >
            <option value="">اختر</option>
            {(values.data?.items ?? [])
              .filter((v) => v.active)
              .map((v) => (
                <option key={v.id} value={v.id}>
                  {v.label_ar}
                </option>
              ))}
          </SelectField>
          <Button className="h-11" loading={pending} disabled={choice === ""} onClick={() => void map()}>
            ربط
          </Button>
        </div>
      )}
    </Card>
  );
}

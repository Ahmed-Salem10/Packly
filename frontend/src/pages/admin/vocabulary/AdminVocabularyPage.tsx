import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useState } from "react";
import { Link } from "react-router";
import type { AdminVocabularyItem } from "../../../api/http";
import { api } from "../../../api/http";
import { useCachedMe } from "../../../app/useMe";
import { SelectField } from "../../../components/forms";
import { Badge, Button, Card, Notice, TextField } from "../../../components/ui";
import { EDITABLE_LISTS, LIST_LABEL, VOCABULARY_KEY } from "../../../features/vocabulary/queries";
import { messageFor } from "../../../lib/messages";
import { isStale, LoadError, LoadingCard, PageTitle } from "../../factory/common";
import { StaffOnly } from "../StaffOnly";

export const staffListKey = (list: string) => ["admin", "vocabulary", list] as const;

/** `/admin/vocabulary` (requirements 7): add, rename, reorder, deactivate. No deletion. */
export function AdminVocabularyPage() {
  return (
    <StaffOnly>
      <Vocabulary />
    </StaffOnly>
  );
}

function Vocabulary() {
  const me = useCachedMe();
  const [list, setList] = useState<string>(EDITABLE_LISTS[0]);
  const canWrite = me?.staff?.role === "owner";
  return (
    <div className="flex max-w-5xl flex-col gap-6">
      <PageTitle
        title="القوائم المرجعية"
        description="القيم التي تختار منها المصانع. لا تُحذف القيم؛ القيمة الموقوفة تبقى على المنتجات الحالية."
        action={
          <Link to="/admin/vocabulary/unmapped" className="text-label font-semibold text-primary hover:underline">
            قيم قديمة غير مربوطة
          </Link>
        }
      />
      {!canWrite && <Notice tone="info">تعديل القوائم متاح لمالكي فريق Packly فقط.</Notice>}
      <Card className="p-5">
        <SelectField
          label="القائمة"
          value={list}
          onChange={(e) => {
            setList(e.currentTarget.value);
          }}
        >
          {[...EDITABLE_LISTS, "governorate"].map((l) => (
            <option key={l} value={l}>
              {LIST_LABEL[l] ?? l}
              {l === "governorate" ? " (للعرض فقط)" : ""}
            </option>
          ))}
        </SelectField>
      </Card>
      <ListEditor key={list} list={list} canWrite={canWrite && list !== "governorate"} />
    </div>
  );
}

function ListEditor({ list, canWrite }: { list: string; canWrite: boolean }) {
  const values = useQuery({ queryKey: staffListKey(list), queryFn: () => api.staffVocabulary.list(list) });
  const packaging = useQuery({
    queryKey: staffListKey("packaging_type"),
    queryFn: () => api.staffVocabulary.list("packaging_type"),
    enabled: list === "product_type",
  });
  if (values.isPending) return <LoadingCard label="جارٍ تحميل القيم" />;
  if (values.isError) return <LoadError error={values.error} onRetry={() => void values.refetch()} />;
  return (
    <div className="flex flex-col gap-4">
      {canWrite && (
        <AddValue
          list={list}
          parents={list === "product_type" ? (packaging.data?.items ?? []) : null}
          nextSort={Math.min(32767, Math.max(0, ...values.data.items.map((i) => i.sort_order)) + 10)}
        />
      )}
      {values.data.items.length === 0 ? (
        <Card className="p-6 text-center">
          <p className="text-body text-on-surface-variant">لا توجد قيم في هذه القائمة بعد.</p>
        </Card>
      ) : (
        <ul className="flex flex-col gap-2" aria-label={LIST_LABEL[list] ?? list}>
          {values.data.items.map((item) => (
            <li key={item.id}>
              <ValueRow list={list} item={item} canWrite={canWrite} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function useRefresh(list: string) {
  const queryClient = useQueryClient();
  return async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: staffListKey(list) }),
      queryClient.invalidateQueries({ queryKey: VOCABULARY_KEY }),
    ]);
  };
}

/** New values go to the end of the list; staff reorder them afterwards. */
function AddValue({ list, parents, nextSort }: { list: string; parents: AdminVocabularyItem[] | null; nextSort: number }) {
  const refresh = useRefresh(list);
  const [code, setCode] = useState("");
  const [labelAr, setLabelAr] = useState("");
  const [labelEn, setLabelEn] = useState("");
  const [parent, setParent] = useState("");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<{ tone: "error" | "success"; text: string } | null>(null);
  const submit = async (e: SyntheticEvent) => {
    e.preventDefault();
    if (!/^[a-z][a-z0-9_]{1,39}$/.test(code) || labelAr.trim() === "") {
      setResult({ tone: "error", text: "اكتب رمزاً بالإنجليزية الصغيرة (حروف وأرقام وشرطة سفلية) واسماً عربياً." });
      return;
    }
    setPending(true);
    setResult(null);
    try {
      await api.staffVocabulary.create(list, {
        code,
        label_ar: labelAr.trim(),
        label_en: labelEn.trim() === "" ? null : labelEn.trim(),
        parent_code: parents ? parent || null : null,
        sort_order: nextSort,
      });
      setCode("");
      setLabelAr("");
      setLabelEn("");
      setResult({ tone: "success", text: "أُضيفت القيمة." });
      await refresh();
    } catch (err) {
      setResult({ tone: "error", text: messageFor(err) });
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="p-5">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-4" aria-label="إضافة قيمة">
        <h2 className="text-title font-bold">إضافة قيمة</h2>
        {result && <Notice tone={result.tone}>{result.text}</Notice>}
        <fieldset disabled={pending} className="grid gap-4 sm:grid-cols-2">
          <legend className="sr-only">القيمة الجديدة</legend>
          <TextField
            label="الرمز (ثابت لا يتغير)"
            dir="ltr"
            maxLength={40}
            value={code}
            hint="مثل: corrugated_box"
            onChange={(e) => {
              setCode(e.currentTarget.value);
            }}
          />
          <TextField
            label="الاسم بالعربية"
            maxLength={80}
            value={labelAr}
            onChange={(e) => {
              setLabelAr(e.currentTarget.value);
            }}
          />
          <TextField
            label="الاسم بالإنجليزية (اختياري)"
            dir="ltr"
            maxLength={80}
            value={labelEn}
            onChange={(e) => {
              setLabelEn(e.currentTarget.value);
            }}
          />
          {parents && (
            <SelectField
              label="نوع التغليف الذي يتبعه"
              value={parent}
              onChange={(e) => {
                setParent(e.currentTarget.value);
              }}
            >
              <option value="">اختر</option>
              {parents
                .filter((p) => p.active)
                .map((p) => (
                  <option key={p.code} value={p.code}>
                    {p.label_ar}
                  </option>
                ))}
            </SelectField>
          )}
        </fieldset>
        <div>
          <Button type="submit" loading={pending}>
            إضافة
          </Button>
        </div>
      </form>
    </Card>
  );
}

function ValueRow({ list, item, canWrite }: { list: string; item: AdminVocabularyItem; canWrite: boolean }) {
  const refresh = useRefresh(list);
  const [editing, setEditing] = useState(false);
  const [labelAr, setLabelAr] = useState(item.label_ar);
  const [labelEn, setLabelEn] = useState(item.label_en ?? "");
  const [sort, setSort] = useState(String(item.sort_order));
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const update = async (body: { active?: boolean; label_ar?: string; label_en?: string | null; sort_order?: number }) => {
    setPending(true);
    setError(null);
    try {
      await api.staffVocabulary.update(list, item.id, { version: item.version, ...body });
      setEditing(false);
      await refresh();
    } catch (e) {
      setError(messageFor(e));
      if (isStale(e)) await refresh();
    } finally {
      setPending(false);
    }
  };
  return (
    <Card className="flex flex-col gap-3 p-4">
      {error && <Notice tone="error">{error}</Notice>}
      {editing ? (
        <form
          noValidate
          className="grid gap-3 sm:grid-cols-4 sm:items-end"
          aria-label={`تعديل ${item.label_ar}`}
          onSubmit={(e) => {
            e.preventDefault();
            void update({ label_ar: labelAr.trim(), label_en: labelEn.trim() === "" ? null : labelEn.trim(), sort_order: Number(sort) || 0 });
          }}
        >
          <TextField
            label="الاسم بالعربية"
            value={labelAr}
            maxLength={80}
            onChange={(e) => {
              setLabelAr(e.currentTarget.value);
            }}
          />
          <TextField
            label="الاسم بالإنجليزية"
            dir="ltr"
            value={labelEn}
            maxLength={80}
            onChange={(e) => {
              setLabelEn(e.currentTarget.value);
            }}
          />
          <TextField
            label="الترتيب"
            inputMode="numeric"
            dir="ltr"
            value={sort}
            onChange={(e) => {
              setSort(e.currentTarget.value);
            }}
          />
          <div className="flex gap-2">
            <Button type="submit" loading={pending} className="h-11">
              حفظ
            </Button>
            <Button
              variant="secondary"
              disabled={pending}
              onClick={() => {
                setEditing(false);
              }}
            >
              إلغاء
            </Button>
          </div>
        </form>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex min-w-0 flex-col gap-0.5">
            <span className="text-label font-bold break-words">
              {item.label_ar}
              {item.label_en && <span className="ms-2 font-normal text-on-surface-variant" dir="ltr">{item.label_en}</span>}
            </span>
            <span className="text-label-sm text-on-surface-variant" dir="ltr">
              {item.code}
              {item.parent_code ? ` ← ${item.parent_code}` : ""} · #{item.sort_order}
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={item.active ? "success" : "neutral"}>{item.active ? "متاحة" : "موقوفة"}</Badge>
            {canWrite && (
              <>
                <Button
                  variant="secondary"
                  className="h-9"
                  onClick={() => {
                    setEditing(true);
                  }}
                >
                  تعديل<span className="sr-only">: {item.label_ar}</span>
                </Button>
                <Button variant={item.active ? "danger" : "secondary"} className="h-9" loading={pending} onClick={() => void update({ active: !item.active })}>
                  {item.active ? "إيقاف" : "إعادة تفعيل"}
                  <span className="sr-only">: {item.label_ar}</span>
                </Button>
              </>
            )}
          </div>
        </div>
      )}
    </Card>
  );
}

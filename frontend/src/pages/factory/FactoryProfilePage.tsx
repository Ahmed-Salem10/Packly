import { useQueryClient } from "@tanstack/react-query";
import type { SyntheticEvent } from "react";
import { useState } from "react";
import type { FactoryProfile, FactoryProfileWrite } from "../../api/http";
import { api, ApiError } from "../../api/http";
import { ChipSelect } from "../../components/ChipSelect";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { SelectField, TextAreaField } from "../../components/forms";
import { Button, Card, Notice, TextField } from "../../components/ui";
import { KIND_LABEL, WORKFORCE_LABEL } from "../../features/factory/labels";
import { factoryKey, profileKey, useFactoryProfile } from "../../features/factory/queries";
import { useVerification } from "../../features/verification/queries";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { messageFor } from "../../lib/messages";
import { useOrgDetail } from "../organizations/OrgLayout";
import { FactoryOnly, isStale, LoadError, LoadingCard, PageTitle } from "./common";
import { ListingCard } from "./ListingCard";

/** Locked while a request is open; a re-review on a verified factory (PD-3, PD-7). */
export const LOCKED_FIELDS = ["name", "kind", "governorate", "address", "city"] as const;
type Locked = (typeof LOCKED_FIELDS)[number];

interface Form {
  name: string;
  kind: "factory" | "distributor";
  governorate: string;
  wa_phone: string;
  city: string;
  address: string;
  description: string;
  established_year: string;
  workforce_band: string;
  coverage_all: boolean;
  coverage: string[];
  services: string[];
}

function toForm(p: FactoryProfile | null): Form {
  return {
    name: p?.name ?? "",
    kind: p?.kind ?? "factory",
    governorate: p?.governorate?.code ?? "",
    wa_phone: p?.wa_phone ?? "",
    city: p?.city ?? "",
    address: p?.address ?? "",
    description: p?.description ?? "",
    established_year: p?.established_year ? String(p.established_year) : "",
    workforce_band: p?.workforce_band ?? "",
    coverage_all: p?.coverage_all ?? false,
    coverage: p?.coverage.map((c) => c.code) ?? [],
    services: p?.services.map((s) => s.code) ?? [],
  };
}

const orNull = (v: string) => (v.trim() === "" ? null : v.trim());

export function toWrite(f: Form, version: number | null): FactoryProfileWrite {
  return {
    version,
    name: f.name.trim(),
    kind: f.kind,
    governorate: f.governorate,
    wa_phone: f.wa_phone.trim(),
    city: orNull(f.city),
    address: orNull(f.address),
    description: orNull(f.description),
    established_year: f.established_year ? Number(f.established_year) : null,
    workforce_band: (orNull(f.workforce_band) as FactoryProfileWrite["workforce_band"]) ?? null,
    coverage_all: f.coverage_all,
    coverage: f.coverage_all ? [] : f.coverage,
    services: f.services,
  };
}

export function changedLocked(before: Form, after: Form): Locked[] {
  return LOCKED_FIELDS.filter((k) => before[k].trim() !== after[k].trim());
}

export function FactoryProfilePage() {
  return (
    <FactoryOnly>
      <ProfileScreen />
    </FactoryOnly>
  );
}

function ProfileScreen() {
  const { organization: org, role } = useOrgDetail();
  const profile = useFactoryProfile(org.id);
  const verification = useVerification(org.id);
  const vocabulary = useVocabulary();
  if (profile.isPending || vocabulary.isPending || verification.isPending) return <LoadingCard label="جارٍ تحميل ملف المصنع" lines={6} />;
  const failed = profile.error ?? vocabulary.error ?? verification.error;
  if (failed) {
    return (
      <LoadError
        error={failed}
        onRetry={() => {
          void profile.refetch();
          void vocabulary.refetch();
          void verification.refetch();
        }}
      />
    );
  }
  const data = profile.data ?? null;
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <PageTitle title="ملف المصنع" description="البيانات التي يراها المشترون وفريق Packly." />
      {data && (
        <ListingCard
          orgId={org.id}
          profile={data}
          isOwner={role === "owner"}
          verified={verification.data?.grant != null}
        />
      )}
      <ProfileForm
        key={org.id}
        orgId={org.id}
        profile={data}
        readOnly={role === "viewer"}
        isOwner={role === "owner"}
        locked={verification.data?.open_request != null}
        verified={verification.data?.grant != null}
        governorates={valuesOf(vocabulary.data, "governorate")}
        services={valuesOf(vocabulary.data, "service")}
      />
    </div>
  );
}

function ProfileForm({
  orgId,
  profile,
  readOnly,
  isOwner,
  locked,
  verified,
  governorates,
  services,
}: {
  orgId: string;
  profile: FactoryProfile | null;
  readOnly: boolean;
  isOwner: boolean;
  locked: boolean;
  verified: boolean;
  governorates: { code: string; label_ar: string; active: boolean }[];
  services: { code: string; label_ar: string; active: boolean }[];
}) {
  const queryClient = useQueryClient();
  const initial = toForm(profile);
  const [form, setForm] = useState<Form>(initial);
  const [errors, setErrors] = useState<Partial<Record<keyof Form, string>>>({});
  const [result, setResult] = useState<{ tone: "success" | "error" | "warning"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const set = <K extends keyof Form>(key: K, value: Form[K]) => {
    setForm((f) => ({ ...f, [key]: value }));
  };
  // A member cannot change a locked field of a verified factory (owner only, PD-7).
  const lockedForMe = locked || (verified && !isOwner);
  const lockHint = locked
    ? "مقفل أثناء مراجعة طلب التوثيق."
    : verified && !isOwner
      ? "تعديله في مصنع موثق متاح للمالك فقط."
      : verified
        ? "تعديله يفتح إعادة مراجعة للتوثيق."
        : undefined;

  const validate = (): boolean => {
    const next: typeof errors = {};
    if (!form.name.trim()) next.name = "اكتب اسم المصنع.";
    if (!form.governorate) next.governorate = "اختر المحافظة.";
    if (!/^\+?[0-9 ]{10,16}$/.test(form.wa_phone.trim())) next.wa_phone = "اكتب رقم واتساب صحيحاً، مثل ‎+201012345678.";
    if (form.established_year && !/^(18|19|20)\d\d$/.test(form.established_year)) next.established_year = "سنة غير صحيحة.";
    setErrors(next);
    return Object.keys(next).length === 0;
  };

  const save = async () => {
    setConfirm(false);
    setSaving(true);
    setResult(null);
    try {
      const saved = await api.factory.saveProfile(orgId, toWrite(form, profile?.version ?? null));
      queryClient.setQueryData(profileKey(orgId), saved);
      setForm(toForm(saved));
      await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
      setResult({ tone: "success", text: profile ? "تم حفظ التغييرات." : "تم حفظ البيانات الأساسية." });
    } catch (e) {
      if (isStale(e)) {
        // J2: show what the server has now; the message asks to review and save again.
        const fresh = await api.factory.profile(orgId).catch(() => null);
        if (fresh) {
          queryClient.setQueryData(profileKey(orgId), fresh);
          setForm(toForm(fresh));
        }
        await queryClient.invalidateQueries({ queryKey: factoryKey(orgId) });
      }
      if (e instanceof ApiError && e.status === 422 && e.code === "validation_error") {
        setResult({ tone: "error", text: "راجع الحقول: بعض القيم غير صحيحة (مثل رقم الواتساب)." });
      } else {
        setResult({ tone: "error", text: messageFor(e) });
      }
    } finally {
      setSaving(false);
    }
  };

  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    if (!validate()) return;
    if (profile && verified && isOwner && changedLocked(initial, form).length > 0) {
      setConfirm(true);
      return;
    }
    void save();
  };

  const governorateOptions = governorates.map((g) => ({ code: g.code, label: g.label_ar, active: g.active }));
  return (
    <Card className="p-6">
      <form noValidate onSubmit={submit} className="flex flex-col gap-5" aria-label="ملف المصنع">
        {result && <Notice tone={result.tone}>{result.text}</Notice>}
        {readOnly && <Notice tone="info">صلاحيتك للمشاهدة فقط.</Notice>}
        {locked && <Notice tone="warning">بعض الحقول مقفلة لأن طلب توثيق قيد المراجعة.</Notice>}
        {!profile && <Notice tone="info">ابدأ بالبيانات الأساسية: الاسم والنوع والمحافظة ورقم الواتساب.</Notice>}
        <fieldset disabled={readOnly || saving} className="flex flex-col gap-5">
          <legend className="sr-only">البيانات الأساسية</legend>
          <TextField
            label="اسم المصنع"
            maxLength={150}
            value={form.name}
            disabled={lockedForMe && profile !== null}
            hint={profile ? lockHint : undefined}
            error={errors.name}
            onChange={(e) => {
              set("name", e.currentTarget.value);
            }}
          />
          <SelectField
            label="النوع"
            value={form.kind}
            disabled={lockedForMe && profile !== null}
            onChange={(e) => {
              set("kind", e.currentTarget.value as Form["kind"]);
            }}
          >
            {Object.entries(KIND_LABEL).map(([code, label]) => (
              <option key={code} value={code}>
                {label}
              </option>
            ))}
          </SelectField>
          <SelectField
            label="المحافظة"
            value={form.governorate}
            disabled={lockedForMe && profile !== null}
            error={errors.governorate}
            onChange={(e) => {
              set("governorate", e.currentTarget.value);
            }}
          >
            <option value="">اختر المحافظة</option>
            {governorates.map((g) => (
              <option key={g.code} value={g.code}>
                {g.label_ar}
              </option>
            ))}
          </SelectField>
          <TextField
            label="رقم الواتساب"
            type="tel"
            dir="ltr"
            inputMode="tel"
            autoComplete="tel"
            value={form.wa_phone}
            hint="رقم مصري، مثل ‎+201012345678."
            error={errors.wa_phone}
            onChange={(e) => {
              set("wa_phone", e.currentTarget.value);
            }}
          />
          <div className="grid gap-5 sm:grid-cols-2">
            <TextField
              label="المدينة (اختياري)"
              maxLength={80}
              value={form.city}
              disabled={lockedForMe && profile !== null}
              onChange={(e) => {
                set("city", e.currentTarget.value);
              }}
            />
            <TextField
              label="العنوان (اختياري)"
              maxLength={200}
              value={form.address}
              disabled={lockedForMe && profile !== null}
              onChange={(e) => {
                set("address", e.currentTarget.value);
              }}
            />
          </div>
          <TextAreaField
            label="نبذة عن المصنع (اختياري)"
            maxLength={2000}
            value={form.description}
            onChange={(e) => {
              set("description", e.currentTarget.value);
            }}
          />
          <div className="grid gap-5 sm:grid-cols-2">
            <TextField
              label="سنة التأسيس (اختياري)"
              inputMode="numeric"
              dir="ltr"
              maxLength={4}
              value={form.established_year}
              error={errors.established_year}
              onChange={(e) => {
                set("established_year", e.currentTarget.value);
              }}
            />
            <SelectField
              label="عدد العاملين (اختياري)"
              value={form.workforce_band}
              onChange={(e) => {
                set("workforce_band", e.currentTarget.value);
              }}
            >
              <option value="">غير محدد</option>
              {Object.entries(WORKFORCE_LABEL).map(([code, label]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </SelectField>
          </div>
          <div className="flex flex-col gap-3">
            <label className="flex items-center gap-2 text-label font-semibold">
              <input
                type="checkbox"
                className="size-5 accent-primary"
                checked={form.coverage_all}
                onChange={(e) => {
                  set("coverage_all", e.currentTarget.checked);
                }}
              />
              التوصيل لكل المحافظات
            </label>
            {!form.coverage_all && (
              <ChipSelect
                legend="مناطق التوصيل"
                hint="اختر المحافظات التي توصّل إليها."
                options={governorateOptions}
                value={form.coverage}
                max={27}
                onChange={(v) => {
                  set("coverage", v);
                }}
              />
            )}
          </div>
          <ChipSelect
            legend="الخدمات الإضافية (اختياري)"
            options={services.map((s) => ({ code: s.code, label: s.label_ar, active: s.active }))}
            value={form.services}
            max={20}
            onChange={(v) => {
              set("services", v);
            }}
          />
        </fieldset>
        {!readOnly && (
          <div>
            <Button type="submit" loading={saving}>
              {profile ? "حفظ التغييرات" : "حفظ البيانات الأساسية"}
            </Button>
          </div>
        )}
      </form>
      <ConfirmDialog
        open={confirm}
        onOpenChange={setConfirm}
        tone="primary"
        title="فتح إعادة مراجعة؟"
        description="غيّرت حقلاً أساسياً في مصنع موثق. سيبقى المصنع موثقاً، ويُفتح طلب إعادة مراجعة يراجعه فريق Packly."
        confirmLabel="حفظ وفتح إعادة المراجعة"
        pending={saving}
        onConfirm={() => void save()}
      />
    </Card>
  );
}

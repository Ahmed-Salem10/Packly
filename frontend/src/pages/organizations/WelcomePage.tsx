import { useQueryClient } from "@tanstack/react-query";
import type { ReactNode, SyntheticEvent } from "react";
import { useEffect, useRef, useState } from "react";
import { Navigate, useNavigate } from "react-router";
import type { FactoryProfileWrite, Me } from "../../api/http";
import { ApiError, api } from "../../api/http";
import { ME_KEY, useMe } from "../../app/useMe";
import { rules } from "../../auth/fields";
import { ChipSelect } from "../../components/ChipSelect";
import { SelectField, TextAreaField } from "../../components/forms";
import { BackIcon, BuildingIcon, FactoryIcon } from "../../components/icons";
import { LogoPicker } from "../../components/LogoPicker";
import { Button, Notice, RadioCard, TextField, cx } from "../../components/ui";
import { KIND_LABEL } from "../../features/factory/labels";
import { profileKey } from "../../features/factory/queries";
import { rememberOrg } from "../../features/organizations/labels";
import { saveLogo } from "../../features/organizations/logo";
import { orgKey } from "../../features/organizations/queries";
import { useVocabulary, valuesOf } from "../../features/vocabulary/queries";
import { track } from "../../lib/analytics";
import { messageFor, organizationLimitMessage } from "../../lib/messages";
import { MyInvitationsList } from "../invitations/MyInvitations";

/** Only for someone with no organization yet; everyone else, and Packly's team, goes straight in. */
export function WelcomePage() {
  const { data: me } = useMe();
  // Once the organization exists, `/v1/me` lists it before the last step is
  // over: the steps, not this redirect, decide where to go then.
  const [created, setCreated] = useState<string | null>(null);
  if (!me) return null;
  if (created === null && (me.memberships.length > 0 || me.staff)) return <Navigate to="/" replace />;
  return <Steps me={me} created={created} onCreated={setCreated} />;
}

type Step = "type" | "details" | "contact";
const DESCRIPTION_MAX = 2000;

interface Values {
  type: "buyer" | "factory" | null;
  name: string;
  address: string;
  kind: FactoryProfileWrite["kind"];
  governorate: string;
  city: string;
  description: string;
  phone: string;
  coverageAll: boolean;
  coverage: string[];
}
type Errors = Partial<Record<keyof Values, string>>;

function check(step: Step, v: Values): Errors {
  const errors: Errors = {};
  if (step === "type" && !v.type) errors.type = "اختار الأول: علامة تجارية أو مصنع.";
  if (step === "details") {
    if (!v.name.trim()) errors.name = v.type === "factory" ? "اكتب اسم المصنع." : "اكتب اسم المنشأة.";
    if (v.type === "factory" && !v.governorate) errors.governorate = "اختر المحافظة.";
  }
  if (step === "contact") {
    const phone = rules.phone.safeParse(v.phone);
    if (!phone.success || phone.data === "") errors.phone = "اكتب رقم موبايل مصرياً صحيحاً، مثل 01012345678.";
  }
  return errors;
}

function profileOf(v: Values): FactoryProfileWrite {
  return {
    version: null,
    name: v.name.trim(),
    kind: v.kind,
    governorate: v.governorate,
    wa_phone: rules.phone.parse(v.phone),
    city: v.city.trim() || null,
    address: null,
    description: v.description.trim() || null,
    established_year: null,
    workforce_band: null,
    coverage_all: v.coverageAll,
    coverage: v.coverageAll ? [] : v.coverage,
    services: [],
  };
}

function Steps({ me, created, onCreated }: { me: Me; created: string | null; onCreated: (id: string) => void }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const vocabulary = useVocabulary();
  const [step, setStep] = useState<Step>("type");
  const [values, setValues] = useState<Values>({
    type: null,
    name: "",
    address: "",
    kind: "factory",
    governorate: "",
    city: "",
    description: "",
    phone: me.user.phone ?? "",
    coverageAll: false,
    coverage: [],
  });
  const [errors, setErrors] = useState<Errors>({});
  const [failure, setFailure] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [logo, setLogo] = useState<{ file: File; url: string } | null>(null);
  const [logoError, setLogoError] = useState<string>();
  // What a failed last step already saved: trying again continues after it.
  const profileSaved = useRef(false);
  const logoSaved = useRef(false);
  const title = useRef<HTMLHeadingElement>(null);
  const opened = useRef<Step>("type");
  useEffect(() => {
    // A new step replaces the card's content: tell screen readers where they are.
    if (opened.current !== step) title.current?.focus();
    opened.current = step;
  }, [step]);
  useEffect(() => { track("onboarding_step", { step }); }, [step]);

  const steps: Step[] = values.type === "buyer" ? ["type", "details"] : ["type", "details", "contact"];
  const index = steps.indexOf(step);
  const last = values.type !== null && index === steps.length - 1;
  const set = <K extends keyof Values>(key: K, value: Values[K]) => {
    setValues((v) => ({ ...v, [key]: value }));
    setErrors((e) => ({ ...e, [key]: undefined }));
  };
  const go = (to: Step | undefined) => {
    if (!to) return;
    setErrors({});
    setFailure(null);
    setStep(to);
  };

  const open = async (id: string) => {
    await queryClient.invalidateQueries({ queryKey: ME_KEY });
    rememberOrg(id);
    await navigate(`/o/${id}`, { replace: true, state: { created: true } });
  };

  const finish = async (type: "buyer" | "factory") => {
    setSaving(true);
    setFailure(null);
    try {
      let id = created;
      if (id === null) {
        const address = values.address.trim();
        const detail = await api.organizations.create({
          type,
          name: values.name.trim(),
          ...(type === "buyer" && address ? { address } : {}),
        });
        id = detail.organization.id;
        // Kept: when the profile below is refused, trying again must not create a second factory.
        onCreated(id);
        queryClient.setQueryData(orgKey(id), detail);
      }
      if (type === "factory" && !profileSaved.current) {
        queryClient.setQueryData(profileKey(id), await api.factory.saveProfile(id, profileOf(values)));
        profileSaved.current = true;
      }
      if (logo && !logoSaved.current) {
        await saveLogo(queryClient, id, logo.file);
        logoSaved.current = true;
      }
      await open(id);
    } catch (e) {
      const invalid = e instanceof ApiError && e.status === 422 && e.code === "validation_error";
      setFailure(
        organizationLimitMessage(e) ?? (invalid ? "راجع البيانات: بعض القيم غير صحيحة (مثل رقم الواتساب)." : messageFor(e)),
      );
      setSaving(false);
    }
  };

  const submit = (e: SyntheticEvent) => {
    e.preventDefault();
    const found = check(step, values);
    setErrors(found);
    if (Object.keys(found).length > 0) return;
    if (last && values.type) void finish(values.type);
    else go(steps[index + 1]);
  };

  const factory = values.type === "factory";
  const firstName = me.user.name.trim().split(/\s+/)[0] ?? me.user.name;
  const heading = {
    type: { title: `أهلاً ${firstName}`, text: "عرّفنا بنشاطك علشان نجهّز حسابك." },
    details: factory
      ? { title: "بيانات المصنع", text: "دي البيانات اللي المشترين هيشوفوها." }
      : { title: "بيانات علامتك التجارية", text: "بالاسم ده المصانع هتعرفك." },
    contact: { title: "التواصل والتوصيل", text: "إزاي المشترين يوصلولك، وبتوصّل لفين." },
  }[step];
  const governorates = valuesOf(vocabulary.data, "governorate");
  const pickLogo = (file: File) => {
    if (logo) URL.revokeObjectURL(logo.url);
    setLogo({ file, url: URL.createObjectURL(file) });
    setLogoError(undefined);
    logoSaved.current = false;
  };

  return (
    <>
      {step === "type" && (
        <div className="w-full max-w-[34rem] empty:hidden">
          <MyInvitationsList compact />
        </div>
      )}
      <div className="w-full max-w-[34rem] rounded-[1.75rem] border border-outline-variant bg-surface-lowest px-5 py-7 shadow-[var(--shadow-card)] sm:px-9 sm:py-9">
        <form noValidate onSubmit={submit} className="flex flex-col gap-6" aria-label="تجهيز الحساب">
          <div className="flex items-center gap-4">
            {index > 0 && created === null && (
              <button
                type="button"
                aria-label="الخطوة السابقة"
                disabled={saving}
                onClick={() => { go(steps[index - 1]); }}
                className="grid size-11 shrink-0 place-items-center rounded-full border border-outline-variant text-on-surface hover:bg-surface-low"
              >
                <BackIcon size={20} />
              </button>
            )}
            <div className="flex min-w-0 flex-col gap-0.5">
              <h1 ref={title} tabIndex={-1} className="text-headline font-bold outline-none">{heading.title}</h1>
              <p className="text-body text-on-surface-variant">{heading.text}</p>
            </div>
          </div>
          {failure && <Notice tone="error">{failure}</Notice>}

          {step === "type" && (
            <fieldset className="flex flex-col gap-3" aria-describedby={errors.type ? "setup-type-error" : undefined}>
              <legend className="mb-3 text-label font-semibold">إنت...</legend>
              <RadioCard
                name="type"
                value="buyer"
                title="مشتري / علامة تجارية"
                description="بطلب تغليف لمنتجاتي من المصانع."
                icon={<BuildingIcon size={20} />}
                checked={values.type === "buyer"}
                onChange={() => { set("type", "buyer"); }}
              />
              <RadioCard
                name="type"
                value="factory"
                title="مصنع"
                description="بصنّع تغليف وعايز أستقبل طلبات."
                icon={<FactoryIcon size={20} />}
                checked={factory}
                onChange={() => { set("type", "factory"); }}
              />
              {errors.type && (
                <p id="setup-type-error" className="text-body-sm text-on-error-container">{errors.type}</p>
              )}
              <p className="text-body-sm text-on-surface-variant">الاختيار ده مش بيتغيّر بعد إنشاء المنشأة.</p>
            </fieldset>
          )}

          {step === "details" && (
            <div className="flex flex-col gap-5">
              <LogoPicker
                label={factory ? "لوجو المصنع (اختياري)" : "لوجو علامتك (اختياري)"}
                hint="PNG أو JPEG."
                error={logoError}
                busy={saving}
                onPick={pickLogo}
                onRejected={setLogoError}
              >
                <span
                  aria-hidden="true"
                  className={cx(
                    "grid size-20 place-items-center overflow-hidden rounded-full border border-outline-variant",
                    logo ? "bg-white" : "bg-primary-container text-on-primary-container",
                  )}
                >
                  {logo ? (
                    <img src={logo.url} alt="" className="size-full object-contain" />
                  ) : factory ? (
                    <FactoryIcon size={28} />
                  ) : (
                    <BuildingIcon size={28} />
                  )}
                </span>
              </LogoPicker>
              <TextField
                label={factory ? "اسم المصنع" : "اسم المنشأة"}
                autoComplete="organization"
                maxLength={100}
                value={values.name}
                error={errors.name}
                onChange={(e) => { set("name", e.currentTarget.value); }}
              />
              {!factory && (
                <TextField
                  label="العنوان (اختياري)"
                  autoComplete="street-address"
                  maxLength={200}
                  value={values.address}
                  onChange={(e) => { set("address", e.currentTarget.value); }}
                />
              )}
              {factory && (
                <>
                  {vocabulary.isError && (
                    <Notice
                      tone="error"
                      action={<Button variant="secondary" className="h-9" onClick={() => void vocabulary.refetch()}>إعادة المحاولة</Button>}
                    >
                      تعذر تحميل المحافظات.
                    </Notice>
                  )}
                  <div className="grid gap-5 sm:grid-cols-2">
                    <SelectField
                      label="المحافظة"
                      value={values.governorate}
                      error={errors.governorate}
                      onChange={(e) => { set("governorate", e.currentTarget.value); }}
                    >
                      <option value="">اختر المحافظة</option>
                      {governorates.filter((g) => g.active).map((g) => (
                        <option key={g.code} value={g.code}>{g.label_ar}</option>
                      ))}
                    </SelectField>
                    <TextField
                      label="المدينة (اختياري)"
                      maxLength={80}
                      value={values.city}
                      onChange={(e) => { set("city", e.currentTarget.value); }}
                    />
                  </div>
                  <SelectField
                    label="نوع النشاط"
                    value={values.kind}
                    onChange={(e) => { set("kind", e.currentTarget.value as Values["kind"]); }}
                  >
                    {Object.entries(KIND_LABEL).map(([code, label]) => (
                      <option key={code} value={code}>{label}</option>
                    ))}
                  </SelectField>
                  <TextAreaField
                    label="نبذة عن المصنع (اختياري)"
                    placeholder="بتصنّعوا إيه، وإيه اللي بيميّزكم؟"
                    maxLength={DESCRIPTION_MAX}
                    value={values.description}
                    hint={<Counter used={values.description.length} />}
                    onChange={(e) => { set("description", e.currentTarget.value); }}
                  />
                </>
              )}
            </div>
          )}

          {step === "contact" && (
            <div className="flex flex-col gap-5">
              <TextField
                label="رقم الواتساب"
                type="tel"
                dir="ltr"
                inputMode="tel"
                autoComplete="tel"
                placeholder="01012345678"
                className="[&_input]:text-left"
                value={values.phone}
                error={errors.phone}
                onChange={(e) => { set("phone", e.currentTarget.value); }}
              />
              <label className="flex cursor-pointer items-center gap-2.5 text-label font-semibold">
                <input
                  type="checkbox"
                  className="size-5 accent-primary"
                  checked={values.coverageAll}
                  onChange={(e) => { set("coverageAll", e.currentTarget.checked); }}
                />
                بوصّل لكل المحافظات
              </label>
              {!values.coverageAll && (
                <ChipSelect
                  legend="مناطق التوصيل (اختياري)"
                  hint="تقدر تكمّلها بعدين من ملف المصنع."
                  options={governorates.map((g) => ({ code: g.code, label: g.label_ar, active: g.active }))}
                  value={values.coverage}
                  max={27}
                  onChange={(v) => { set("coverage", v); }}
                />
              )}
            </div>
          )}

          <div className="flex flex-col gap-3">
            <Button type="submit" block loading={saving} className="h-12">
              {last ? (created === null ? "إنشاء المنشأة" : "حفظ البيانات") : "التالي"}
            </Button>
            {created !== null && failure && (
              <Button variant="ghost" block disabled={saving} onClick={() => void open(created)}>
                أكمّل البيانات بعدين
              </Button>
            )}
          </div>
          <Dots count={steps.length} index={index} />
        </form>
      </div>
      {step === "type" && (
        <p className="max-w-[34rem] text-center text-body-sm text-on-surface-variant">
          مستني دعوة من منشأة موجودة؟ هتظهر هنا لما تتبعت على{" "}
          <bdi dir="ltr" className="font-semibold text-on-surface">{me.user.email}</bdi>
        </p>
      )}
    </>
  );
}

function Counter({ used }: { used: number }): ReactNode {
  return (
    <span className="tabular-nums">
      <bdi dir="ltr">{used}/{DESCRIPTION_MAX}</bdi> حرف
    </span>
  );
}

function Dots({ count, index }: { count: number; index: number }) {
  return (
    <div className="flex justify-center gap-2">
      <span className="sr-only">الخطوة {index + 1} من {count}</span>
      {Array.from({ length: count }, (_, i) => (
        <span
          key={i}
          aria-hidden="true"
          className={cx(
            "h-2 rounded-full transition-[width,background-color] duration-200 motion-reduce:transition-none",
            i === index ? "w-6 bg-primary" : i < index ? "w-2 bg-primary/50" : "w-2 bg-outline-variant",
          )}
        />
      ))}
    </div>
  );
}

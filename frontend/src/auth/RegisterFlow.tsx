/**
 * Registration on one page (person, password, organization), then the code
 * sent to the address. After Google sign-in the address is already proven:
 * the same form without the email, the password and the code.
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { Link } from "react-router";
import { z } from "zod";
import { api, type NewOrganization } from "../api/http";
import { BuildingIcon, FactoryIcon } from "../components/icons";
import { Button, Notice, RadioCard, Spinner, TextField } from "../components/ui";
import { messageFor } from "../lib/messages";
import { BackButton, CodeField, EmailField, PASSWORDS_DIFFER, PasswordField, StepHeading, rules } from "./fields";
import { GoogleButton } from "./GoogleButton";
import { ResendCode } from "./ResendCode";
import { useSendCode } from "./useSendCode";

type OrgType = NewOrganization["type"];

const person = {
  name: rules.name,
  phone: rules.phone,
  /** Invited to an existing organization: none is created here. */
  invited: z.boolean(),
  type: z.enum(["buyer", "factory"], { error: "اختر: مشتري أو مصنع." }).nullish(),
  organization: z.string().trim().max(100, { error: "الاسم أطول من 100 حرف." }),
};
type Person = { invited: boolean; type?: OrgType | null | undefined; organization: string };

function checkOrganization(v: Person, ctx: z.RefinementCtx) {
  if (v.invited) return;
  if (!v.type) ctx.addIssue({ code: "custom", path: ["type"], message: "اختر: مشتري أو مصنع." });
  if (v.organization === "") ctx.addIssue({ code: "custom", path: ["organization"], message: "اكتب اسم المنشأة." });
}
const organizationOf = (v: Person): NewOrganization | undefined =>
  v.invited || !v.type ? undefined : { name: v.organization, type: v.type };

const schema = z
  .object({ ...person, email: rules.email, password: rules.newPassword, confirm: z.string() })
  .superRefine((v, ctx) => {
    checkOrganization(v, ctx);
    if (v.password !== v.confirm) ctx.addIssue({ code: "custom", path: ["confirm"], message: PASSWORDS_DIFFER });
  });
const googleSchema = z.object(person).superRefine(checkOrganization);
type Values = z.output<typeof schema>;

export function RegisterFlow({
  google,
  next,
  initialType,
  invited,
  onDone,
}: {
  google: boolean;
  next: string;
  initialType: OrgType | null;
  invited: boolean;
  onDone: () => void;
}) {
  const [submitted, setSubmitted] = useState<Values | null>(null);
  const [atCode, setAtCode] = useState(false);
  if (google) return <GoogleRegister next={next} initialType={initialType} invited={invited} onDone={onDone} />;
  if (atCode && submitted) {
    return <CodeStep values={submitted} onBack={() => { setAtCode(false); }} onDone={onDone} />;
  }
  return (
    <DetailsStep
      initial={submitted}
      initialType={initialType}
      invited={invited}
      next={next}
      onSent={(values) => {
        setSubmitted(values);
        setAtCode(true);
      }}
    />
  );
}

function DetailsStep({
  initial,
  initialType,
  invited,
  next,
  onSent,
}: {
  initial: Values | null;
  initialType: OrgType | null;
  invited: boolean;
  next: string;
  onSent: (values: Values) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof schema>, unknown, Values>({
    resolver: zodResolver(schema),
    defaultValues: initial ?? {
      name: "",
      email: "",
      phone: "",
      password: "",
      confirm: "",
      invited,
      type: initialType,
      organization: "",
    },
  });
  const submit = form.handleSubmit(async (values) => {
    setError(null);
    try {
      await api.requestCode(values.email);
      onSent(values);
    } catch (e) {
      setError(messageFor(e));
    }
  });
  const errors = form.formState.errors;
  return (
    <div className="flex flex-col gap-5">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
        <StepHeading title="أنشئ حسابك">التسجيل مجاني وبياخد دقيقة.</StepHeading>
        {error && <Notice tone="error">{error}</Notice>}
        <TextField label="الاسم" autoComplete="name" error={errors.name?.message} {...form.register("name")} />
        <EmailField error={errors.email?.message} {...form.register("email")} />
        <PhoneField error={errors.phone?.message} {...form.register("phone")} />
        <PasswordField
          autoComplete="new-password"
          hint="8 حروف أو أرقام على الأقل."
          error={errors.password?.message}
          {...form.register("password")}
        />
        <PasswordField
          label="تأكيد كلمة المرور"
          autoComplete="new-password"
          error={errors.confirm?.message}
          {...form.register("confirm")}
        />
        <OrganizationFields
          invited={useWatch({ control: form.control, name: "invited" })}
          typeField={form.register("type")}
          nameField={form.register("organization")}
          invitedField={form.register("invited")}
          typeError={errors.type?.message}
          nameError={errors.organization?.message}
        />
        <Button type="submit" block loading={form.formState.isSubmitting}>
          إنشاء الحساب
        </Button>
        <PrivacyNote />
      </form>
      <GoogleButton next={next} />
    </div>
  );
}

function CodeStep({ values, onBack, onDone }: { values: Values; onBack: () => void; onDone: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<{ code: string }, unknown, { code: string }>({
    resolver: zodResolver(z.object({ code: rules.code })),
    defaultValues: { code: "" },
  });
  const resend = useSendCode(values.email, () => { form.reset({ code: "" }); });
  const submit = form.handleSubmit(async ({ code }) => {
    setError(null);
    resend.clear();
    const organization = organizationOf(values);
    try {
      await api.register({
        email: values.email,
        code,
        name: values.name,
        password: values.password,
        ...(values.phone ? { phone: values.phone } : {}),
        ...(organization ? { organization } : {}),
      });
      onDone();
    } catch (e) {
      setError(messageFor(e));
    }
  });
  const shown = error ?? resend.error;
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <BackButton onClick={onBack}>تعديل البيانات</BackButton>
      <StepHeading title="أكّد بريدك">
        أرسلنا كوداً من 6 أرقام إلى{" "}
        <bdi dir="ltr" className="font-semibold text-on-surface">{values.email}</bdi>
      </StepHeading>
      {shown && <Notice tone="error">{shown}</Notice>}
      {resend.sent && !shown && <Notice tone="success">أرسلنا كوداً جديداً. الكود السابق لم يعد صالحاً.</Notice>}
      <CodeField error={form.formState.errors.code?.message} {...form.register("code")} />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        تأكيد الكود
      </Button>
      <ResendCode sending={resend.sending} onResend={() => void resend.send()} />
    </form>
  );
}

function GoogleRegister(props: { next: string; initialType: OrgType | null; invited: boolean; onDone: () => void }) {
  const pending = useQuery({
    queryKey: ["auth", "google-pending"],
    queryFn: api.googlePending,
    retry: false,
    staleTime: Infinity,
    gcTime: 0,
  });
  if (pending.isPending) {
    return (
      <div className="grid place-items-center py-10 text-primary">
        <Spinner label="جارٍ التحميل" />
      </div>
    );
  }
  if (pending.isError) {
    return (
      <div className="flex flex-col gap-5">
        <StepHeading title="أنشئ حسابك" />
        <Notice tone="error">{messageFor(pending.error)}</Notice>
        <GoogleButton next={props.next} />
      </div>
    );
  }
  return <GoogleDetails {...props} email={pending.data.email} name={pending.data.name} />;
}

function GoogleDetails({
  email,
  name,
  initialType,
  invited,
  onDone,
}: {
  email: string;
  name: string;
  initialType: OrgType | null;
  invited: boolean;
  onDone: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof googleSchema>, unknown, z.output<typeof googleSchema>>({
    resolver: zodResolver(googleSchema),
    defaultValues: { name, phone: "", invited, type: initialType, organization: "" },
  });
  const submit = form.handleSubmit(async (values) => {
    setError(null);
    const organization = organizationOf(values);
    try {
      await api.googleRegister({
        name: values.name,
        ...(values.phone ? { phone: values.phone } : {}),
        ...(organization ? { organization } : {}),
      });
      onDone();
    } catch (e) {
      setError(messageFor(e));
    }
  });
  const errors = form.formState.errors;
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <StepHeading title="كمّل بياناتك">
        هتدخل بحساب Google:{" "}
        <bdi dir="ltr" className="font-semibold text-on-surface">{email}</bdi>
      </StepHeading>
      {error && <Notice tone="error">{error}</Notice>}
      <TextField label="الاسم" autoComplete="name" error={errors.name?.message} {...form.register("name")} />
      <PhoneField error={errors.phone?.message} {...form.register("phone")} />
      <OrganizationFields
        invited={useWatch({ control: form.control, name: "invited" })}
        typeField={form.register("type")}
        nameField={form.register("organization")}
        invitedField={form.register("invited")}
        typeError={errors.type?.message}
        nameError={errors.organization?.message}
      />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        إنشاء الحساب
      </Button>
      <PrivacyNote />
    </form>
  );
}

type Registered = ReturnType<ReturnType<typeof useForm>["register"]>;

function PhoneField({ error, ...field }: Registered & { error: string | undefined }) {
  return (
    <TextField
      label="رقم الموبايل (اختياري)"
      type="tel"
      dir="ltr"
      inputMode="tel"
      autoComplete="tel-national"
      placeholder="01012345678"
      className="[&_input]:text-left"
      error={error}
      {...field}
    />
  );
}

function OrganizationFields({
  invited,
  typeField,
  nameField,
  invitedField,
  typeError,
  nameError,
}: {
  invited: boolean;
  typeField: Registered;
  nameField: Registered;
  invitedField: Registered;
  typeError: string | undefined;
  nameError: string | undefined;
}) {
  return (
    <>
      {!invited && (
        <>
          <fieldset aria-describedby={typeError ? "register-type-error" : undefined}>
            <legend className="mb-2 text-label font-semibold text-on-surface">أنا...</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              <RadioCard value="buyer" title="مشتري" description="بطلب تغليف" icon={<BuildingIcon size={20} />} {...typeField} />
              <RadioCard value="factory" title="مصنع" description="بصنّع تغليف" icon={<FactoryIcon size={20} />} {...typeField} />
            </div>
            {typeError && (
              <p id="register-type-error" className="mt-2 text-body-sm text-on-error-container">
                {typeError}
              </p>
            )}
          </fieldset>
          <TextField
            label="اسم المنشأة"
            autoComplete="organization"
            maxLength={100}
            placeholder="اسم الشركة أو المصنع"
            error={nameError}
            {...nameField}
          />
        </>
      )}
      <label className="flex cursor-pointer items-start gap-2.5 text-body-sm text-on-surface-variant">
        <input type="checkbox" className="mt-0.5 size-4.5 shrink-0 accent-primary" {...invitedField} />
        جاتلي دعوة من منشأة موجودة على Packly
      </label>
    </>
  );
}

function PrivacyNote() {
  return (
    <p className="text-center text-body-sm text-on-surface-variant">
      بإنشاء الحساب إنت موافق على{" "}
      <Link to="/privacy" target="_blank" className="font-semibold text-primary hover:underline">
        سياسة الخصوصية
      </Link>
      .
    </p>
  );
}

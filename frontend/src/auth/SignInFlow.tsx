/**
 * Sign-in with email and password, and "forgot my password": a code to the
 * address, then the new password. An account from before passwords gets its
 * first one the same way. Used by the sign-in page and by the dialog shown
 * when a session ends.
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { Link } from "react-router";
import { z } from "zod";
import { api, ApiError } from "../api/http";
import { Button, Notice } from "../components/ui";
import { messageFor } from "../lib/messages";
import { BackButton, CodeField, EmailField, PASSWORDS_DIFFER, PasswordField, StepHeading, rules } from "./fields";
import { GoogleButton } from "./GoogleButton";
import { ResendCode } from "./ResendCode";
import { useSendCode } from "./useSendCode";

type Step = { name: "sign-in"; email: string } | { name: "forgot"; email: string } | { name: "reset"; email: string };

export function SignInFlow({
  next = "/",
  notice,
  onDone,
}: {
  /** Where Google sign-in returns to. */
  next?: string;
  /** Shown above the first form, for example why Google sign-in stopped. */
  notice?: string | undefined;
  onDone: () => void;
}) {
  const [step, setStep] = useState<Step>({ name: "sign-in", email: "" });
  if (step.name === "sign-in") {
    return (
      <PasswordStep
        initialEmail={step.email}
        next={next}
        notice={notice}
        onForgot={(email) => { setStep({ name: "forgot", email }); }}
        onDone={onDone}
      />
    );
  }
  const back = () => { setStep({ name: "sign-in", email: step.email }); };
  if (step.name === "forgot") {
    return (
      <ForgotStep
        initialEmail={step.email}
        onBack={back}
        onSent={(email) => { setStep({ name: "reset", email }); }}
      />
    );
  }
  return <ResetStep email={step.email} onBack={back} onDone={onDone} />;
}

const signInSchema = z.object({
  email: rules.email,
  password: z.string().min(1, { error: "اكتب كلمة المرور." }),
});

function PasswordStep({
  initialEmail,
  next,
  notice,
  onForgot,
  onDone,
}: {
  initialEmail: string;
  next: string;
  notice: string | undefined;
  onForgot: (email: string) => void;
  onDone: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof signInSchema>, unknown, z.output<typeof signInSchema>>({
    resolver: zodResolver(signInSchema),
    defaultValues: { email: initialEmail, password: "" },
  });
  const submit = form.handleSubmit(async ({ email, password }) => {
    setError(null);
    try {
      await api.login(email, password);
      onDone();
    } catch (e) {
      setError(messageFor(e));
    }
  });
  const errors = form.formState.errors;
  return (
    <div className="flex flex-col gap-5">
      <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
        <StepHeading title="سجّل الدخول">أهلاً بيك في Packly.</StepHeading>
        {(error ?? notice) && <Notice tone="error">{error ?? notice}</Notice>}
        <EmailField error={errors.email?.message} {...form.register("email")} />
        <div className="flex flex-col gap-2">
          <PasswordField
            autoComplete="current-password"
            error={errors.password?.message}
            {...form.register("password")}
          />
          <button
            type="button"
            onClick={() => { onForgot(form.getValues("email").trim()); }}
            className="self-start rounded-sm text-body-sm font-semibold text-primary underline-offset-4 hover:underline"
          >
            نسيت كلمة المرور؟
          </button>
        </div>
        <Button type="submit" block loading={form.formState.isSubmitting}>
          دخول
        </Button>
      </form>
      <GoogleButton next={next} />
    </div>
  );
}

const emailSchema = z.object({ email: rules.email });

function ForgotStep({
  initialEmail,
  onBack,
  onSent,
}: {
  initialEmail: string;
  onBack: () => void;
  onSent: (email: string) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof emailSchema>, unknown, z.output<typeof emailSchema>>({
    resolver: zodResolver(emailSchema),
    defaultValues: { email: initialEmail },
  });
  const submit = form.handleSubmit(async ({ email }) => {
    setError(null);
    try {
      await api.requestCode(email);
      onSent(email);
    } catch (e) {
      setError(messageFor(e));
    }
  });
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <BackButton onClick={onBack}>رجوع لتسجيل الدخول</BackButton>
      <StepHeading title="كلمة مرور جديدة">
        اكتب بريدك وهنبعتلك كود تأكيد، وبعده تختار كلمة مرور جديدة.
      </StepHeading>
      {error && <Notice tone="error">{error}</Notice>}
      <EmailField error={form.formState.errors.email?.message} {...form.register("email")} />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        أرسل الكود
      </Button>
    </form>
  );
}

const resetSchema = z
  .object({ code: rules.code, password: rules.newPassword, confirm: z.string() })
  .refine((v) => v.password === v.confirm, { path: ["confirm"], error: PASSWORDS_DIFFER });

function ResetStep({ email, onBack, onDone }: { email: string; onBack: () => void; onDone: () => void }) {
  const [error, setError] = useState<string | null>(null);
  const [unknown, setUnknown] = useState(false);
  const form = useForm<z.input<typeof resetSchema>, unknown, z.output<typeof resetSchema>>({
    resolver: zodResolver(resetSchema),
    defaultValues: { code: "", password: "", confirm: "" },
  });
  const resend = useSendCode(email, () => { form.resetField("code"); });
  const submit = form.handleSubmit(async ({ code, password }) => {
    setError(null);
    resend.clear();
    try {
      await api.resetPassword(email, code, password);
      onDone();
    } catch (e) {
      if (e instanceof ApiError && e.code === "registration_required") setUnknown(true);
      else setError(messageFor(e));
    }
  });
  const errors = form.formState.errors;
  const shown = error ?? resend.error;
  if (unknown) {
    return (
      <div className="flex flex-col gap-5">
        <BackButton onClick={onBack}>رجوع لتسجيل الدخول</BackButton>
        <StepHeading title="مفيش حساب بالبريد ده">
          <bdi dir="ltr" className="font-semibold text-on-surface">{email}</bdi>
          {" "}مش مسجل على Packly.
        </StepHeading>
        <Link to="/register" className="text-center font-semibold text-primary hover:underline">
          أنشئ حساباً جديداً
        </Link>
      </div>
    );
  }
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <BackButton onClick={onBack}>رجوع لتسجيل الدخول</BackButton>
      <StepHeading title="اختر كلمة مرور جديدة">
        أرسلنا كوداً من 6 أرقام إلى{" "}
        <bdi dir="ltr" className="font-semibold text-on-surface">{email}</bdi>
      </StepHeading>
      {shown && <Notice tone="error">{shown}</Notice>}
      {resend.sent && !shown && <Notice tone="success">أرسلنا كوداً جديداً. الكود السابق لم يعد صالحاً.</Notice>}
      <CodeField error={errors.code?.message} {...form.register("code")} />
      <PasswordField
        label="كلمة المرور الجديدة"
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
      <Button type="submit" block loading={form.formState.isSubmitting}>
        حفظ والدخول
      </Button>
      <ResendCode sending={resend.sending} onResend={() => void resend.send()} />
    </form>
  );
}

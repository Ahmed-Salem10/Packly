/**
 * Email → code → (new address only) name and phone. One flow for sign-in and
 * registration: verify answers 404 `registration_required` for an address
 * without an account, and the same code then creates it (backend Phase 1).
 */
import { zodResolver } from "@hookform/resolvers/zod";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { api, ApiError } from "../api/http";
import { BackIcon } from "../components/icons";
import { Button, Notice, TextField } from "../components/ui";
import { messageFor } from "../lib/messages";

type Step = { name: "email" } | { name: "code"; email: string } | { name: "profile"; email: string; code: string };
/** The visible step, for a surrounding layout that adapts to it. */
export type SignInStep = Step["name"];

const ARABIC_DIGITS = /[٠-٩۰-۹]/g;
export function latinDigits(value: string): string {
  return value.replace(ARABIC_DIGITS, (d) => {
    const code = d.charCodeAt(0);
    return String(code >= 0x6f0 ? code - 0x6f0 : code - 0x660);
  });
}

const emailSchema = z.object({
  email: z.email({ error: "اكتب بريداً إلكترونياً صحيحاً، مثل name@company.com." }),
});
const codeSchema = z.object({
  code: z
    .string()
    .transform((v) => latinDigits(v).replace(/\s/g, ""))
    .pipe(z.string().regex(/^\d{6}$/, { error: "الكود 6 أرقام." })),
});
const EG_MOBILE = /^(?:\+?20|0)?1[0125]\d{8}$/;
const profileSchema = z.object({
  name: z.string().trim().min(2, { error: "اكتب اسمك." }).max(150, { error: "الاسم أطول من 150 حرفاً." }),
  phone: z
    .string()
    .transform((v) => latinDigits(v).replace(/[\s\-().]/g, ""))
    .refine((v) => v === "" || EG_MOBILE.test(v), {
      error: "اكتب رقم موبايل مصرياً صحيحاً، مثل 01012345678.",
    }),
});

export function SignInFlow({
  mode,
  onDone,
  onStepChange,
}: {
  mode: "login" | "register";
  onDone: () => void;
  /** Optional, presentation only: told each time the visible step changes. */
  onStepChange?: (step: SignInStep) => void;
}) {
  const [step, setStepState] = useState<Step>({ name: "email" });
  const setStep = (next: Step) => {
    setStepState(next);
    onStepChange?.(next.name);
  };
  if (step.name === "email") {
    return <EmailStep mode={mode} onSent={(email) => { setStep({ name: "code", email }); }} />;
  }
  if (step.name === "code") {
    return (
      <CodeStep
        email={step.email}
        onBack={() => { setStep({ name: "email" }); }}
        onSignedIn={onDone}
        onNeedsProfile={(code) => { setStep({ name: "profile", email: step.email, code }); }}
      />
    );
  }
  return (
    <ProfileStep
      email={step.email}
      code={step.code}
      onBack={() => { setStep({ name: "email" }); }}
      onDone={onDone}
    />
  );
}

function StepHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <h2 className="text-headline font-bold text-balance text-on-surface">{title}</h2>
      {children && <p className="text-body text-on-surface-variant">{children}</p>}
    </div>
  );
}

function EmailStep({ mode, onSent }: { mode: "login" | "register"; onSent: (email: string) => void }) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof emailSchema>, unknown, z.output<typeof emailSchema>>({
    resolver: zodResolver(emailSchema),
    defaultValues: { email: "" },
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
      <StepHeading title={mode === "register" ? "أنشئ حسابك" : "سجّل الدخول"}>
        {mode === "register"
          ? "اكتب بريد العمل. سنرسل لك كوداً لتأكيده، ثم تكمل بياناتك."
          : "اكتب بريد العمل وسنرسل لك كود دخول. لا تحتاج كلمة مرور."}
      </StepHeading>
      {error && <Notice tone="error">{error}</Notice>}
      <TextField
        label="البريد الإلكتروني"
        type="email"
        dir="ltr"
        autoComplete="email"
        inputMode="email"
        spellCheck={false}
        placeholder="name@company.com"
        className="[&_input]:text-left"
        error={form.formState.errors.email?.message}
        {...form.register("email")}
      />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        أرسل الكود
      </Button>
    </form>
  );
}

function CodeStep({
  email,
  onBack,
  onSignedIn,
  onNeedsProfile,
}: {
  email: string;
  onBack: () => void;
  onSignedIn: () => void;
  onNeedsProfile: (code: string) => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const [resent, setResent] = useState(false);
  const [resending, setResending] = useState(false);
  const form = useForm<z.input<typeof codeSchema>, unknown, z.output<typeof codeSchema>>({
    resolver: zodResolver(codeSchema),
    defaultValues: { code: "" },
  });
  const submit = form.handleSubmit(async ({ code }) => {
    setError(null);
    try {
      await api.verifyCode(email, code);
      onSignedIn();
    } catch (e) {
      if (e instanceof ApiError && e.code === "registration_required") {
        onNeedsProfile(code);
        return;
      }
      setError(messageFor(e));
    }
  });
  const resend = async () => {
    setError(null);
    setResent(false);
    setResending(true);
    try {
      await api.requestCode(email);
      setResent(true);
      form.reset({ code: "" });
    } catch (e) {
      setError(messageFor(e));
    } finally {
      setResending(false);
    }
  };
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <BackButton onClick={onBack}>تغيير البريد</BackButton>
      <StepHeading title="اكتب الكود">
        أرسلنا كوداً من 6 أرقام إلى{" "}
        <bdi dir="ltr" className="font-semibold text-on-surface">
          {email}
        </bdi>
        . الكود صالح لدقائق قليلة.
      </StepHeading>
      {error && <Notice tone="error">{error}</Notice>}
      {resent && !error && <Notice tone="success">أرسلنا كوداً جديداً. الكود السابق لم يعد صالحاً.</Notice>}
      <TextField
        label="كود الدخول"
        dir="ltr"
        inputMode="numeric"
        autoComplete="one-time-code"
        maxLength={6}
        // eslint-disable-next-line jsx-a11y/no-autofocus -- the only field of this step, reached by the user's own action
        autoFocus
        className="[&_input]:text-center [&_input]:font-mono [&_input]:text-[1.375rem] [&_input]:tracking-[0.5em] [&_input]:h-14"
        error={form.formState.errors.code?.message}
        {...form.register("code")}
      />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        تأكيد الكود
      </Button>
      <p className="text-center text-body-sm text-on-surface-variant">
        لم يصلك الكود؟ راجع مجلد الرسائل غير المرغوبة، أو{" "}
        <button
          type="button"
          onClick={() => void resend()}
          disabled={resending}
          className="rounded-sm font-semibold text-primary underline-offset-4 hover:underline disabled:opacity-60"
        >
          أرسل كوداً جديداً
        </button>
      </p>
    </form>
  );
}

function ProfileStep({
  email,
  code,
  onBack,
  onDone,
}: {
  email: string;
  code: string;
  onBack: () => void;
  onDone: () => void;
}) {
  const [error, setError] = useState<string | null>(null);
  const form = useForm<z.input<typeof profileSchema>, unknown, z.output<typeof profileSchema>>({
    resolver: zodResolver(profileSchema),
    defaultValues: { name: "", phone: "" },
  });
  const submit = form.handleSubmit(async ({ name, phone }) => {
    setError(null);
    try {
      await api.register({ email, code, name, ...(phone ? { phone } : {}) });
      onDone();
    } catch (e) {
      setError(messageFor(e));
    }
  });
  return (
    <form noValidate onSubmit={(e) => void submit(e)} className="flex flex-col gap-5">
      <BackButton onClick={onBack}>البدء من جديد</BackButton>
      <StepHeading title="أكمل بياناتك">
        لا يوجد حساب بالبريد{" "}
        <bdi dir="ltr" className="font-semibold text-on-surface">
          {email}
        </bdi>
        . أكمل البيانات لإنشائه.
      </StepHeading>
      {error && <Notice tone="error">{error}</Notice>}
      <TextField
        label="الاسم"
        autoComplete="name"
        // eslint-disable-next-line jsx-a11y/no-autofocus -- first field of a step the user just opened
        autoFocus
        error={form.formState.errors.name?.message}
        {...form.register("name")}
      />
      <TextField
        label="رقم الموبايل (اختياري)"
        type="tel"
        dir="ltr"
        inputMode="tel"
        autoComplete="tel-national"
        placeholder="01012345678"
        className="[&_input]:text-left"
        error={form.formState.errors.phone?.message}
        {...form.register("phone")}
      />
      <Button type="submit" block loading={form.formState.isSubmitting}>
        إنشاء الحساب
      </Button>
    </form>
  );
}

function BackButton({ onClick, children }: { onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="-ms-1 inline-flex items-center gap-1 self-start rounded-sm px-1 text-label font-semibold text-on-surface-variant hover:text-on-surface"
    >
      <BackIcon size={18} />
      {children}
    </button>
  );
}

/** Fields and rules shared by the sign-in, registration and reset forms. */
import type { InputHTMLAttributes, ReactNode } from "react";
import { forwardRef, useState } from "react";
import { z } from "zod";
import { BackIcon, EyeIcon, EyeOffIcon } from "../components/icons";
import { TextField } from "../components/ui";

const ARABIC_DIGITS = /[٠-٩۰-۹]/g;
export function latinDigits(value: string): string {
  return value.replace(ARABIC_DIGITS, (d) => {
    const code = d.charCodeAt(0);
    return String(code >= 0x6f0 ? code - 0x6f0 : code - 0x660);
  });
}

const EG_MOBILE = /^(?:\+?20|0)?1[0125]\d{8}$/;

export const rules = {
  email: z.email({ error: "اكتب بريداً إلكترونياً صحيحاً، مثل name@company.com." }),
  code: z
    .string()
    .transform((v) => latinDigits(v).replace(/\s/g, ""))
    .pipe(z.string().regex(/^\d{6}$/, { error: "الكود 6 أرقام." })),
  name: z.string().trim().min(2, { error: "اكتب اسمك." }).max(150, { error: "الاسم أطول من 150 حرفاً." }),
  phone: z
    .string()
    .transform((v) => latinDigits(v).replace(/[\s\-().]/g, ""))
    .refine((v) => v === "" || EG_MOBILE.test(v), {
      error: "اكتب رقم موبايل مصرياً صحيحاً، مثل 01012345678.",
    }),
  /** The server also refuses passwords that are easy to guess. */
  newPassword: z
    .string()
    .min(8, { error: "كلمة المرور 8 حروف أو أرقام على الأقل." })
    .max(128, { error: "كلمة المرور أطول من 128 حرفاً." }),
};

export const PASSWORDS_DIFFER = "كلمتا المرور غير متطابقتين.";

type FieldProps = InputHTMLAttributes<HTMLInputElement> & { error?: string | undefined };

export const EmailField = forwardRef<HTMLInputElement, FieldProps>(function EmailField(props, ref) {
  return (
    <TextField
      ref={ref}
      label="البريد الإلكتروني"
      type="email"
      dir="ltr"
      autoComplete="email"
      inputMode="email"
      spellCheck={false}
      placeholder="name@company.com"
      className="[&_input]:text-left"
      {...props}
    />
  );
});

export const CodeField = forwardRef<HTMLInputElement, FieldProps>(function CodeField(props, ref) {
  return (
    <TextField
      ref={ref}
      label="كود التأكيد"
      dir="ltr"
      inputMode="numeric"
      autoComplete="one-time-code"
      maxLength={6}
      // eslint-disable-next-line jsx-a11y/no-autofocus -- first field of a step the user just opened
      autoFocus
      className="[&_input]:text-center [&_input]:font-mono [&_input]:text-[1.375rem] [&_input]:tracking-[0.5em] [&_input]:h-14"
      {...props}
    />
  );
});

/** A password with a show/hide button. Typed left to right, like the email. */
export const PasswordField = forwardRef<HTMLInputElement, FieldProps & { label?: string; hint?: ReactNode }>(
  function PasswordField({ label = "كلمة المرور", ...props }, ref) {
    const [shown, setShown] = useState(false);
    return (
      <TextField
        ref={ref}
        label={label}
        type={shown ? "text" : "password"}
        spellCheck={false}
        autoCapitalize="none"
        className="[&>div]:[direction:ltr]"
        endAdornment={
          <button
            type="button"
            onClick={() => { setShown(!shown); }}
            aria-label={shown ? `إخفاء ${label}` : `إظهار ${label}`}
            aria-pressed={shown}
            className="-me-2 grid size-9 place-items-center rounded-control hover:text-on-surface"
          >
            {shown ? <EyeOffIcon size={20} /> : <EyeIcon size={20} />}
          </button>
        }
        {...props}
      />
    );
  },
);

export function StepHeading({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5 text-center">
      <h2 className="text-headline font-bold text-balance text-on-surface">{title}</h2>
      {children && <p className="text-body text-on-surface-variant">{children}</p>}
    </div>
  );
}

export function BackButton({ onClick, children }: { onClick: () => void; children: ReactNode }) {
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

import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { AuthLayout, type AuthAside } from "../auth/AuthLayout";
import { SignInFlow, type SignInStep } from "../auth/SignInFlow";
import { useAuth } from "../auth/AuthProvider";
import { Navigate } from "react-router";

/** Only same-app paths are accepted as a return target (no open redirect). */
export function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  return raw;
}

/** The blue panel's copy for each screen of the email-code flow. */
const ASIDE: Record<"login" | "register" | "code" | "profile", AuthAside> = {
  login: {
    headline: "اطلب تغليفك من أنسب المصانع في مصر",
    text: "ابعت طلب واحد، وخلي المصانع المناسبة تتنافس على تقديم أفضل العروض.",
    benefits: [
      "طلب واحد يوصل لأكثر من مصنع.",
      "قارن الأسعار والمواصفات بسهولة.",
      "وفر وقت البحث والتواصل مع المصانع.",
    ],
  },
  register: {
    headline: "ابدأ أول طلب تغليف في دقائق",
    text: "أنشئ حسابك ببريد العمل، وبعدها اختار تشتغل كمشتري بيطلب عروض أو كمصنع بيقدّمها.",
    benefits: [
      "التسجيل مجاني ومن غير كلمة مرور.",
      "طلب واحد يوصل لأكثر من مصنع.",
      "قارن الأسعار والمواصفات بسهولة.",
    ],
  },
  code: {
    headline: "خطوة واحدة وتكمل",
    text: "الدخول لـ Packly بكود يوصلك على بريدك، فمش محتاج تفتكر كلمة مرور.",
    benefits: [
      "الكود بيوصل على البريد اللي كتبته.",
      "لو طلبت كود جديد، القديم بيتلغي.",
      "مفيش كلمة مرور تحتاج تحفظها.",
    ],
  },
  profile: {
    headline: "أهلاً بيك في Packly",
    text: "كمّل اسمك، وبعدها تنشئ منشأتك وتبدأ تطلب أو تستقبل عروض التغليف.",
    benefits: [
      "طلب واحد يوصل لأكثر من مصنع.",
      "قارن الأسعار والمواصفات بسهولة.",
      "وفر وقت البحث والتواصل مع المصانع.",
    ],
  },
};

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { status, signedIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const [step, setStep] = useState<SignInStep>("email");
  const next = safeNext(params.get("next"));
  if (status === "signed_in") return <Navigate to={next} replace />;
  return (
    <AuthLayout
      aside={ASIDE[step === "email" ? mode : step]}
      footer={
        <>
          <p>
            {mode === "register" ? (
              <>
                لديك حساب؟{" "}
                <Link to={{ pathname: "/login", search: params.toString() }} className="font-semibold text-primary hover:underline">
                  سجّل الدخول
                </Link>
              </>
            ) : (
              <>
                أول مرة في Packly؟{" "}
                <Link to={{ pathname: "/register", search: params.toString() }} className="font-semibold text-primary hover:underline">
                  أنشئ حساباً
                </Link>
              </>
            )}
          </p>
          <Link to="/" className="font-semibold text-on-surface-variant hover:text-on-surface hover:underline">
            العودة إلى الصفحة الرئيسية
          </Link>
        </>
      }
    >
      <h1 className="sr-only">{mode === "register" ? "إنشاء حساب" : "تسجيل الدخول"}</h1>
      <SignInFlow
        mode={mode}
        onStepChange={setStep}
        onDone={() => {
          signedIn();
          void navigate(next, { replace: true });
        }}
      />
    </AuthLayout>
  );
}

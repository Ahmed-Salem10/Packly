import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { useAuth } from "../auth/AuthProvider";
import { AuthLayout } from "../auth/AuthLayout";
import { RegisterFlow } from "../auth/RegisterFlow";
import { safeNext } from "../auth/safeNext";
import { SignInFlow } from "../auth/SignInFlow";
import { SAVE_PATH, readBrand } from "../features/brand/draft";
import { googleFailure } from "../lib/messages";

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { status, signedIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  if (status === "signed_in") return <Navigate to={next} replace />;
  const done = () => {
    signedIn();
    void navigate(next, { replace: true });
  };
  // Only the return target follows the person between the two pages.
  const search = next === "/" ? "" : `?next=${encodeURIComponent(next)}`;
  const type = params.get("type");
  return (
    <AuthLayout
      footer={
        <>
          <p>
            {mode === "register" ? "لديك حساب؟ " : "أول مرة في Packly؟ "}
            <Link
              to={{ pathname: mode === "register" ? "/login" : "/register", search }}
              className="font-semibold text-primary hover:underline"
            >
              {mode === "register" ? "سجّل الدخول" : "أنشئ حساباً"}
            </Link>
          </p>
          <Link to="/" className="font-semibold hover:text-on-surface hover:underline">
            العودة إلى الصفحة الرئيسية
          </Link>
        </>
      }
    >
      <h1 className="sr-only">{mode === "register" ? "إنشاء حساب" : "تسجيل الدخول"}</h1>
      {mode === "login" ? (
        <SignInFlow key="login" next={next} notice={googleFailure(params.get("google"))} onDone={done} />
      ) : (
        <RegisterFlow
          key={params.get("google") === "1" ? "google" : "register"}
          google={params.get("google") === "1"}
          next={next}
          initialType={type === "factory" || type === "buyer" ? type : null}
          initialName={next === SAVE_PATH ? (readBrand()?.name.trim() ?? "") : ""}
          invited={next.startsWith("/invitations")}
          onDone={done}
        />
      )}
    </AuthLayout>
  );
}

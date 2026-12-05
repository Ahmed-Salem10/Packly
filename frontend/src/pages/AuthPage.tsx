import { Link, useNavigate, useSearchParams } from "react-router";
import { SignInFlow } from "../auth/SignInFlow";
import { useAuth } from "../auth/AuthProvider";
import { BoxIcon } from "../components/icons";
import { Navigate } from "react-router";

/** Only same-app paths are accepted as a return target (no open redirect). */
export function safeNext(raw: string | null): string {
  if (!raw || !raw.startsWith("/") || raw.startsWith("//") || raw.startsWith("/\\")) return "/";
  return raw;
}

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { status, signedIn } = useAuth();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const next = safeNext(params.get("next"));
  if (status === "signed_in") return <Navigate to={next} replace />;
  return (
    <main className="grid min-h-dvh place-items-center px-4 py-10">
      <div className="flex w-full max-w-[26rem] flex-col gap-6">
        <div className="flex items-center gap-3">
          <span className="grid size-10 place-items-center rounded-control bg-primary text-on-primary">
            <BoxIcon size={22} />
          </span>
          <div className="flex flex-col leading-tight">
            <span className="text-title font-bold">Packly</span>
            <span className="text-body-sm text-on-surface-variant">مصادر التغليف والطباعة للمنشآت في مصر</span>
          </div>
        </div>
        <div className="rounded-card border border-outline-variant bg-surface-lowest p-6 shadow-[var(--shadow-raised)] sm:p-8">
          <h1 className="sr-only">{mode === "register" ? "إنشاء حساب" : "تسجيل الدخول"}</h1>
          <SignInFlow
            mode={mode}
            onDone={() => {
              signedIn();
              void navigate(next, { replace: true });
            }}
          />
        </div>
        <p className="text-center text-body-sm text-on-surface-variant">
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
      </div>
    </main>
  );
}

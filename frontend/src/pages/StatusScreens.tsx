import { useAuth } from "../auth/AuthProvider";
import { BoxIcon, RefreshIcon } from "../components/icons";
import { Button, Spinner } from "../components/ui";

export function CheckingScreen() {
  return (
    <main className="grid min-h-dvh place-items-center">
      <div className="flex flex-col items-center gap-3 text-on-surface-variant">
        <span className="grid size-11 place-items-center rounded-control bg-primary text-on-primary">
          <BoxIcon size={24} />
        </span>
        <Spinner label="جارٍ التحقق من الجلسة" />
      </div>
    </main>
  );
}

export function UnavailableScreen({ message }: { message?: string }) {
  const { retry } = useAuth();
  return (
    <main className="grid min-h-dvh place-items-center px-4">
      <div className="flex max-w-sm flex-col items-center gap-4 text-center">
        <h1 className="text-headline font-bold">تعذر الوصول إلى Packly</h1>
        <p className="text-body text-on-surface-variant">
          {message ?? "الخدمة غير متاحة مؤقتاً أو الاتصال مقطوع. جلستك لم تنتهِ؛ حاول مرة أخرى بعد لحظات."}
        </p>
        <Button onClick={retry}>
          <RefreshIcon size={18} />
          إعادة المحاولة
        </Button>
      </div>
    </main>
  );
}

import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <div className="flex flex-col items-start gap-3">
      <h1 className="text-headline font-bold">الصفحة غير موجودة</h1>
      <p className="text-body text-on-surface-variant">ربما تغير الرابط، أو ليست لديك صلاحية الوصول إلى هذه الصفحة.</p>
      <Link to="/" className="font-semibold text-primary hover:underline">العودة إلى الرئيسية</Link>
    </div>
  );
}

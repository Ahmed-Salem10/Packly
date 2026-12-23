import { RefreshIcon } from "../../components/icons";
import { Button, buttonClass, Card } from "../../components/ui";
import { whatsappUrl } from "../../lib/contact";

/** Instead of every page of an organization that Packly staff suspended. */
export function SuspendedPage({ reason, onRetry }: { reason: string | null; onRetry: () => void }) {
  return (
    <Card className="flex max-w-xl flex-col gap-4 p-6">
      <h1 className="text-headline font-bold">حساب المنشأة موقوف</h1>
      <p className="text-body text-on-surface-variant">أوقف فريق Packly هذا الحساب. بياناتك محفوظة ولم يُحذف منها شيء.</p>
      {reason && (
        <p className="rounded-control bg-surface-low px-3 py-2 text-body whitespace-pre-wrap break-words">
          <span className="font-semibold">السبب: </span>
          {reason}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <a
          href={whatsappUrl("أهلًا، حساب منشأتي على Packly موقوف ومحتاج مساعدة")}
          target="_blank"
          rel="noopener noreferrer"
          className={buttonClass("primary")}
        >
          كلّمنا على واتساب
        </a>
        <Button variant="secondary" onClick={onRetry}>
          <RefreshIcon size={16} />
          تحديث
        </Button>
      </div>
    </Card>
  );
}

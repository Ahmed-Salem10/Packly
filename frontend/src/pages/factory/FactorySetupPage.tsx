import { Link } from "react-router";
import { Checklist } from "../../components/Checklist";
import { buttonClass, Card, Notice } from "../../components/ui";
import { ITEM_LABEL, ITEM_SCREEN } from "../../features/factory/labels";
import { useOverview } from "../../features/factory/queries";
import { useOrgDetail } from "../organizations/OrgLayout";
import { FactoryOnly, LoadError, LoadingCard, PageTitle } from "./common";

const STEPS = [
  { key: "basics", title: "البيانات الأساسية", text: "اسم المصنع والمحافظة ورقم الواتساب والنوع.", screen: "profile" },
  { key: "capability", title: "المنتجات والخدمات", text: "أضف منتجاً أو خدمة واحدة على الأقل.", screen: "products" },
  { key: "coverage", title: "مناطق التوصيل", text: "حدد المحافظات التي توصّل إليها.", screen: "profile" },
  { key: "documents", title: "المستندات والإرسال", text: "ارفع المستندات المطلوبة ثم أرسل طلب التوثيق (للمالك).", screen: "verification" },
] as const;

/** Onboarding (J1): the required items, in order, each linking to its screen. */
export function FactorySetupPage() {
  return (
    <FactoryOnly>
      <Setup />
    </FactoryOnly>
  );
}

function Setup() {
  const { organization: org } = useOrgDetail();
  const overview = useOverview(org.id);
  const base = `/o/${org.id}/factory`;
  if (overview.isPending) return <LoadingCard label="جارٍ تحميل خطوات الإعداد" />;
  if (overview.isError) return <LoadError error={overview.error} onRetry={() => void overview.refetch()} />;
  const done = new Map(overview.data.completeness.map((i) => [i.item, i.done]));
  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <PageTitle title="إعداد المصنع" description="أكمل هذه الخطوات ليصبح ملفك جاهزاً لطلب التوثيق." />
      {overview.data.ready_to_submit && (
        <Notice tone="success">اكتملت العناصر المطلوبة. يمكن للمالك الآن إرسال طلب التوثيق.</Notice>
      )}
      <ol className="flex flex-col gap-3">
        {STEPS.map((step, i) => {
          // Documents are attached at submission, so that step is never "done" here.
          const complete = step.key !== "documents" && done.get(step.key) === true;
          return (
            <li key={step.key}>
              <Card className="flex flex-wrap items-center justify-between gap-3 p-5">
                <div className="flex items-start gap-3">
                  <span className="grid size-8 shrink-0 place-items-center rounded-full bg-primary-container text-label font-bold text-on-primary-container">
                    {i + 1}
                  </span>
                  <div className="flex flex-col gap-0.5">
                    <h2 className="text-label font-bold">
                      {step.title}
                      {complete && <span className="ms-2 text-label-sm text-success">(مكتمل)</span>}
                    </h2>
                    <p className="text-body-sm text-on-surface-variant">{step.text}</p>
                  </div>
                </div>
                <Link to={`${base}/${step.screen}`} className={buttonClass(complete ? "secondary" : "primary")}>
                  {complete ? "مراجعة" : "ابدأ"}
                  <span className="sr-only">: {step.title}</span>
                </Link>
              </Card>
            </li>
          );
        })}
      </ol>
      <Card className="p-6">
        <h2 className="mb-3 text-title font-bold">كل العناصر</h2>
        <Checklist
          label="عناصر ملف المصنع"
          items={overview.data.completeness.map((i) => ({
            key: i.item,
            label: ITEM_LABEL[i.item] ?? i.item,
            done: i.done,
            required: i.required,
            to: `${base}/${ITEM_SCREEN[i.item] ?? "profile"}`,
          }))}
        />
      </Card>
    </div>
  );
}

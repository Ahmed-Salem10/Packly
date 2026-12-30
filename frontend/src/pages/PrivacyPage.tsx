import { useEffect, type ReactNode } from "react";
import { Link } from "react-router";
import { BrandLockup } from "../components/BrandLogo";
import { WHATSAPP_URL } from "../lib/contact";

/** `/privacy`: public. What it says must stay true of the running service. */
export function PrivacyPage() {
  useEffect(() => {
    const previous = document.title;
    document.title = "سياسة الخصوصية | Packly";
    return () => {
      document.title = previous;
    };
  }, []);
  return (
    <div className="min-h-dvh bg-surface-lowest text-on-surface">
      <header className="border-b border-outline-variant">
        <div className="mx-auto flex h-18 max-w-[48rem] items-center px-4 sm:px-6">
          <Link to="/" aria-label="Packly، الصفحة الرئيسية" className="rounded-control">
            <BrandLockup />
          </Link>
        </div>
      </header>
      <main className="mx-auto flex max-w-[48rem] flex-col gap-9 px-4 pb-28 pt-10 sm:px-6">
        <div className="flex flex-col gap-2">
          <h1 className="text-[1.75rem] font-bold text-navy">سياسة الخصوصية</h1>
          <p className="text-body-sm text-on-surface-variant">آخر تحديث: 30 ديسمبر 2026</p>
          <p className="text-[1.0625rem] leading-8">
            الصفحة دي بتشرح البيانات اللي Packly بيجمعها منك، وبيستخدمها في إيه، ومين بيشوفها.
          </p>
        </div>
        <Section title="البيانات اللي بنجمعها">
          <li>بيانات الحساب: الاسم، البريد الإلكتروني، ورقم الموبايل لو كتبته.</li>
          <li>كلمة المرور بنحفظها مشفّرة بطريقة لا تسمح لنا ولا لغيرنا بقراءتها.</li>
          <li>لو دخلت بحساب Google: اسمك وبريدك ورقم تعريف حسابك عند Google فقط. مش بنشوف كلمة مرور Google ولا رسائلك.</li>
          <li>بيانات المنشأة: الاسم والنوع والعنوان، وبيانات المصنع ومنتجاته وصوره ومستندات التوثيق اللي بترفعها.</li>
          <li>بيانات الشغل على المنصة: طلبات عروض الأسعار، والعروض، والأوردرات، والرسائل بين المشتري والمصنع على أمر الشراء، والملفات المرفقة بيها. اسم المسؤول ورقمه في طلب السعر بيظهروا للمصنع اللي اخترته بس، وبعد ما يأكّد أمر الشراء.</li>
          <li>خطوات استخدام الموقع: الصفحات اللي فتحتها والأزرار المهمة، زي بداية طلب سعر أو إرساله. مش بنسجّل فيها اسمك ولا بريدك ولا اللي كتبته.</li>
          <li>بيانات فنية لازمة للتشغيل والحماية، زي عنوان الإنترنت (IP) ووقت الاستخدام وسجل العمليات المهمة.</li>
        </Section>
        <Section title="بنستخدمها في إيه">
          <li>تشغيل حسابك وتوصيل طلبات المشترين بالمصانع وعروض المصانع بالمشترين.</li>
          <li>توثيق المصانع ومراجعة مستنداتها.</li>
          <li>إرسال أكواد التأكيد والتنبيهات المتعلقة بحسابك وطلباتك.</li>
          <li>نعرف الناس بتستخدم الموقع إزاي ونحسّنه.</li>
          <li>حماية المنصة ومنع إساءة الاستخدام، والرد عليك لما تطلب مساعدة.</li>
        </Section>
        <Section title="مين بيشوف بياناتك">
          <li>أعضاء منشأتك، كل واحد حسب صلاحيته.</li>
          <li>الطرف التاني في الشغل: المصنع بيشوف الطلب اللي اتدعى ليه، والمشتري بيشوف العرض اللي اتقدم له.</li>
          <li>المشترون المسجلون بيشوفوا صفحة المصنع في دليل المصانع: بياناته ومنتجاته وصور معرضه، من غير رقمه ولا عنوانه.</li>
          <li>المحادثة على أمر الشراء ظاهرة لفريق المشتري وفريق المصنع.</li>
          <li>فريق Packly عند الحاجة للتوثيق أو الدعم.</li>
          <li>
            إدارة Packly بتتابع الشغل على المنصة: الطلبات والعروض المبعوتة وأوامر الشراء وقيمتها، وأسماء التصميمات والملفات.
            المسودة اللي لسه ما اتبعتتش بيظهر منها عنوانها وتاريخها بس.
          </li>
          <li>إدارة Packly ممكن تراجع محادثة أمر شراء وملفاتها لو حصلت مشكلة أو شكوى، وكل مراجعة بتتسجل.</li>
          <li>شركات بتشغّل لنا الخدمة، زي استضافة السيرفر والنسخ الاحتياطي وإرسال البريد، وGoogle لو اخترت الدخول بحسابها. ممكن تكون سيرفراتها خارج مصر.</li>
          <li>Google، عن طريق Google Tag Manager وأدوات قياس الاستخدام: بتوصلها خطوات استخدام الموقع، وعنوان الإنترنت (IP) ونوع الجهاز والمتصفح.</li>
          <li>الجهات الرسمية لو القانون ألزمنا بذلك.</li>
          <li className="font-semibold">مش بنبيع بياناتك، ومفيش إعلانات على المنصة.</li>
        </Section>
        <Section title="الكوكيز">
          <li>كوكيز ضرورية، عشان تفضل مسجّل دخولك ولحماية الدخول.</li>
          <li>كوكيز قياس من Google، عشان نعرف عدد الزوار والصفحات اللي بيستخدموها. تقدر تمنعها من إعدادات المتصفح والموقع هيفضل شغال. مفيش كوكيز إعلانات.</li>
        </Section>
        <Section title="بنحتفظ بالبيانات قد إيه">
          <li>طول ما حسابك شغال، وبعدها بالقدر اللازم لحفظ سجلات الطلبات والأوردرات أو لما يتطلبه القانون.</li>
          <li>النسخ الاحتياطية ممكن تفضل فيها نسخة من البيانات لفترة بعد حذفها من المنصة.</li>
        </Section>
        <Section title="حقوقك">
          <li>تقدر تطلب نسخة من بياناتك أو تصحيحها أو حذفها. ممكن نطلب منك إثبات إن الحساب بتاعك.</li>
          <li>سجلات الأوردرات اللي ليها طرف تاني ممكن نحتفظ بيها حتى بعد حذف حسابك.</li>
        </Section>
        <section className="flex flex-col gap-2">
          <h2 className="text-title font-bold text-navy">تواصل معانا</h2>
          <p className="text-[1.0625rem] leading-8">
            لأي سؤال أو طلب بخصوص بياناتك،{" "}
            <a href={WHATSAPP_URL} target="_blank" rel="noopener noreferrer" className="font-semibold text-primary underline underline-offset-4">
              كلّمنا على واتساب
            </a>
            . ولو غيّرنا السياسة دي هنحدّث التاريخ اللي فوق.
          </p>
        </section>
      </main>
    </div>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-2.5">
      <h2 className="text-title font-bold text-navy">{title}</h2>
      <ul className="flex list-disc flex-col gap-1.5 ps-5 text-[1.0625rem] leading-8 marker:text-primary">{children}</ul>
    </section>
  );
}

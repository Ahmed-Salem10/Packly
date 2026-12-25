import { Suspense, lazy, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import {
  BoxIcon,
  CheckIcon,
  CloseIcon,
  FactoryIcon,
  LayersIcon,
  ListIcon,
  MailIcon,
  MenuIcon,
  ShieldIcon,
} from "../../components/icons";
import { BrandLogo } from "../../components/BrandLogo";
import { cx } from "../../components/ui";
import { useLightOnly } from "../../lib/theme";
import { useInView } from "../../lib/useInView";
import { CategoryCarousel } from "./CategoryCarousel";
import { CategoryArt, FactoryArt } from "./illustrations";
import { useReveal } from "./useReveal";

// The drawing code loads only when the visitor comes near it.
const BrandDemo = lazy(() => import("./BrandDemo"));

/** The hero's packaging photograph, cut out of the Packly showcase image
 *  (transparent background; the WebP is the same image, smaller). */
const HERO_IMAGE = "/images/landing/hero/packly-hero-packaging";

/**
 * `/` for signed-out visitors (Protected renders it): what Packly is, the
 * packaging types it sources, how a request works, and the two ways in
 * (buyers register; factories register and create a factory organization).
 * Every link goes to an existing route or to a section of this page. No
 * number, price, name or rating here describes real marketplace activity:
 * the comparison preview is labelled as an example.
 */

const REGISTER = "/register";
const LOGIN = "/login";
const START = "/start";
// Registration with "factory" already chosen.
const REGISTER_FACTORY = "/register?type=factory";

const NAV = [
  { href: "#top", label: "الرئيسية" },
  { href: "#how", label: "كيف تعمل المنصة" },
  { href: "#categories", label: "فئات التغليف" },
  { href: "#factories", label: "للمصانع" },
  { href: "#about", label: "من نحن" },
];

const STEPS = [
  { icon: ListIcon, title: "حدد احتياجاتك", text: "اختار نوع التغليف والمواصفات والكمية اللي محتاجها." },
  { icon: MailIcon, title: "استقبل عروض المصانع", text: "المصانع المناسبة لطلبك تقدر تبعتلك عروض أسعار." },
  { icon: CheckIcon, title: "قارن واختار", text: "قارن الأسعار والتفاصيل واختار العرض الأنسب ليك." },
];

// Illustrative only (labelled on the page): placeholders, never values.
// No factory name, price, quantity, delivery time or rating is shown.
const EXAMPLE_OFFERS = [{ name: "مصنع (أ)" }, { name: "مصنع (ب)", chosen: true }, { name: "مصنع (ج)" }];
const OFFER_FIELDS = ["سعر القطعة", "أقل كمية للطلب", "مدة التسليم"];

const BENEFITS = [
  { icon: FactoryIcon, title: "مصانع متعددة في مكان واحد", text: "طلبك يوصل للمصانع المناسبة من غير ما تدور على كل واحد." },
  { icon: LayersIcon, title: "عروض قابلة للمقارنة", text: "كل عرض بنفس البنود، فالمقارنة واضحة من أول نظرة." },
  { icon: MailIcon, title: "طلب واحد بدل رسائل كتير", text: "بتكتب المواصفات مرة واحدة بدل ما تتواصل مع كل مصنع لوحده." },
  { icon: ShieldIcon, title: "تجربة منظمة وواضحة", text: "الطلبات والعروض والطلبيات في مكان واحد ومتابعة سهلة." },
];

const primaryCta =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-control bg-gradient-to-l from-[#0561ad] to-primary px-6 text-label font-bold text-on-primary shadow-[0_6px_18px_rgb(6_118_204/0.25)] transition-[filter,box-shadow] duration-200 hover:brightness-110";
const secondaryCta =
  "inline-flex min-h-12 items-center justify-center gap-2 rounded-control border border-outline-variant bg-surface-lowest px-6 text-label font-bold text-navy transition-colors duration-200 hover:border-primary hover:text-primary";

function ArrowStart({ className }: { className?: string }) {
  // Points to the reading direction's end (left in RTL).
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d="M19 12H5m6-6-6 6 6 6" />
    </svg>
  );
}

function Header() {
  const [open, setOpen] = useState(false);
  const menuId = useId();
  return (
    <header className="sticky top-0 z-30 border-b border-outline-variant bg-surface-lowest/95 backdrop-blur supports-[backdrop-filter]:bg-surface-lowest/85">
      <div className="mx-auto flex h-18 max-w-[76rem] items-center gap-6 px-4 sm:px-6">
        <a href="#top" className="rounded-control" aria-label="Packly، الرئيسية">
          <BrandLogo alt="" />
        </a>
        <nav aria-label="أقسام الصفحة" className="hidden flex-1 lg:block">
          <ul className="flex items-center gap-1">
            {NAV.map((item) => (
              <li key={item.href}>
                <a
                  href={item.href}
                  className="rounded-control px-3 py-2 text-label font-semibold text-on-surface-variant transition-colors duration-150 hover:bg-primary-container hover:text-primary"
                >
                  {item.label}
                </a>
              </li>
            ))}
            <li>
              <Link to={START} className="rounded-control px-3 py-2 text-label font-bold text-primary transition-colors duration-150 hover:bg-primary-container">
                شكّل براندك
              </Link>
            </li>
          </ul>
        </nav>
        <div className="ms-auto hidden items-center gap-2 sm:flex">
          <Link to={LOGIN} className="inline-flex min-h-10 items-center rounded-control border border-outline-variant px-4 text-label font-bold text-navy transition-colors duration-150 hover:border-primary hover:text-primary">
            تسجيل الدخول
          </Link>
          <Link to={REGISTER} className="inline-flex min-h-10 items-center rounded-control bg-primary px-4 text-label font-bold text-on-primary transition-colors duration-150 hover:bg-primary-hover">
            إنشاء حساب
          </Link>
        </div>
        <button
          type="button"
          className="ms-auto grid size-11 place-items-center rounded-control text-navy hover:bg-surface-low sm:ms-0 lg:hidden"
          aria-expanded={open}
          aria-controls={menuId}
          aria-label={open ? "إغلاق القائمة" : "فتح القائمة"}
          onClick={() => {
            setOpen((v) => !v);
          }}
        >
          {open ? <CloseIcon size={22} /> : <MenuIcon size={22} />}
        </button>
      </div>
      <div id={menuId} hidden={!open} className="border-t border-outline-variant bg-surface-lowest lg:hidden">
        <nav aria-label="أقسام الصفحة (القائمة)" className="mx-auto max-w-[76rem] px-4 py-3 sm:px-6">
          <ul className="flex flex-col">
            <li>
              <Link to={START} className="block rounded-control px-3 py-3 text-body font-bold text-primary hover:bg-surface-low">
                شكّل براندك
              </Link>
            </li>
            {NAV.map((item) => (
              <li key={item.href}>
                <a
                  href={item.href}
                  onClick={() => {
                    setOpen(false);
                  }}
                  className="block rounded-control px-3 py-3 text-body font-semibold text-navy hover:bg-surface-low"
                >
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
          <div className="mt-3 grid grid-cols-2 gap-2 border-t border-outline-variant pt-3 sm:hidden">
            <Link to={LOGIN} className="inline-flex min-h-11 items-center justify-center rounded-control border border-outline-variant text-label font-bold text-navy">
              تسجيل الدخول
            </Link>
            <Link to={REGISTER} className="inline-flex min-h-11 items-center justify-center rounded-control bg-primary text-label font-bold text-on-primary">
              إنشاء حساب
            </Link>
          </div>
        </nav>
      </div>
    </header>
  );
}

function Hero() {
  return (
    <section aria-labelledby="hero-title" className="relative overflow-hidden bg-gradient-to-b from-surface-lowest to-surface">
      <div className="mx-auto grid max-w-[76rem] items-center gap-8 px-4 pb-10 pt-8 sm:px-6 md:pt-12 lg:grid-cols-[1fr_1.1fr] lg:gap-4 lg:pb-12">
        <div className="flex flex-col items-start gap-6">
          <p className="inline-flex items-center gap-2 rounded-full bg-primary-container px-3.5 py-1.5 text-label-sm font-semibold text-on-primary-container">
            <BoxIcon size={16} />
            طلب واحد، وعروض من أكثر من مصنع
          </p>
          <h1 id="hero-title" className="text-[2rem] font-bold leading-[1.3] text-balance text-navy sm:text-[2.75rem] lg:text-[3.125rem]">
            كل احتياجات التغليف في مكان واحد
            <span className="block text-balance text-primary">واختار العرض الأنسب ليك</span>
          </h1>
          <p className="max-w-[34rem] text-[1.0625rem] leading-8 text-on-surface-variant sm:text-[1.125rem]">
            اطلب احتياجاتك من التغليف مرة واحدة، واستقبل عروض أسعار من مصانع متعددة، وقارن بينها بسهولة.
          </p>
          <div className="flex w-full flex-col gap-3 sm:w-auto sm:flex-row">
            <Link to={REGISTER} className={primaryCta}>
              ابدأ طلب عرض سعر
              <ArrowStart />
            </Link>
            <a href="#categories" className={secondaryCta}>
              استكشف فئات التغليف
            </a>
          </div>
          <p className="flex items-center gap-2 text-body-sm text-on-surface-variant">
            <ShieldIcon size={18} className="text-primary" />
            طلبك مجاني، ومش ملزم باختيار أي عرض.
          </p>
        </div>
        <div data-reveal="" className="relative mx-auto w-full max-w-[38rem]">
          <picture>
            <source srcSet={`${HERO_IMAGE}.webp`} type="image/webp" />
            <img
              src={`${HERO_IMAGE}.png`}
              alt="منتجات تغليف من Packly تشمل علب كرتون وأكياس ورقية وأكواب وأكياس تغليف مرنة وطرود."
              width={1385}
              height={855}
              fetchPriority="high"
              decoding="async"
              className="h-auto w-full object-contain"
            />
          </picture>
          <div className="absolute end-[4%] top-[6%] hidden items-center gap-2.5 rounded-card border border-outline-variant bg-surface-lowest px-3.5 py-2.5 shadow-[var(--shadow-raised)] sm:flex">
            <span className="grid size-9 place-items-center rounded-control bg-primary-container text-primary">
              <FactoryIcon size={18} />
            </span>
            <span className="text-label font-semibold text-navy">طلب واحد لكل المصانع</span>
          </div>
          <div className="absolute -start-[3%] -top-[3%] hidden items-center gap-2.5 rounded-card border border-outline-variant bg-surface-lowest px-3.5 py-2.5 shadow-[var(--shadow-raised)] sm:flex">
            <span className="grid size-9 place-items-center rounded-control bg-primary-container text-primary">
              <LayersIcon size={18} />
            </span>
            <span className="text-label font-semibold text-navy">العروض جنب بعض</span>
          </div>
        </div>
      </div>
    </section>
  );
}

function BrandStarter() {
  const [box, near] = useInView<HTMLDivElement>(true);
  return (
    <section aria-labelledby="starter-title" className="px-4 pb-12 sm:px-6 sm:pb-16">
      <div className="mx-auto grid max-w-[76rem] items-center gap-8 lg:grid-cols-[1fr_1.35fr]">
        <div className="flex flex-col items-start gap-4">
          <h2 id="starter-title" className="text-[2rem] font-bold leading-[1.25] text-balance text-navy sm:text-[2.75rem]">
            عندك فكرة؟ شوفها براند.
          </h2>
          <p className="max-w-[32rem] text-[1.0625rem] leading-8 text-on-surface-variant">
            اكتب اسم مشروعك واختار ستايلك، وشوف اللوجو والألوان على التغليف قدامك. من غير حساب، وتقدر تشاركه مع أصحابك أو تطلبه من المصانع.
          </p>
          <Link to={START} className={primaryCta}>
            جرّب باسم مشروعك
            <ArrowStart />
          </Link>
        </div>
        <div ref={box} className="h-[30rem] rounded-[1.5rem] bg-[#d9502e] sm:h-[32rem]">
          {near && (
            <Suspense fallback={null}>
              <BrandDemo />
            </Suspense>
          )}
        </div>
      </div>
    </section>
  );
}

function SectionHeading({ id, title, sub, center = true }: { id: string; title: string; sub: string; center?: boolean }) {
  return (
    <div className={cx("flex flex-col gap-2", center && "items-center text-center")}>
      <h2 id={id} className="text-[1.75rem] font-bold leading-[1.4] text-navy sm:text-[2rem]">
        {title}
      </h2>
      <p className="text-[1.0625rem] text-on-surface-variant">{sub}</p>
    </div>
  );
}

function HowItWorks() {
  return (
    <section id="how" aria-labelledby="how-title" className="scroll-mt-20 px-4 sm:px-6">
      <div className="mx-auto grid max-w-[76rem] gap-10 rounded-[1.5rem] border border-[#d4e7f8] bg-primary-container/70 px-6 py-10 sm:px-10 lg:grid-cols-[17rem_1fr] lg:items-center">
        <SectionHeading id="how-title" title="إزاي Packly بتشتغل؟" sub="من طلب واحد لحد ما تختار العرض المناسب." center={false} />
        <ol data-reveal="" className="grid gap-8 md:grid-cols-3 md:gap-4">
          {STEPS.map((step, i) => (
            <li key={step.title} className="relative flex flex-col items-center gap-3 text-center">
              <span className="grid size-8 place-items-center rounded-full bg-primary text-label font-bold text-on-primary nums">
                {i + 1}
              </span>
              <span className="grid size-16 place-items-center rounded-card border border-[#cfe3f5] bg-surface-lowest text-primary shadow-[var(--shadow-card)]">
                <step.icon size={28} />
              </span>
              <h3 className="text-title font-bold text-navy">{step.title}</h3>
              <p className="max-w-[16rem] text-body text-on-surface-variant">{step.text}</p>
              {i < STEPS.length - 1 && (
                <ArrowStart className="absolute -end-4 top-[4.5rem] hidden size-6 text-brand md:block" />
              )}
            </li>
          ))}
        </ol>
      </div>
    </section>
  );
}

function CompareOffers() {
  return (
    <section aria-labelledby="compare-title" className="py-12 sm:py-16">
      <div className="mx-auto flex max-w-[76rem] flex-col gap-8 px-4 sm:px-6">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
          <SectionHeading id="compare-title" title="قارن عروض المصانع بسهولة" sub="خلي كل العروض قدامك في مكان واحد." center={false} />
          <p className="inline-flex items-center gap-2 self-start rounded-full border border-[#f3d39b] bg-warning-container px-3.5 py-1.5 text-label-sm font-semibold text-on-warning-container sm:self-auto">
            مثال توضيحي لطريقة مقارنة العروض
          </p>
        </div>
        <ul data-reveal="" className="grid gap-4 md:grid-cols-3" aria-describedby="compare-note">
          {EXAMPLE_OFFERS.map((offer) => (
            <li
              key={offer.name}
              className={cx(
                "relative flex flex-col gap-4 rounded-card border bg-surface-lowest p-5",
                offer.chosen ? "border-primary shadow-[0_8px_28px_rgb(6_118_204/0.12)]" : "border-outline-variant",
              )}
            >
              {offer.chosen && (
                <span className="absolute inset-x-0 -top-3 mx-auto w-fit rounded-full bg-primary px-3 py-0.5 text-label-sm font-bold text-on-primary">
                  العرض اللي اخترته
                </span>
              )}
              <div className="flex items-center gap-2.5">
                <span className="grid size-9 place-items-center rounded-control bg-surface-low text-on-surface-variant">
                  <FactoryIcon size={18} />
                </span>
                <span className="text-title font-bold text-navy">{offer.name}</span>
              </div>
              <div className="flex items-center gap-4">
                <span className="grid h-24 w-28 shrink-0 place-items-center rounded-control bg-gradient-to-b from-[#eaf4ff] to-[#f6fbff] p-2">
                  <CategoryArt code="box" />
                </span>
                <dl className="flex flex-1 flex-col gap-2.5 text-body">
                  {OFFER_FIELDS.map((field, n) => (
                    <div key={field} className="flex flex-col gap-1">
                      <dt className="text-body-sm text-on-surface-variant">{field}</dt>
                      <dd>
                        <span className="sr-only">يحدده المصنع في عرضه</span>
                        <span
                          aria-hidden="true"
                          className={cx("block h-2.5 rounded-full bg-[#dbe9f6]", n === 0 ? "w-24" : n === 1 ? "w-20" : "w-16")}
                        />
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>
              <span
                aria-hidden="true"
                className={cx(
                  "mt-auto grid h-10 place-items-center rounded-control text-label font-bold",
                  offer.chosen ? "bg-primary text-on-primary" : "bg-surface-low text-on-surface-variant",
                )}
              >
                {offer.chosen ? "تم الاختيار" : "اختيار العرض"}
              </span>
            </li>
          ))}
        </ul>
        <div className="flex flex-col items-start justify-between gap-4 rounded-card border border-outline-variant bg-surface-lowest px-5 py-4 sm:flex-row sm:items-center">
          <p id="compare-note" className="text-body text-on-surface-variant">
            الشكل ده للتوضيح فقط، ومفيهوش أسعار أو كميات أو مواعيد حقيقية. لما تبعت طلبك، هتشوف عروض المصانع الفعلية جنب بعض بنفس الطريقة.
          </p>
          <Link to={REGISTER} className={cx(primaryCta, "shrink-0")}>
            ابدأ طلب عرض سعر
          </Link>
        </div>
      </div>
    </section>
  );
}

function Benefits() {
  return (
    <section aria-labelledby="benefits-title" className="px-4 sm:px-6">
      <h2 id="benefits-title" className="sr-only">
        ليه Packly
      </h2>
      <ul className="mx-auto grid max-w-[76rem] gap-px overflow-hidden rounded-card border border-outline-variant bg-outline-variant sm:grid-cols-2 lg:grid-cols-4">
        {BENEFITS.map((b) => (
          <li key={b.title} className="flex items-start gap-3.5 bg-surface-low px-5 py-5">
            <span className="grid size-11 shrink-0 place-items-center rounded-control bg-surface-lowest text-primary shadow-[var(--shadow-card)]">
              <b.icon size={22} />
            </span>
            <span className="flex flex-col gap-1">
              <span className="text-label font-bold text-navy">{b.title}</span>
              <span className="text-body-sm text-on-surface-variant">{b.text}</span>
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

function FactoryBanner() {
  return (
    <section id="factories" aria-labelledby="factories-title" className="scroll-mt-20 px-4 py-12 sm:px-6 sm:py-16">
      <div className="relative mx-auto grid max-w-[76rem] items-center gap-6 overflow-hidden rounded-[1.5rem] bg-gradient-to-l from-[#0561ad] via-[#0789e8] to-[#25b5ea] px-6 py-10 sm:px-10 lg:grid-cols-[1fr_auto_1fr]">
        <div className="flex flex-col gap-3">
          <h2 id="factories-title" className="text-[1.75rem] font-bold leading-[1.4] text-on-primary sm:text-[2rem]">
            عندك مصنع تغليف؟
          </h2>
          <p className="max-w-[28rem] text-[1.0625rem] leading-8 text-on-primary">
            انضم إلى Packly ووصل لعملاء جدد مهتمين بخدماتك.
          </p>
        </div>
        <Link
          to={REGISTER_FACTORY}
          className="inline-flex min-h-12 items-center justify-center gap-2 justify-self-start rounded-control bg-surface-lowest px-6 text-label font-bold text-primary shadow-[0_6px_18px_rgb(16_37_68/0.18)] transition-colors duration-200 hover:bg-primary-container"
        >
          سجل مصنعك الآن
          <ArrowStart />
        </Link>
        <FactoryArt className="hidden h-auto w-full max-w-[26rem] justify-self-end lg:block" />
      </div>
    </section>
  );
}

function About() {
  return (
    <section id="about" aria-labelledby="about-title" className="scroll-mt-20 border-t border-outline-variant bg-surface-lowest py-14">
      <div className="mx-auto grid max-w-[76rem] gap-6 px-4 sm:px-6 md:grid-cols-[17rem_1fr]">
        <h2 id="about-title" className="text-[1.5rem] font-bold text-navy">
          من نحن
        </h2>
        <div className="flex max-w-[44rem] flex-col gap-3 text-[1.0625rem] leading-8 text-on-surface-variant">
          <p>
            Packly منصة لمصادر التغليف والطباعة للمنشآت في مصر. بتجمع طلبات المشترين ومصانع التغليف في مكان واحد: المشتري
            يكتب طلبه مرة واحدة، والمصانع المناسبة تقدم عروضها، والمقارنة والاختيار يتموا جوه المنصة.
          </p>
          <p>المصانع على Packly بتعرض قدراتها ومنتجاتها، وفيه خطوات توثيق للمصانع جوه المنصة.</p>
        </div>
      </div>
    </section>
  );
}

function Footer() {
  return (
    <footer className="border-t border-outline-variant bg-surface">
      <div className="mx-auto grid max-w-[76rem] gap-10 px-4 py-12 sm:px-6 md:grid-cols-[1.4fr_1fr_1fr]">
        <div className="flex flex-col items-start gap-3">
          <BrandLogo alt="Packly" />
          <p className="max-w-[22rem] text-body text-on-surface-variant">
            شريكك في مصادر التغليف: طلب واحد، عروض من مصانع متعددة، ومقارنة واضحة.
          </p>
        </div>
        <nav aria-labelledby="footer-links">
          <h2 id="footer-links" className="mb-3 text-label font-bold text-navy">
            روابط سريعة
          </h2>
          <ul className="flex flex-col gap-2 text-body">
            {NAV.slice(1).map((item) => (
              <li key={item.href}>
                <a href={item.href} className="text-on-surface-variant hover:text-primary">
                  {item.label}
                </a>
              </li>
            ))}
          </ul>
        </nav>
        <nav aria-labelledby="footer-account">
          <h2 id="footer-account" className="mb-3 text-label font-bold text-navy">
            حسابك
          </h2>
          <ul className="flex flex-col gap-2 text-body">
            <li>
              <Link to={LOGIN} className="text-on-surface-variant hover:text-primary">
                تسجيل الدخول
              </Link>
            </li>
            <li>
              <Link to={REGISTER} className="text-on-surface-variant hover:text-primary">
                إنشاء حساب
              </Link>
            </li>
            <li>
              <Link to={REGISTER_FACTORY} className="text-on-surface-variant hover:text-primary">
                تسجيل مصنع
              </Link>
            </li>
            <li>
              <Link to="/privacy" className="text-on-surface-variant hover:text-primary">
                سياسة الخصوصية
              </Link>
            </li>
          </ul>
        </nav>
      </div>
      <div className="border-t border-outline-variant">
        <p className="mx-auto max-w-[76rem] px-4 pb-20 pt-5 text-body-sm text-on-surface-variant sm:px-6">
          © <span className="nums">{new Date().getFullYear()}</span> Packly
        </p>
      </div>
    </footer>
  );
}

const TITLE = "Packly | كل احتياجات التغليف في مكان واحد";

export function LandingPage() {
  useLightOnly();
  const main = useRef<HTMLElement>(null);
  useReveal(main);
  useEffect(() => {
    const previous = document.title;
    document.title = TITLE;
    return () => {
      document.title = previous;
    };
  }, []);
  return (
    <div id="top" className="min-h-dvh bg-surface-lowest text-on-surface">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-50 focus:rounded-control focus:bg-surface-lowest focus:px-4 focus:py-2">
        تخطي إلى المحتوى
      </a>
      <Header />
      <main id="main" ref={main}>
        <Hero />
        <BrandStarter />
        <CategoryCarousel />
        <HowItWorks />
        <CompareOffers />
        <Benefits />
        <FactoryBanner />
        <About />
      </main>
      <Footer />
    </div>
  );
}

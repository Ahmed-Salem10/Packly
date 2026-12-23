import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import { CATEGORY_CARDS, imageSrc, type CategoryCard } from "./categoryImages";

/**
 * One compact horizontal row of packaging cards under the hero: a product
 * photograph, the packaging type's name below. Native horizontal scrolling
 * (touch swipe, trackpad, keyboard focus) with scroll snapping; the two
 * round buttons page by about one view. Works in RTL: "next" moves toward the
 * reading direction's end, whatever sign the browser gives scrollLeft.
 */

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
}

function Chevron({ pointsTo }: { pointsTo: "left" | "right" }) {
  return (
    <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
      <path d={pointsTo === "left" ? "m15 18-6-6 6-6" : "m9 18 6-6-6-6"} />
    </svg>
  );
}

function Card({ item }: { item: CategoryCard }) {
  return (
    <Link to="/register" className="group flex flex-col gap-2 rounded-card focus-visible:outline-offset-4">
      <span className="block aspect-square overflow-hidden rounded-card bg-[#f3f4f6] transition-shadow duration-200 group-hover:shadow-[var(--shadow-raised)] motion-reduce:transition-none">
        <img
          src={imageSrc(item)}
          alt=""
          width={400}
          height={400}
          loading="lazy"
          decoding="async"
          draggable={false}
          className="size-full select-none object-cover"
        />
      </span>
      <span className="px-0.5 text-[0.9375rem] font-bold leading-6 text-navy transition-colors duration-200 group-hover:text-primary motion-reduce:transition-none">
        {item.label}
      </span>
    </Link>
  );
}

export function CategoryCarousel() {
  const listId = useId();
  const listRef = useRef<HTMLUListElement>(null);
  const [atStart, setAtStart] = useState(true);
  const [atEnd, setAtEnd] = useState(false);

  const measure = useCallback(() => {
    const list = listRef.current;
    if (!list) return;
    // RTL scrollLeft is 0 at the start and negative toward the end (or
    // positive in older engines): the distance travelled is its magnitude.
    const travelled = Math.abs(list.scrollLeft);
    const room = list.scrollWidth - list.clientWidth;
    setAtStart(travelled <= 1);
    setAtEnd(room <= 1 || travelled >= room - 1);
  }, []);

  useEffect(() => {
    const list = listRef.current;
    if (!list) return;
    measure();
    list.addEventListener("scroll", measure, { passive: true });
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    observer?.observe(list);
    return () => {
      list.removeEventListener("scroll", measure);
      observer?.disconnect();
    };
  }, [measure]);

  const page = (toEnd: boolean) => {
    const list = listRef.current;
    if (!list) return;
    const rtl = getComputedStyle(list).direction === "rtl";
    const step = Math.max(list.clientWidth * 0.8, 200);
    // Toward the end is leftward in RTL, rightward in LTR.
    const sign = (toEnd ? 1 : -1) * (rtl ? -1 : 1);
    list.scrollBy({ left: sign * step, behavior: prefersReducedMotion() ? "auto" : "smooth" });
  };

  const control =
    "grid size-10 place-items-center rounded-full border border-outline-variant bg-surface-lowest text-navy shadow-[0_1px_3px_rgb(16_37_68/0.08)] transition-colors duration-200 hover:border-primary hover:text-primary disabled:cursor-default disabled:border-outline-variant disabled:text-on-surface-variant/40 disabled:shadow-none motion-reduce:transition-none";

  return (
    <section id="categories" aria-labelledby="categories-title" className="scroll-mt-20 bg-surface-lowest py-6 sm:py-8">
      <div className="mx-auto flex max-w-[76rem] flex-col gap-4 px-4 sm:px-6">
        <div className="flex items-center justify-between gap-4">
          <h2 id="categories-title" className="text-title font-bold text-navy sm:text-[1.25rem]">
            استكشف فئات التغليف
          </h2>
          <div className="flex items-center gap-2">
            {/* RTL: "previous" sits toward the start (right) and points right. */}
            <button type="button" className={control} aria-controls={listId} aria-label="الفئات السابقة" disabled={atStart} onClick={() => {
              page(false);
            }}>
              <Chevron pointsTo="right" />
            </button>
            <button type="button" className={control} aria-controls={listId} aria-label="الفئات التالية" disabled={atEnd} onClick={() => {
              page(true);
            }}>
              <Chevron pointsTo="left" />
            </button>
          </div>
        </div>
        <ul
          id={listId}
          ref={listRef}
          className="-mx-4 flex snap-x snap-mandatory scroll-px-4 gap-2.5 overflow-x-auto overscroll-x-contain px-4 pb-2 [scrollbar-width:none] sm:-mx-6 sm:scroll-px-6 sm:gap-3 sm:px-6 [&::-webkit-scrollbar]:hidden"
        >
          {CATEGORY_CARDS.map((item) => (
            <li key={item.id} className="w-[34vw] max-w-[10rem] shrink-0 snap-start sm:w-[10.5rem] sm:max-w-none lg:w-[11.75rem]">
              <Card item={item} />
            </li>
          ))}
        </ul>
      </div>
    </section>
  );
}

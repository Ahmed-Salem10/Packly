import type { ReactNode } from "react";
import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useAuth } from "../../auth/AuthProvider";
import { BrandLockup } from "../../components/BrandLogo";
import { cx } from "../../components/ui";
import type { Brand } from "../../features/brand/draft";
import { SAVE_PATH, keepBrand, readBrand } from "../../features/brand/draft";
import { iconOf } from "../../features/brand/icons";
import type { PackCode } from "../../features/brand/packs";
import { GROUPS, PACKS, SELLS, packsFor } from "../../features/brand/packs";
import { drawGround, modelOf } from "../../features/brand/render";
import { drawPlace, placesOf, setOf } from "../../features/brand/set";
import { SPRING, calm, confetti, fitCanvas, play } from "../../features/brand/stage";
import type { Look } from "../../features/brand/starter";
import {
  MARKS, QUANTITIES, START, STEPS, STYLES, choiceOf, drawMark, facesOf, fontName, lookOf, packaging, shareFile, surprise,
} from "../../features/brand/starter";
import { dressed, readable, worldOf } from "../../features/brand/world";
import { saveFile } from "../../features/designs/exportDesign";
import { fontOf, loadFonts } from "../../features/designs/fonts";
import { contrast } from "../../features/designs/model";
import { useDarkOnly } from "../../lib/theme";
import { Picture, useArea } from "../tools/Picture";
import { BrandStage } from "./BrandStage";

const spring = "transition-[transform,background-color,color,border-color] duration-300 ease-[cubic-bezier(.34,1.56,.64,1)] active:scale-[.94] active:duration-75";
const go = cx(spring, "inline-flex min-h-14 flex-1 basis-32 items-center justify-center whitespace-nowrap rounded-full bg-primary px-4 text-title font-bold text-on-primary hover:scale-[1.02] hover:bg-primary-hover");
const quiet = cx(spring, "inline-flex min-h-14 items-center justify-center rounded-full border-[1.5px] border-outline whitespace-nowrap px-3.5 text-label font-bold hover:scale-[1.02] hover:border-primary");
const order = (step: Brand["step"]) => STEPS.findIndex(([s]) => s === step);
const number = new Intl.NumberFormat("en-US");

/**
 * `/start`: a name, what it sells and a style become a brand on packaging.
 * Open to everyone; nothing leaves the device until it is saved to an account.
 */
export function StartPage() {
  useDarkOnly();
  const { status } = useAuth();
  const navigate = useNavigate();
  const [brand, setBrand] = useState<Brand>(() => readBrand() ?? START);
  const [paused, setPaused] = useState(false);
  const [error, setError] = useState<"name" | "quantity" | null>(null);
  const [fonts, setFonts] = useState(0);
  const section = useRef<HTMLElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const nameField = useRef<HTMLInputElement>(null);
  const shownStep = useRef(brand.step);
  const look = lookOf(brand);
  const group = useMemo(() => setOf(brand.sells), [brand.sells]);
  const set = (change: Partial<Brand>) => {
    setError(null);
    setBrand((b) => ({ ...b, ...change }));
  };

  useEffect(() => {
    const previous = document.title;
    document.title = "شكّل براندك | Packly";
    return () => { document.title = previous; };
  }, []);
  useEffect(() => { keepBrand(brand); }, [brand]);

  // The four looks and the lettering choices use every font of the style.
  const script = facesOf(brand).join();
  useEffect(() => {
    let live = true;
    void loadFonts([0, 1, 2, 3].map((i) => packaging(lookOf(brand, choiceOf(i, 0, brand)), "box"))).then(() => { if (live) setFonts((n) => n + 1); });
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only another set of fonts matters
  }, [script]);

  // A new step slides in from its side, and is where reading continues.
  useLayoutEffect(() => {
    const el = section.current;
    const from = shownStep.current;
    if (!el || from === brand.step) return;
    shownStep.current = brand.step;
    const side = order(brand.step) > order(from) ? -44 : 44;
    window.scrollTo(0, 0);
    if (panel.current) panel.current.scrollTop = 0;
    el.querySelector("h1")?.focus({ preventScroll: true });
    [...el.children].forEach((child, i) => {
      play(child, [{ transform: `translateX(${side}px)`, opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 420, delay: i * 45, easing: "cubic-bezier(.2,.8,.2,1)" });
    });
    if (brand.step === "share") confetti([look.base, look.accent, look.ink, look.stage]);
  }, [brand.step, look]);

  const save = (ask: boolean) => {
    if (!brand.name.trim()) {
      set({ step: "idea" });
      setError("name");
      // The field appears with the step.
      requestAnimationFrame(() => { nameField.current?.focus(); });
      return;
    }
    if (ask && brand.quantity === null) {
      setError("quantity");
      return;
    }
    keepBrand(ask ? brand : { ...brand, quantity: null });
    void navigate(status === "signed_in" ? SAVE_PATH : `/register?type=buyer&next=${encodeURIComponent(SAVE_PATH)}`);
  };

  return (
    <div
      style={dressed(worldOf(look))}
      className="relative flex min-h-dvh flex-col overflow-x-clip bg-surface-lowest text-on-surface wide:h-dvh wide:flex-row-reverse wide:overflow-hidden [@media(min-height:32rem)]:h-dvh [@media(min-height:32rem)]:overflow-hidden"
    >
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:start-3 focus:top-3 focus:z-50 focus:rounded-control focus:bg-surface-lowest focus:px-4 focus:py-2">
        تخطي إلى المحتوى
      </a>
      {/* On a phone the share picture takes the packaging's place. */}
      <BrandStage
        look={look}
        pack={brand.pack}
        set={brand.set ? group : null}
        onPick={(pack) => { set({ pack, set: false }); }}
        paused={paused}
        onPause={brand.set ? undefined : setPaused}
        head={52}
        className={cx("h-[47svh] shrink-0 pb-6 wide:flex wide:h-auto wide:min-w-0 wide:flex-1 wide:pb-0", brand.step === "share" && "hidden")}
      >
        <span aria-hidden="true" className="absolute inset-x-0 -bottom-px h-6 rounded-t-[1.75rem] bg-surface-lowest transition-colors duration-500 wide:hidden" />
      </BrandStage>
      {/* Not positioned, so that on a phone the header can sit on the wall. */}
      <div ref={panel} className={cx("z-[1] flex min-h-0 flex-1 scroll-pb-24 flex-col gap-4 overflow-y-auto bg-surface-lowest px-4 transition-colors duration-500 [scrollbar-width:thin] wide:w-[27rem] wide:flex-none wide:px-7 wide:pt-5", brand.step === "share" && "pt-16")}>
        <header className={cx("absolute inset-x-4 top-2 z-10 flex items-center justify-between gap-4 wide:static wide:[--color-navy:var(--color-on-surface)] wide:[--head:var(--color-on-surface)]", brand.step === "share" ? "[--head:var(--color-on-surface)]" : "[--color-navy:var(--on-wall)] [--head:var(--on-wall)]")}>
          <Link to="/" className="rounded-control" aria-label="Packly، الرئيسية"><BrandLockup /></Link>
          <Link to={status === "signed_in" ? "/" : "/login"} className="inline-flex min-h-11 items-center text-label font-semibold text-[var(--head)] underline-offset-4 hover:underline">
            {status === "signed_in" ? "حسابي" : "تسجيل الدخول"}
          </Link>
        </header>
        <nav aria-label="الخطوات" className="flex gap-6">
          {STEPS.map(([step, name]) => (
            <button key={step} type="button" aria-current={brand.step === step ? "step" : undefined} onClick={() => { set({ step }); }} className={cx("min-h-11 border-b-[3px] text-label font-bold transition-colors", brand.step === step ? "border-on-surface" : "border-transparent text-on-surface-variant hover:text-on-surface")}>
              {name}
            </button>
          ))}
        </nav>
        <main id="main" className="flex flex-1 flex-col">
          {brand.step === "idea" && (
            <Step ref={section} title="عندك فكرة؟ شوفها براند." quietly>
              <div className="flex flex-col gap-1.5">
                <label htmlFor="brand-name" className="text-label font-bold">اسم مشروعك</label>
                <input
                  ref={nameField}
                  id="brand-name"
                  type="text"
                  maxLength={18}
                  autoComplete="off"
                  placeholder="مثلًا: وهج"
                  value={brand.name}
                  aria-invalid={error === "name"}
                  aria-describedby={error === "name" ? "brand-name-error" : undefined}
                  onChange={(e) => { set({ name: e.target.value }); }}
                  style={{ font: fontOf(look.face, true, brand.name.length > 10 ? 26 : 38) }}
                  className="h-16 w-full rounded-none border-b-[3px] border-on-surface bg-transparent px-1 caret-primary placeholder:text-on-surface-variant"
                />
                {error === "name" && <p id="brand-name-error" className="text-body text-error">اكتب اسم مشروعك الأول، عشان نحفظ البراند بيه.</p>}
              </div>
              <Trades value={brand.sells} onPick={(sells) => { set({ sells, pack: SELLS[sells].packs[0] ?? brand.pack, set: true }); }} />
              <Styles value={brand.style} color={brand.color} onPick={(style) => { set({ style, first: 0, round: 0, pick: 0, ...choiceOf(0, 0, { style, first: 0 }) }); }} />
              <Swatches legend="لونك إيه؟" style={brand.style} value={brand.color} onPick={(first) => { set({ first, round: 0, pick: 0, ...choiceOf(0, 0, { style: brand.style, first }), font: brand.font }); }} />
              <Packs key={brand.sells} look={look} sells={brand.sells} group={group} value={brand.set ? null : brand.pack} fonts={fonts} onPick={(pack) => { set(pack ? { pack, set: false } : { set: true }); }} />
              <Actions>
                <button type="button" className={go} onClick={() => { set({ step: "looks" }); }}>وريني الأشكال</button>
                <button type="button" className={quiet} onClick={() => { set(surprise(brand)); }}>فاجئني</button>
              </Actions>
            </Step>
          )}
          {brand.step === "looks" && (
            <Step ref={section} title="أنهي واحد شبهك؟" text="اختار الأقرب ليك، وبعدها تقدر تغيّر فيه براحتك.">
              <div role="group" aria-label="الأشكال" className="grid grid-cols-2 gap-3">
                {[0, 1, 2, 3].map((i) => (
                  <LookCard
                    key={`${brand.round}-${i}`}
                    index={i}
                    look={lookOf(brand, choiceOf(i, brand.round, brand))}
                    pack={brand.pack}
                    fonts={fonts}
                    chosen={brand.pick === i}
                    onPick={() => { set({ pick: i, ...choiceOf(i, brand.round, brand) }); }}
                  />
                ))}
              </div>
              <Actions>
                <button type="button" className={go} onClick={() => { set({ step: "brand" }); }}>كمّل بالشكل ده</button>
                <button type="button" className={quiet} onClick={() => { set({ round: brand.round + 1, pick: 0, ...choiceOf(0, brand.round + 1, brand) }); }}>أشكال تانية</button>
              </Actions>
            </Step>
          )}
          {brand.step === "brand" && (
            <Step ref={section} title="ده براندك.">
              <Sheet look={look} fonts={fonts} />
              <Swatches legend="غيّر الألوان" style={brand.style} value={brand.color} onPick={(color) => { set({ color }); }} />
              <Chips legend="غيّر الخط" items={facesOf(brand).map((f, i) => [i, <span key={f} style={{ font: fontOf(f, true, 20) }}>{fontName(f)}</span>])} value={brand.font} onPick={(font) => { set({ font }); }} />
              <Chips legend="غيّر شكل اللوجو" items={MARKS} value={brand.mark} onPick={(mark) => { set({ mark }); }} />
              <Actions><button type="button" className={go} onClick={() => { set({ step: "share" }); }}>عايز أشاركه وأطلبه</button></Actions>
            </Step>
          )}
          {brand.step === "share" && (
            <Step ref={section} title="وريه للناس.">
              <Share look={look} packs={brand.set ? group : [brand.pack]} />
              <Chips
                legend="محتاج كام قطعة تقريبًا؟"
                items={QUANTITIES.map((q) => [q, <span key={q} className="nums">{number.format(q)}</span>])}
                value={brand.quantity}
                onPick={(quantity) => { set({ quantity }); }}
                error={error === "quantity" ? "اختار الكمية الأول، وتقدر تغيّرها بعدين في الطلب." : undefined}
              />
              <p className="max-w-[56ch] text-body text-on-surface-variant">
                {status !== "signed_in" && "هتعمل حساب مجاني الأول، وبراندك هيستناك. "}
                اللوجو ده بداية. قبل ما تسجّله علامة تجارية، اتأكد إنه مش شبه لوجو حد تاني.
              </p>
              <Actions>
                <button type="button" className={go} onClick={() => { save(true); }}>اطلب عرض سعر</button>
                <button type="button" className={quiet} onClick={() => { save(false); }}>احفظه في حسابي</button>
              </Actions>
            </Step>
          )}
        </main>
      </div>
    </div>
  );
}

function Step({ ref, title, text, quietly = false, children }: { ref: React.Ref<HTMLElement>; title: string; text?: string; quietly?: boolean; children: ReactNode }) {
  const id = useId();
  return (
    <section ref={ref} aria-labelledby={id} className="flex flex-1 flex-col gap-4">
      {/* Where the name on the wall already says it, the title is only read out. */}
      <h1 id={id} tabIndex={-1} className={quietly ? "sr-only" : "text-[1.75rem] font-bold leading-tight text-balance outline-none"}>{title}</h1>
      {text && <p className="text-body text-on-surface-variant">{text}</p>}
      {children}
    </section>
  );
}

/** Always in reach; on a phone it leaves the corner to the help button. */
function Actions({ children }: { children: ReactNode }) {
  return <div className="sticky bottom-0 z-[2] -mx-4 mt-auto flex flex-wrap gap-3 bg-surface-lowest pb-4 pe-[4.5rem] ps-4 pt-2 transition-colors duration-500 wide:mx-0 wide:px-0">{children}</div>;
}

const row = "-mx-4 flex gap-2 overflow-x-auto px-4 py-1 [scrollbar-width:none] wide:mx-0 wide:px-0";

function Chips<K extends string | number>({ legend, items, value, onPick, error, oneLine = false, children }: { legend: string; items: [K, ReactNode][]; value: K | null; onPick: (key: K) => void; error?: string | undefined; oneLine?: boolean; children?: ReactNode }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  // A long row is swiped on a phone and folded beside the stage.
  const folded = (i: number) => oneLine && !open && items.length > 7 && i >= 6;
  return (
    <fieldset aria-describedby={error ? id : undefined} className="min-w-0">
      <legend className={cx("mb-1.5 text-label font-bold wide:text-[1rem]", oneLine && "sr-only wide:not-sr-only")}>{legend}</legend>
      {children}
      <div className={oneLine ? cx(row, "wide:flex-wrap wide:overflow-visible") : "flex flex-wrap gap-2"}>
        {items.map(([key, content], i) => (
          <button
            key={key}
            type="button"
            aria-pressed={key === value}
            onClick={() => { onPick(key); }}
            className={cx(spring, "group inline-flex min-h-11 shrink-0 items-center gap-2 whitespace-nowrap rounded-full px-3.5 text-label font-bold hover:-translate-y-0.5", key === value ? "bg-primary text-on-primary" : "bg-surface-container", folded(i) && key !== value && "wide:hidden")}
          >
            {content}
          </button>
        ))}
        {folded(6) && (
          <button type="button" onClick={() => { setOpen(true); }} className="hidden min-h-11 px-2 text-label font-bold underline underline-offset-4 wide:block">كمان</button>
        )}
      </div>
      {error && <p id={id} role="alert" className="mt-2 text-body text-error">{error}</p>}
    </fieldset>
  );
}

const STYLE_CODES = Object.keys(STYLES) as Brand["style"][];
/** Each style in its own colours and letters. */
function Styles({ value, color, onPick }: { value: Brand["style"]; color: number; onPick: (style: Brand["style"]) => void }) {
  useEffect(() => { void loadFonts(STYLE_CODES.map((style) => packaging(lookOf({ ...START, style, name: STYLES[style].name }), "box"))); }, []);
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1.5 text-label font-bold wide:text-[1rem]">ستايلك إيه؟</legend>
      <div className="grid grid-cols-5 gap-2">
        {STYLE_CODES.map((style) => {
          const { name, colors, arabic } = STYLES[style];
          const [base, ink] = colors[style === value ? color : 0] ?? colors[0] ?? ["#000000", "#ffffff"];
          return (
            <button
              key={style}
              type="button"
              aria-pressed={style === value}
              onClick={() => { onPick(style); }}
              style={{ backgroundColor: base, color: readable(ink, base, 3.1), font: fontOf(arabic[0] ?? "cairo", true, 24) }}
              className={cx(spring, "h-14 rounded-xl hover:-translate-y-0.5 hover:-rotate-2 wide:h-[4.5rem]", style === value ? "outline-3 outline-offset-2 outline-on-surface" : "border border-outline-variant")}
            >
              {name}
            </button>
          );
        })}
      </div>
    </fieldset>
  );
}

/** The style's colour sets as they meet on a pack: the paper, the letters and the accent. */
function Swatches({ legend, style, value, onPick }: { legend: string; style: Brand["style"]; value: number; onPick: (color: number) => void }) {
  const { colors } = STYLES[style];
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1.5 text-label font-bold wide:text-[1rem]">{legend} <span className="font-semibold text-on-surface-variant">{colors[value]?.[4]}</span></legend>
      <div className={cx(row, "wide:grid wide:grid-cols-10 wide:gap-1.5 wide:overflow-visible")}>
        {colors.map(([base, ink, accent, , name], i) => (
          <button
            key={name}
            type="button"
            aria-label={name}
            title={name}
            aria-pressed={i === value}
            onClick={() => { onPick(i); }}
            className={cx(spring, "relative size-11 shrink-0 overflow-hidden rounded-full hover:-translate-y-0.5 wide:aspect-square wide:h-auto wide:w-full", i === value ? "outline-3 outline-offset-2 outline-on-surface" : "border border-outline-variant")}
            style={{ backgroundColor: base }}
          >
            <span aria-hidden="true" className="absolute inset-x-0 bottom-0 flex h-[38%]">
              <span className="flex-1" style={{ backgroundColor: ink }} />
              <span className="flex-1" style={{ backgroundColor: accent }} />
            </span>
          </button>
        ))}
      </div>
    </fieldset>
  );
}

const FIRST = 7;
/** The packaging, pictured with the name on it: the whole set, then what suits the trade, then the rest. */
function Packs({ look, sells, group, value, fonts, onPick }: { look: Look; sells: Brand["sells"]; group: PackCode[]; value: PackCode | null; fonts: number; onPick: (pack: PackCode | null) => void }) {
  const all = packsFor(sells);
  const [open, setOpen] = useState(() => value !== null && all.indexOf(value) >= FIRST);
  const [area, { w }] = useArea<HTMLDivElement>();
  const canvases = useRef(new Map<PackCode | null, HTMLCanvasElement>());
  const items: (PackCode | null)[] = [null, ...(open ? all : all.slice(0, FIRST))];
  const key = JSON.stringify([look, items]);
  // One small picture a frame, once the typing rests: the big one comes first.
  useEffect(() => {
    let frame = 0;
    const [seen, codes] = JSON.parse(key) as [Look, (PackCode | null)[]];
    const next = () => {
      const code = codes.shift();
      if (code === undefined) return;
      const canvas = canvases.current.get(code);
      const fit = canvas && fitCanvas(canvas);
      if (fit) {
        const [ctx, cw, ch] = fit;
        ctx.clearRect(0, 0, cw, ch);
        if (code === null) {
          for (const place of placesOf(group.slice(0, 3), cw, ch)) {
            ctx.save();
            ctx.translate(place.x, place.y);
            drawPlace(ctx, seen, place, place.w, place.h, 256);
            ctx.restore();
          }
        } else {
          const model = modelOf(packaging(seen, code), code, 256);
          model.draw(ctx, cw, ch, ...PACKS[code].angle);
          model.dispose();
        }
      }
      frame = requestAnimationFrame(next);
    };
    const wait = setTimeout(next, 260);
    return () => {
      clearTimeout(wait);
      cancelAnimationFrame(frame);
    };
  }, [key, group, fonts, w]);
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1.5 text-label font-bold wide:text-[1rem]">شوفه على إيه؟</legend>
      <div ref={area} className={cx(row, "wide:grid wide:grid-cols-4 wide:overflow-visible")}>
        {items.map((code) => (
          <button
            key={code ?? "set"}
            type="button"
            aria-pressed={value === code}
            onClick={() => { onPick(code); }}
            className={cx(spring, "flex w-[5.25rem] shrink-0 flex-col items-center rounded-xl pb-1.5 pt-1 text-label-sm font-bold hover:-translate-y-0.5 wide:w-auto", value === code ? "bg-primary text-on-primary" : "bg-surface-container")}
          >
            <canvas ref={(el) => { if (el) canvases.current.set(code, el); else canvases.current.delete(code); }} aria-hidden="true" className="block h-14 w-full" />
            <span className="whitespace-nowrap">{code ? PACKS[code].name : "الطقم كله"}</span>
          </button>
        ))}
        {!open && (
          <button type="button" onClick={() => { setOpen(true); }} className="min-h-11 shrink-0 whitespace-nowrap rounded-xl px-3 text-label font-bold underline underline-offset-4 wide:col-span-4">
            <span className="nums">{all.length - FIRST}</span> نوع كمان
          </button>
        )}
      </div>
    </fieldset>
  );
}

function Trades({ value, onPick }: { value: Brand["sells"]; onPick: (sells: Brand["sells"]) => void }) {
  const [open, setOpen] = useState(() => Math.max(0, GROUPS.findIndex(([, all]) => all.includes(value))));
  return (
    <div className="flex flex-col gap-3">
      <Chips key={open} legend="بتبيع إيه؟" items={(GROUPS[open]?.[1] ?? []).map((k) => [k, <><Icon sells={k} />{SELLS[k].name}</>])} oneLine value={value} onPick={onPick}>
        <div role="group" aria-label="أقسام" className="mb-1.5 flex gap-x-4 overflow-x-auto [scrollbar-width:none]">
          {GROUPS.map(([name], i) => (
            <button key={name} type="button" aria-pressed={i === open} onClick={() => { setOpen(i); }} className={cx("min-h-11 shrink-0 whitespace-nowrap border-b-2 text-body-sm font-semibold transition-colors", i === open ? "border-on-surface text-on-surface" : "border-transparent text-on-surface-variant hover:text-on-surface")}>
              {name}
            </button>
          ))}
        </div>
      </Chips>
    </div>
  );
}

function Icon({ sells }: { sells: Brand["sells"] }) {
  return <svg viewBox="0 0 100 100" width="18" height="18" fill="currentColor" aria-hidden="true"><path d={iconOf(sells)} /></svg>;
}

/** One look; it wiggles when pointed at or chosen. */
function LookCard({ index, look, pack, fonts, chosen, onPick }: { index: number; look: Look; pack: PackCode; fonts: number; chosen: boolean; onPick: () => void }) {
  const card = useRef<HTMLButtonElement>(null);
  const [box, area] = useArea<HTMLSpanElement>();
  const canvas = useRef<HTMLCanvasElement>(null);
  const draw = useRef<(turn: number) => void>(() => undefined);
  const frame = useRef(0);
  const key = JSON.stringify(look);
  useEffect(() => {
    const seen = JSON.parse(key) as Look;
    const model = modelOf(packaging(seen, pack), pack, 512);
    const [yaw, pitch] = PACKS[pack].angle;
    draw.current = (turn) => {
      const fit = canvas.current && fitCanvas(canvas.current);
      if (!fit) return;
      const [ctx, w, h] = fit;
      drawGround(ctx, w, h, seen.stage);
      model.draw(ctx, w, h, yaw + turn, pitch);
    };
    draw.current(0);
    return () => { model.dispose(); };
  }, [key, pack, fonts, area]);
  useEffect(() => {
    if (card.current) play(card.current, [{ transform: `translateY(40px) rotate(${index % 2 ? 5 : -5}deg) scale(.8)`, opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 520, delay: index * 80, easing: SPRING });
    return () => { cancelAnimationFrame(frame.current); };
  }, [index]);
  const wiggle = () => {
    if (frame.current || calm()) return;
    const start = performance.now();
    const step = (t: number) => {
      const p = Math.min(1, Math.max(0, (t - start) / 900));
      draw.current(p < 1 ? Math.sin(p * Math.PI * 2) * 0.5 * (1 - p * 0.4) : 0);
      frame.current = p < 1 ? requestAnimationFrame(step) : 0;
    };
    frame.current = requestAnimationFrame(step);
  };
  return (
    <button
      ref={card}
      type="button"
      aria-pressed={chosen}
      aria-label={`الشكل رقم ${index + 1}`}
      onPointerEnter={wiggle}
      onClick={() => { onPick(); wiggle(); }}
      className={cx("aspect-[1/1.05] overflow-hidden rounded-card transition-transform duration-300 ease-[cubic-bezier(.34,1.56,.64,1)] hover:-translate-y-1 hover:-rotate-1 active:scale-95", chosen && "outline-4 outline-offset-3 outline-primary")}
    >
      <span ref={box} className="block size-full"><canvas ref={canvas} aria-hidden="true" className="block size-full" /></span>
    </button>
  );
}

function Sheet({ look, fonts }: { look: Look; fonts: number }) {
  const [copied, setCopied] = useState("");
  const key = JSON.stringify(look);
  // `fonts`: the same drawing again once the letters have arrived.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const onBrand = useCallback((ctx: CanvasRenderingContext2D, w: number, h: number) => { drawMark(ctx, w, h, JSON.parse(key) as Look); }, [key, fonts]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const onWhite = useCallback((ctx: CanvasRenderingContext2D, w: number, h: number) => { drawMark(ctx, w, h, JSON.parse(key) as Look, true); }, [key, fonts]);
  const copy = async (color: string) => {
    try {
      await navigator.clipboard.writeText(color);
      setCopied(`اتنسخ: ${color}`);
    } catch {
      setCopied(`كود اللون: ${color}`);
    }
  };
  return (
    <div className="flex flex-col gap-2">
      <div className="overflow-hidden rounded-card">
        <div className="grid grid-cols-2">
          <Picture label="اللوجو على لون البراند" draw={onBrand} className="aspect-[1.35]" />
          <Picture label="اللوجو على أبيض" draw={onWhite} className="aspect-[1.35]" />
        </div>
        <div className="grid grid-cols-[3fr_2fr_2fr]">
          {([["اللون الأساسي", look.base], ["اللون المساعد", look.accent], ["لون الكلام", look.ink]] as const).map(([role, color]) => (
            <button
              key={role}
              type="button"
              aria-label={`انسخ ${role} ${color}`}
              onClick={() => void copy(color)}
              className="min-h-16 text-label font-semibold focus-visible:-outline-offset-4"
              style={{ backgroundColor: color, color: contrast(color, "#111111") > contrast(color, "#ffffff") ? "#111111" : "#ffffff" }}
            >
              <bdi dir="ltr">{color}</bdi>
            </button>
          ))}
        </div>
      </div>
      <p role="status" className="text-body text-on-surface-variant">{copied || "دوس على أي لون عشان تنسخ الكود بتاعه."}</p>
    </div>
  );
}

function Share({ look, packs }: { look: Look; packs: PackCode[] }) {
  const [shot, setShot] = useState<{ file: File; url: string } | null>(null);
  const [failed, setFailed] = useState(false);
  const picture = useRef<HTMLImageElement>(null);
  const key = JSON.stringify([look, packs]);
  useEffect(() => {
    let live = true;
    let url = "";
    shareFile(...(JSON.parse(key) as [Look, PackCode[]])).then(
      (file) => {
        if (!live) return;
        url = URL.createObjectURL(file);
        setShot({ file, url });
      },
      () => { if (live) setFailed(true); },
    );
    return () => {
      live = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [key]);
  const canShare = shot !== null && typeof navigator.canShare === "function" && navigator.canShare({ files: [shot.file] });
  if (failed) return <p role="alert" className="text-body text-error">ماقدرناش نجهّز الصورة على الجهاز ده. براندك محفوظ، وتقدر تكمّل عادي.</p>;
  return (
    <div className="flex flex-row items-end gap-4">
      <div className="aspect-[4/5] w-[56%] max-w-60 shrink-0">
        {shot && (
          <img
            ref={picture}
            src={shot.url}
            alt={`براند ${look.name} على التغليف، جاهز للمشاركة`}
            width={1080}
            height={1350}
            onLoad={() => { if (picture.current) play(picture.current, [{ transform: "translateY(120px) rotate(-9deg) scale(.7)", opacity: 0 }, { transform: "none", opacity: 1 }], { duration: 700, easing: SPRING }); }}
            className="size-full rounded-card"
          />
        )}
      </div>
      <div className="flex min-w-0 flex-1 flex-col gap-3">
        {canShare && (
          // Closing the share sheet is not a failure.
          <button type="button" className={cx(quiet, "w-full")} onClick={() => { navigator.share({ files: [shot.file] }).catch(() => undefined); }}>شارك الصورة</button>
        )}
        <button type="button" disabled={!shot} className={cx(quiet, "w-full")} onClick={() => { if (shot) saveFile(shot.file); }}>نزّل الصورة</button>
      </div>
    </div>
  );
}

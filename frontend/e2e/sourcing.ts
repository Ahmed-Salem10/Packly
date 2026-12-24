/**
 * Shared Phase 5 browser steps (Steps 5.2 and 5.3): actors with their own
 * browser context (closed by the caller in `finally`), Cairo dates and a
 * published RFQ created through the UI.
 */
import type { Browser, Page } from "@playwright/test";
import { expect } from "@playwright/test";
import { createOrganization, seedVerifiedFactory, signUp } from "./helpers";

export interface Actor {
  page: Page;
  email: string;
  close: () => Promise<void>;
}

export async function actor(browser: Browser, name: string, opened: Actor[]): Promise<Actor> {
  const context = await browser.newContext();
  const a: Actor = { page: await context.newPage(), email: "", close: () => context.close() };
  opened.push(a); // closed in `finally`, also when a step fails
  a.email = await signUp(a.page, name);
  return a;
}

/** Cairo wall date ("YYYY-MM-DD") `days` from now. */
export function cairoDate(days: number): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Cairo",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(Date.now() + days * 86_400_000));
}

/** Cairo wall date and time ("YYYY-MM-DD", "HH:MM") of an instant. */
export function cairoWall(at: Date): { date: string; time: string } {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: "Africa/Cairo",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hourCycle: "h23",
    })
      .formatToParts(at)
      .map((x) => [x.type, x.value]),
  );
  return { date: `${parts.year}-${parts.month}-${parts.day}`, time: `${parts.hour}:${parts.minute}` };
}

export async function publishedRfq(
  p: Page,
  orgId: string,
  title: string,
  deadline: { date: string; time: string } = { date: cairoDate(3), time: "12:00" },
): Promise<string> {
  await p.goto(`/o/${orgId}/rfqs/new`);
  await p.getByLabel("عنوان الطلب").fill(title);
  await p.getByRole("group", { name: "نوع التغليف" }).getByRole("radio").first().check();
  await p.getByLabel("محافظة التسليم").selectOption({ index: 1 });
  await p.getByLabel("تاريخ التسليم المطلوب").fill(cairoDate(20));
  await p.getByLabel("التاريخ", { exact: true }).fill(deadline.date);
  await p.getByLabel("الوقت", { exact: true }).fill(deadline.time);
  await p.getByRole("button", { name: "إضافة بند" }).click();
  const item = p.getByRole("group", { name: /^البند 1/ });
  await item.getByLabel("اسم البند").fill("علبة 30 سم");
  await item.getByLabel("نوع التغليف").selectOption({ index: 1 });
  await item.getByLabel("الكمية").fill("1000");
  await item.getByLabel("الخامة").selectOption({ index: 1 });
  await p.getByRole("button", { name: "حفظ المسودة" }).click();
  await expect(p.getByRole("heading", { level: 1, name: title })).toBeVisible();
  await p.getByRole("button", { name: "نشر الطلب" }).click();
  await p.getByRole("dialog", { name: "نشر طلب التسعير" }).getByRole("button", { name: "نشر", exact: true }).click();
  await expect(p.getByText("منشور ويستقبل العروض")).toBeVisible();
  return new URL(p.url()).pathname;
}

// ───────────── Step 5.4/5.5: shared factory, invitation and quotation steps ─────────────

export interface Factory {
  page: Page;
  email: string;
  orgId: string;
  name: string;
}

/** A factory owner with a profile, verified and listed by the test seed. */
export async function verifiedFactory(browser: Browser, opened: Actor[], name: string): Promise<Factory> {
  const owner = await actor(browser, "مالك المصنع", opened);
  const f = owner.page;
  const orgId = await createOrganization(f, { type: "factory", name });
  await f.goto(`/o/${orgId}/factory/profile`);
  await f.getByLabel("اسم المصنع").fill(name);
  await f.getByLabel("المحافظة").selectOption({ index: 1 });
  await f.getByLabel("رقم الواتساب").fill(`+2012${String(Math.floor(10_000_000 + Math.random() * 89_999_999))}`);
  await f.getByLabel("التوصيل لكل المحافظات").check();
  await f.getByRole("button", { name: "حفظ البيانات الأساسية" }).click();
  await expect(f.getByText("تم حفظ البيانات الأساسية.")).toBeVisible();
  seedVerifiedFactory(orgId);
  return { page: f, email: owner.email, orgId, name };
}

/** The buyer invites the named factories (found by a shared search text). */
export async function inviteFactories(b: Page, search: string, names: string[]): Promise<void> {
  await b.getByRole("button", { name: "دعوة مصانع" }).click();
  const picker = b.getByRole("dialog", { name: "دعوة مصانع" });
  await picker.getByLabel("اسم المصنع").fill(search);
  const results = picker.getByRole("list", { name: "نتائج الدليل" });
  for (const name of names) {
    await expect(results.getByText(name)).toBeVisible();
    await results.getByRole("listitem").filter({ hasText: name }).getByRole("checkbox").check();
  }
  await picker.getByRole("button", { name: `دعوة (${String(names.length)})` }).click();
  await expect(b.getByText(`أُرسلت ${String(names.length)} دعوة.`)).toBeVisible();
}

/** The factory accepts the invitation to `title` and saves a priced draft. */
export async function acceptAndDraft(f: Page, factoryOrg: string, title: string, price: string): Promise<void> {
  await f.goto(`/o/${factoryOrg}/rfq-invitations`);
  await f.getByRole("link", { name: title }).click();
  await f.getByRole("button", { name: "قبول الدعوة" }).click();
  await f.getByRole("dialog", { name: "قبول الدعوة" }).getByRole("button", { name: "قبول", exact: true }).click();
  await f.getByRole("button", { name: "إعداد عرض" }).click();
  const form = f.getByRole("form", { name: "مسودة العرض" });
  await form.getByLabel("مدة التنفيذ (أيام)").fill("10");
  await form.getByLabel("العرض صالح حتى").fill(cairoDate(30));
  await form.getByLabel("مدة التسليم (أيام)").fill("14");
  await form.getByLabel("الأسعار مضاف إليها ضريبة القيمة المضافة").check();
  await form.getByLabel("نسبة الضريبة (٪)").fill("14");
  await form.getByLabel("سعر الوحدة (ج.م، بدون ضريبة)").fill(price);
  await form.getByRole("button", { name: "حفظ المسودة" }).click();
  await expect(f.getByText("حُفظت المسودة. الإجماليات المعروضة أدناه من الخادم.")).toBeVisible();
}

/** The factory owner submits the saved draft. */
export async function submitDraft(f: Page): Promise<void> {
  await f.getByRole("button", { name: "إرسال العرض" }).click();
  await f.getByRole("dialog", { name: "إرسال العرض" }).getByRole("button", { name: "إرسال", exact: true }).click();
  await expect(f.getByText("أُرسل العرض إلى المشتري.")).toBeVisible();
}

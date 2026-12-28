/**
 * Phase 5 against the real API (test plan B-A, RFQ part; Step 5.1):
 * a buyer owner creates a draft with one item, publishes it, extends the
 * deadline, closes it early, duplicates it and cancels the closed one; a
 * member sees the owner-only actions disabled with the hint; a viewer sees no
 * actions. axe on the new screens. Deadlines are real (at least one hour
 * ahead, PD5-36); none needs to pass.
 */
import type { Browser, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership, signUp } from "./helpers";
import { fillDelivery } from "./sourcing";

async function actor(browser: Browser, name: string): Promise<{ page: Page; email: string; close: () => Promise<void> }> {
  const context = await browser.newContext();
  const page = await context.newPage();
  const email = await signUp(page, name);
  return { page, email, close: () => context.close() };
}

/** Cairo wall date and time ("YYYY-MM-DD", "HH:mm") `days` from now. */
function cairo(days: number): { date: string; time: string } {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Cairo",
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(Date.now() + days * 86_400_000));
  return { date: parts, time: "12:00" };
}

test("B-A (RFQ): draft, publish, extend, close, duplicate, cancel; owner-only actions by role", async ({ browser }) => {
  const owner = await actor(browser, "مالك المشتري");
  const p = owner.page;
  const orgId = await createOrganization(p, { type: "buyer", name: `مشتري الاختبار ${String(Date.now())}` });

  await p.getByRole("link", { name: "طلبات التسعير" }).click();
  await expect(p.getByRole("heading", { level: 1, name: "طلبات التسعير" })).toBeVisible();
  await expectAccessible(p, "RFQ list (empty)");

  await p.getByRole("link", { name: "طلب تسعير جديد" }).click();
  // Each step is checked before the next one, and has its own look.
  const next = p.getByRole("button", { name: "التالي" });
  await next.click();
  await expect(p.getByText("اكتب اسم المنتج.")).toBeVisible();
  await expectAccessible(p, "RFQ editor (product)");
  await p.getByRole("group", { name: "نوع التغليف" }).getByRole("radio").first().check();
  await p.getByLabel("اسم المنتج").fill("علبة 30 سم");
  await p.getByLabel("مجال النشاط (اختياري)").fill("مطعم بيتزا");
  await next.click();
  await expect(p.getByRole("heading", { level: 2, name: "المواصفات" })).toBeFocused();
  await p.getByLabel("الكمية").fill("١٠٠٠");
  await p.getByLabel("مش متأكد، محتاج مساعدة من المصنع").check();
  await p.getByLabel("السمك (اختياري)").fill("350 جرام");
  await expectAccessible(p, "RFQ editor (specs)");
  await next.click();
  await fillDelivery(p);
  await expectAccessible(p, "RFQ editor (delivery)");
  await next.click();
  await p.getByLabel("رقم الموبايل (اختياري)").fill("01012345678");
  await p.getByLabel("عنوان الطلب").fill("علب بيتزا مطبوعة");
  await expectAccessible(p, "RFQ editor (review)");
  await p.getByRole("button", { name: "حفظ المسودة" }).click();

  await expect(p.getByRole("heading", { level: 1, name: "علب بيتزا مطبوعة" })).toBeVisible();
  await expect(p.getByText("مسودة", { exact: true })).toBeVisible();
  const rfqUrl = new URL(p.url()).pathname;
  // What the factory will read, without a question.
  const line = p.getByRole("cell", { name: /علبة 30 سم/ });
  await expect(line).toContainText("مطعم بيتزا");
  await expect(line).toContainText("350 جرام");
  await expectAccessible(p, "RFQ detail (draft)");

  // A member: owner-only actions disabled with the hint. A viewer: none.
  const member = await actor(browser, "عضو المشتري");
  seedMembership(orgId, member.email, "member");
  await member.page.goto(rfqUrl);
  await expect(member.page.getByRole("button", { name: "نشر الطلب" })).toBeDisabled();
  await expect(member.page.getByText(/متاح لمالك المنشأة فقط/)).toBeVisible();
  const viewer = await actor(browser, "مشاهد المشتري");
  seedMembership(orgId, viewer.email, "viewer");
  await viewer.page.goto(rfqUrl);
  await expect(viewer.page.getByRole("heading", { level: 2, name: "البنود" })).toBeVisible();
  await expect(viewer.page.getByRole("group", { name: "إجراءات الطلب" })).toHaveCount(0);

  // Publish (owner).
  await p.getByRole("button", { name: "نشر الطلب" }).click();
  const publish = p.getByRole("dialog", { name: "نشر طلب التسعير" });
  await expectAccessible(p, "publish dialog");
  await publish.getByRole("button", { name: "نشر", exact: true }).click();
  await expect(publish).toBeHidden();
  await expect(p.getByText("منشور ويستقبل العروض")).toBeVisible();
  await expect(p.getByRole("link", { name: "تعديل المسودة" })).toHaveCount(0);

  // Extend (members may too; the owner does it here).
  await p.getByRole("button", { name: "تمديد آخر موعد" }).click();
  const extend = p.getByRole("dialog", { name: "تمديد آخر موعد" });
  await extend.getByLabel("التاريخ (القاهرة)").fill(cairo(5).date);
  await extend.getByRole("button", { name: "تمديد", exact: true }).click();
  await expect(extend).toBeHidden();
  await expect(p.getByText(new RegExp(cairo(5).date)).first()).toBeVisible();

  // Close early, then duplicate into a new draft.
  await p.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
  await p.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();
  await expect(p.getByText("مغلق", { exact: true })).toBeVisible();
  await p.getByRole("button", { name: "نسخ كمسودة جديدة" }).click();
  await expect(p).not.toHaveURL(new RegExp(`${rfqUrl}$`));
  await expect(p.getByText("مسودة", { exact: true })).toBeVisible();
  await expect(p.getByRole("cell", { name: /علبة 30 سم/ })).toBeVisible();

  // Cancel the closed original with "other" (a note is required).
  await p.goto(rfqUrl);
  await p.getByRole("button", { name: "إلغاء الطلب" }).click();
  const cancel = p.getByRole("dialog", { name: "إلغاء طلب التسعير" });
  await cancel.getByLabel("السبب").selectOption("other");
  await expect(cancel.getByRole("button", { name: "إلغاء الطلب" })).toBeDisabled();
  await cancel.getByLabel("ملاحظة (مطلوبة)").fill("تغير المورد المطلوب");
  await cancel.getByRole("button", { name: "إلغاء الطلب" }).click();
  await expect(cancel).toBeHidden();
  await expect(p.getByText(/أُلغي هذا الطلب: سبب آخر — تغير المورد المطلوب/)).toBeVisible();

  await p.goto(`/o/${orgId}/rfqs`);
  await expect(p.getByRole("list", { name: "طلبات التسعير" }).getByRole("listitem")).toHaveCount(2);
  await expectAccessible(p, "RFQ list");

  await Promise.all([owner.close(), member.close(), viewer.close()]);
});

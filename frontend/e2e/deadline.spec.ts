/**
 * Phase 5, Step 5.5, test plan B-D against the real API (the web server runs
 * with `--rfq-min-deadline-seconds 60`): the buyer publishes with a deadline
 * a few minutes ahead; factories A and B submit before it; the RFQ page shows
 * closed once it passes (polling); B's revision submitted from a stale page is
 * refused with the deadline message; two buyer owner tabs award different
 * quotations (one success, one conflict message); the factory owner confirms
 * while the buyer owner cancels (one wins, the other reloads with a message).
 */
import { expect, test } from "@playwright/test";
import { createOrganization } from "./helpers";
import type { Actor } from "./sourcing";
import { acceptAndDraft, actor, cairoWall, inviteFactories, publishedRfq, submitDraft, verifiedFactory } from "./sourcing";

test("B-D: the deadline passes, then concurrent awards and order changes", async ({ browser }) => {
  test.setTimeout(480_000);
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const a = await verifiedFactory(browser, opened, `مصنع أ ${stamp}`);
    const bf = await verifiedFactory(browser, opened, `مصنع ب ${stamp}`);
    const buyer = await actor(browser, "مالك المشتري", opened);
    const b = buyer.page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الموعد ${stamp}` });

    // A deadline on a whole minute, 150 to 210 seconds from now.
    const deadline = new Date(Math.ceil((Date.now() + 150_000) / 60_000) * 60_000);
    const title = `علب بموعد قريب ${stamp}`;
    const rfqPath = await publishedRfq(b, buyerOrg, title, cairoWall(deadline));
    await inviteFactories(b, stamp, [a.name, bf.name]);
    await acceptAndDraft(a.page, a.orgId, title, "3");
    await submitDraft(a.page);
    await acceptAndDraft(bf.page, bf.orgId, title, "2.75");
    await submitDraft(bf.page);
    // B prepares a revision but leaves it unsent on this page.
    await bf.page.getByRole("button", { name: "مراجعة العرض" }).click();
    await expect(bf.page.getByText("أُنشئت مسودة مراجعة جديدة من العرض الحالي.")).toBeVisible();
    expect(Date.now()).toBeLessThan(deadline.getTime()); // the setup finished in time

    // The RFQ page shows closed once the deadline passes (no job needed).
    await expect(async () => {
      await b.goto(rfqPath);
      await expect(b.getByText("مغلق", { exact: true }).first()).toBeVisible({ timeout: 2_000 });
    }).toPass({ timeout: 240_000, intervals: [5_000] });

    // B's stale page: the revision is refused with the deadline message.
    await bf.page.getByRole("button", { name: "إرسال العرض" }).click();
    await bf.page.getByRole("dialog", { name: "إرسال العرض" }).getByRole("button", { name: "إرسال", exact: true }).click();
    await expect(bf.page.getByText("انتهى آخر موعد لتقديم العروض، فلم يُحفظ الإجراء.")).toBeVisible();

    // Two buyer owner tabs award different quotations: one wins.
    const b2 = await b.context().newPage();
    await b.goto(`${rfqPath}/compare`);
    await b2.goto(`${rfqPath}/compare`);
    const awardIn = async (page: typeof b, index: number) => {
      await page.getByRole("button", { name: "ترسية على هذا العرض" }).nth(index).click();
      await page.getByRole("dialog", { name: "ترسية الطلب" }).getByRole("button", { name: "ترسية وإصدار أمر الشراء" }).click();
    };
    await awardIn(b, 0);
    await expect(b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
    await awardIn(b2, 1);
    await expect(b2.getByText("تمت ترسية هذا الطلب بالفعل. أعدنا تحميل البيانات.")).toBeVisible();
    await b2.close();

    // The factory owner confirms while the buyer owner cancels.
    const orderId = /\/orders\/([^/?#]+)/.exec(b.url())?.[1] ?? "";
    const winner = a.page;
    await winner.goto(`/o/${a.orgId}/orders/${orderId}`);
    await expect(winner.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
    await winner.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: "تأكيد أمر الشراء" }).click();
    await b.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: "إلغاء أمر الشراء" }).click();
    const cancel = b.getByRole("dialog", { name: "إلغاء أمر الشراء" });
    await cancel.getByLabel("السبب").selectOption("buyer_changed_plans");
    await Promise.all([
      winner.getByRole("dialog", { name: "تأكيد أمر الشراء" }).getByRole("button", { name: "تأكيد الأمر" }).click(),
      cancel.getByRole("button", { name: "إلغاء الأمر" }).click(),
    ]);
    const confirmed = winner.getByText("تم: تأكيد أمر الشراء.");
    const cancelled = b.getByText("تم: إلغاء أمر الشراء.");
    const refused = /لا يمكن تنفيذ هذا الإجراء في حالة أمر الشراء الحالية|تغيرت هذه البيانات من جلسة أخرى/;
    // Exactly one wins; the loser's page reloads with a refusal message.
    await expect
      .poll(async () => (await confirmed.isVisible()) || (await cancelled.isVisible()), { timeout: 15_000 })
      .toBe(true);
    const confirmWon = await confirmed.isVisible();
    expect(confirmWon && (await cancelled.isVisible())).toBe(false);
    const loser = confirmWon ? b : winner;
    await expect(loser.getByRole("alert").filter({ hasText: refused })).toBeVisible();
  } finally {
    await Promise.all(opened.map((x) => x.close()));
  }
});

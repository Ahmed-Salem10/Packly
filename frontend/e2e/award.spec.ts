/**
 * Phase 5, Step 5.3 against the real API (test plan B-B): a factory submits
 * revision 1; the buyer reads it; the factory revises; the buyer sees
 * revision 2 as current and revision 1 under history, labelled superseded;
 * the buyer closes early (no deadline needs to pass), compares and awards
 * revision 2; both parties read the order. axe on the new screens. The stale
 * revision guard (`revision_superseded`) is proved at the API level
 * (I-AWD-03).
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedVerifiedFactory } from "./helpers";
import type { Actor } from "./sourcing";
import { actor, cairoDate, publishedRfq } from "./sourcing";

async function saveAndSubmit(f: Page, price: string): Promise<void> {
  const form = f.getByRole("form", { name: "مسودة العرض" });
  await form.getByLabel("سعر الوحدة (ج.م، بدون ضريبة)").fill(price);
  await form.getByRole("button", { name: "حفظ المسودة" }).click();
  await expect(f.getByText("حُفظت المسودة. الإجماليات المعروضة أدناه من الخادم.")).toBeVisible();
  await f.getByRole("button", { name: "إرسال العرض" }).click();
  await f.getByRole("dialog", { name: "إرسال العرض" }).getByRole("button", { name: "إرسال", exact: true }).click();
  await expect(f.getByText("أُرسل العرض إلى المشتري.")).toBeVisible();
}

test("B-B: revision history, early close, comparison and award of the current revision", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const factoryName = `مصنع الترسية ${stamp}`;

    // The factory: a profile, verified and listed by the test seed.
    const fOwner = await actor(browser, "مالك المصنع", opened);
    const f = fOwner.page;
    const factoryOrg = await createOrganization(f, { type: "factory", name: factoryName });
    await f.goto(`/o/${factoryOrg}/factory/profile`);
    await f.getByLabel("اسم المصنع").fill(factoryName);
    await f.getByLabel("المحافظة").selectOption({ index: 1 });
    await f.getByLabel("رقم الواتساب").fill(`+2012${stamp.slice(-8)}`);
    await f.getByLabel("التوصيل لكل المحافظات").check();
    await f.getByRole("button", { name: "حفظ البيانات الأساسية" }).click();
    await expect(f.getByText("تم حفظ البيانات الأساسية.")).toBeVisible();
    seedVerifiedFactory(factoryOrg);

    // The buyer owner publishes and invites.
    const bOwner = await actor(browser, "مالك المشتري", opened);
    const b = bOwner.page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الترسية ${stamp}` });
    const title = `علب للترسية ${stamp}`;
    const rfqPath = await publishedRfq(b, buyerOrg, title);
    await b.getByRole("button", { name: "دعوة مصانع" }).click();
    const picker = b.getByRole("dialog", { name: "دعوة مصانع" });
    await picker.getByLabel("اسم المصنع").fill(stamp);
    const results = picker.getByRole("list", { name: "نتائج الدليل" });
    await expect(results.getByText(factoryName)).toBeVisible();
    await results.getByRole("checkbox").first().check();
    await picker.getByRole("button", { name: "دعوة (1)" }).click();
    await expect(b.getByText("أُرسلت 1 دعوة.")).toBeVisible();

    // Revision 1: accept, draft, submit.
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
    await saveAndSubmit(f, "2.5");

    // The buyer reads revision 1 as soon as it arrives (PD5-21).
    await b.goto(rfqPath);
    const received = b.getByRole("list", { name: "العروض المستلمة" });
    await received.getByRole("link", { name: factoryName }).click();
    const current = b.getByRole("region", { name: "العرض الحالي" });
    await expect(current.getByText("المراجعة 1")).toBeVisible();
    await expect(current.getByText(/2,850\.00/)).toBeVisible(); // 2,500 + 14 % VAT
    const quotationPath = new URL(b.url()).pathname;

    // Revision 2: the factory revises its price.
    await f.getByRole("button", { name: "مراجعة العرض" }).click();
    await expect(f.getByText("أُنشئت مسودة مراجعة جديدة من العرض الحالي.")).toBeVisible();
    await f.getByRole("button", { name: "تعديل المسودة" }).click();
    await saveAndSubmit(f, "2.4");

    // The buyer: revision 2 current, revision 1 in the history, superseded.
    await b.goto(quotationPath);
    await expect(current.getByText("المراجعة 2")).toBeVisible();
    await expect(current.getByText(/2,736\.00/)).toBeVisible(); // 2,400 + 14 % VAT
    const history = b.getByRole("region", { name: /سجل التفاوض/ });
    await expect(history.getByText("المراجعة 1")).toBeVisible();
    await expect(history.getByText("سابقة — ليست العرض الحالي")).toBeVisible();
    await expectAccessible(b, "buyer quotation with history");

    // Close early, compare, award revision 2.
    await b.goto(rfqPath);
    await b.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
    await b.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();
    await expect(b.getByText("مغلق", { exact: true })).toBeVisible();
    await b.getByRole("link", { name: "مقارنة العروض" }).click();
    await expect(b.getByRole("heading", { level: 1, name: /مقارنة العروض/ })).toBeVisible();
    await expect(b.getByText("المراجعة 2").first()).toBeVisible();
    await expectAccessible(b, "comparison");
    await b.getByRole("button", { name: "ترسية على هذا العرض" }).click();
    const dialog = b.getByRole("dialog", { name: "ترسية الطلب" });
    await expect(dialog.getByText("يغطي العرض كل بنود الطلب.")).toBeVisible();
    await expectAccessible(b, "award dialog");
    await dialog.getByRole("button", { name: "ترسية وإصدار أمر الشراء" }).click();

    // The order, as the buyer sees it ...
    await expect(b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
    // The status badge and the timeline's first entry.
    await expect(b.getByText("بانتظار تأكيد المصنع")).toHaveCount(2);
    await expect(b.getByRole("list", { name: "سجل الطلب" }).getByText("بانتظار تأكيد المصنع")).toBeVisible();
    await expect(b.getByText(/2,736\.00/).first()).toBeVisible();
    await expectAccessible(b, "order (buyer)");
    const orderTitle = await b.getByRole("heading", { level: 1 }).textContent();
    await b.goto(rfqPath);
    await expect(b.getByText(`تمت ترسية الطلب على «${factoryName}».`)).toBeVisible();

    // ... and as the factory sees it, from its order list.
    await f.goto(`/o/${factoryOrg}/orders`);
    await expect(f.getByRole("list", { name: "أوامر الشراء" })).toBeVisible(); // loaded, then axe
    await expectAccessible(f, "orders (factory)");
    await f.getByRole("link", { name: new RegExp(title) }).click();
    await expect(f.getByRole("heading", { level: 1, name: orderTitle ?? "" })).toBeVisible();
    await expect(f.getByText(/2,736\.00/).first()).toBeVisible();
    await expectAccessible(f, "order (factory)");
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

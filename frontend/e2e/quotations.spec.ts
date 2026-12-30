/**
 * Phase 5 against the real API (Step 5.2; test plan B-A, invitation and
 * quotation part): a factory owner sets up a profile, is verified and listed
 * by the test seed, and sees the listing on the profile page (F-10); a buyer
 * member invites it from the directory (F-03); a factory member accepts and
 * prepares a draft with the server's totals (F-04) but cannot submit; the
 * factory owner submits; the buyer sees the quotation's state in the
 * invitations list, which never carries prices, and (since Step 5.3, open
 * quotations, PD5-21) its total in the received-quotations list. axe on the
 * new screens. Real deadlines (days ahead); none passes.
 */
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership, seedVerifiedFactory } from "./helpers";
import type { Actor } from "./sourcing";
import { actor, cairoDate, publishedRfq } from "./sourcing";

test("B-A (quotations): listing, invite, accept, draft by a member, submit by the owner", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const factoryName = `مصنع العروض ${stamp}`;

    // The factory: a profile, then verified and listed by the test seed.
    const fOwner = await actor(browser, "مالك المصنع", opened);
    const f = fOwner.page;
    const factoryOrg = await createOrganization(f, { type: "factory", name: factoryName });
    await f.goto(`/o/${factoryOrg}/factory/profile`);
    await f.getByLabel("اسم المصنع").fill(factoryName);
    await f.getByLabel("المحافظة").selectOption({ index: 1 });
    await f.getByLabel("رقم الواتساب").fill(`+2011${stamp.slice(-8)}`);
    await f.getByLabel("التوصيل لكل المحافظات").check();
    await f.getByRole("button", { name: "حفظ البيانات الأساسية" }).click();
    await expect(f.getByText("تم حفظ البيانات الأساسية.")).toBeVisible();
    // In the buyers' directory from the start, before any review.
    await expect(f.getByText("مُدرج", { exact: true })).toBeVisible();
    await expect(f.getByText(/يظهر مصنعك للمشترين بعلامة «غير موثق»/)).toBeVisible();
    seedVerifiedFactory(factoryOrg);
    await f.reload();
    await expect(f.getByText("مُدرج", { exact: true })).toBeVisible();
    // F-10: the owner unlists and lists again.
    await f.getByRole("button", { name: "إلغاء الإدراج" }).click();
    await expect(f.getByText("غير مُدرج", { exact: true })).toBeVisible();
    await f.getByRole("button", { name: "إدراج المصنع في الدليل" }).click();
    await expect(f.getByText("مُدرج", { exact: true })).toBeVisible();
    await expectAccessible(f, "factory profile with listing");

    // The buyer: a published RFQ; a member invites from the directory.
    const bOwner = await actor(browser, "مالك المشتري", opened);
    const buyerOrg = await createOrganization(bOwner.page, { type: "buyer", name: `مشتري العروض ${stamp}` });
    const title = `علب للعروض ${stamp}`;
    const rfqPath = await publishedRfq(bOwner.page, buyerOrg, title);
    const bMember = await actor(browser, "عضو المشتري", opened);
    seedMembership(buyerOrg, bMember.email, "member");
    const b = bMember.page;
    await b.goto(rfqPath);
    await b.getByRole("button", { name: "دعوة مصانع" }).click();
    const picker = b.getByRole("dialog", { name: "دعوة مصانع" });
    await picker.getByLabel("اسم المصنع").fill(stamp);
    const results = picker.getByRole("list", { name: "نتائج الدليل" });
    await expect(results.getByText(factoryName)).toBeVisible();
    await expectAccessible(b, "factory picker");
    await results.getByRole("checkbox").first().check();
    await picker.getByRole("button", { name: "دعوة (1)" }).click();
    await expect(picker).toBeHidden();
    await expect(b.getByText("أُرسلت 1 دعوة.")).toBeVisible();
    const invited = b.getByRole("list", { name: "الدعوات" });
    await expect(invited.getByText(factoryName)).toBeVisible();
    await expect(invited.getByText("بانتظار الرد")).toBeVisible();

    // A factory member accepts and prepares the draft; cannot submit.
    const fMember = await actor(browser, "عضو المصنع", opened);
    seedMembership(factoryOrg, fMember.email, "member");
    const m = fMember.page;
    await m.goto(`/o/${factoryOrg}/rfq-invitations`);
    await expectAccessible(m, "incoming RFQs");
    await m.getByRole("link", { name: title }).click();
    await expect(m.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await m.getByRole("button", { name: "قبول الدعوة" }).click();
    await m.getByRole("dialog", { name: "قبول الدعوة" }).getByRole("button", { name: "قبول", exact: true }).click();
    await m.getByRole("button", { name: "إعداد عرض" }).click();
    const form = m.getByRole("form", { name: "مسودة العرض" });
    await form.getByLabel("سعر الوحدة (ج.م، بدون ضريبة)").fill("2.5");
    await form.getByLabel("مدة التنفيذ (أيام)").fill("10");
    await form.getByLabel("العرض صالح حتى").fill(cairoDate(30));
    await form.getByLabel("مدة التسليم (أيام)").fill("14");
    await form.getByLabel("الأسعار مضاف إليها ضريبة القيمة المضافة").check();
    await form.getByLabel("نسبة الضريبة (٪)").fill("14");
    await expectAccessible(m, "quotation editor");
    await form.getByRole("button", { name: "حفظ المسودة" }).click();
    await expect(m.getByText("حُفظت المسودة. الإجماليات المعروضة أدناه من الخادم.")).toBeVisible();
    await expect(m.getByText(/2,850\.00/)).toBeVisible(); // 2,500 + 14 % VAT, from the server
    await expect(m.getByRole("button", { name: "إرسال العرض" })).toBeDisabled();
    await expect(m.getByText(/الإرسال والسحب: هذا الإجراء متاح لمالك المنشأة فقط/)).toBeVisible();

    // The factory owner submits.
    await f.goto(new URL(m.url()).pathname);
    await f.getByRole("button", { name: "إرسال العرض" }).click();
    await f.getByRole("dialog", { name: "إرسال العرض" }).getByRole("button", { name: "إرسال", exact: true }).click();
    await expect(f.getByText("أُرسل العرض إلى المشتري.")).toBeVisible();
    await expect(f.getByText("العرض المُرسل الحالي")).toBeVisible();
    await expectAccessible(f, "submitted quotation");

    // The buyer sees the state immediately in the invitations list, which
    // never carries prices; since Step 5.3 the received quotations (open as
    // they arrive, PD5-21) show the total as stated by the factory.
    await b.reload();
    await expect(invited.getByText("عرض مُرسل (مراجعة 1)")).toBeVisible();
    await expect(invited.getByText(/2,850/)).toHaveCount(0);
    await expect(b.getByRole("list", { name: "العروض المستلمة" }).getByText(/2,850\.00/)).toBeVisible();
    await expectAccessible(b, "RFQ with invitations");
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

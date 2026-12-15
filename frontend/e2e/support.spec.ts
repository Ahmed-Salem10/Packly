/**
 * Phase 5 regression against the real API: the staff support page's named
 * sections (invitations, orders, order history) under axe. These sections are
 * named with `aria-label`; with `aria-labelledby`, Playwright's Firefox page
 * process crashed during axe scans of the Phase 5 pages (rfq, quotations and
 * award specs), and none of those specs opens this page. A staff viewer reads
 * an awarded RFQ's order, then the RFQ, with axe (every rule) on each view.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedStaff } from "./helpers";
import type { Actor } from "./sourcing";
import { acceptAndDraft, actor, inviteFactories, publishedRfq, submitDraft, verifiedFactory } from "./sourcing";

/** The section named exactly `name`, holding its own level-3 heading. */
async function expectSection(p: Page, name: string): Promise<void> {
  const region = p.getByRole("region", { name, exact: true });
  await expect(region).toBeVisible();
  await expect(region).toHaveAttribute("aria-label", name);
  await expect(region.getByRole("heading", { level: 3, name, exact: true })).toBeVisible();
}

test("B-E (support): order history, invitations and orders sections under axe", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const f = await verifiedFactory(browser, opened, `مصنع الدعم ${stamp}`);
    const b = (await actor(browser, "مالك المشتري", opened)).page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الدعم ${stamp}` });
    const title = `علب للدعم ${stamp}`;
    const rfqPath = await publishedRfq(b, buyerOrg, title);
    await inviteFactories(b, stamp, [f.name]);
    await acceptAndDraft(f.page, f.orgId, title, "2.5");
    await submitDraft(f.page);

    // Close and award, so the RFQ has an order and the order a history.
    await b.goto(rfqPath);
    await b.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
    await b.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();
    await b.goto(`${rfqPath}/compare`);
    await b.getByRole("button", { name: "ترسية على هذا العرض" }).first().click();
    await b.getByRole("dialog", { name: "ترسية الطلب" }).getByRole("button", { name: "ترسية وإصدار أمر الشراء" }).click();
    const heading = b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ });
    await expect(heading).toBeVisible();
    const orderNumber = /(\d+)/.exec((await heading.textContent()) ?? "")?.[1] ?? "";
    expect(orderNumber).not.toBe("");

    // A staff viewer: the order (its history section), then its RFQ.
    const staff = await actor(browser, "موظف الدعم", opened);
    seedStaff(staff.email, "viewer");
    const s = staff.page;
    await s.goto("/admin/sourcing");
    await expect(s.getByRole("heading", { name: "دعم طلبات التسعير والأوامر" })).toBeVisible();
    await s.getByLabel("سبب الاطلاع").selectOption("incident");
    await s.getByLabel("البحث برقم").selectOption("order");
    await s.getByLabel("الرقم").fill(orderNumber);
    await s.getByRole("button", { name: "بحث" }).click();
    await expect(s.getByRole("heading", { name: `أمر شراء رقم ${orderNumber}` })).toBeVisible();
    await expectSection(s, "سجل الأمر");
    await expectAccessible(s, "staff support (order)");

    await s.getByRole("button", { name: /^طلب التسعير رقم/ }).click();
    await expect(s.getByRole("heading", { name: new RegExp(title) })).toBeVisible();
    await expectSection(s, "الدعوات");
    await expectSection(s, "أوامر الشراء");
    await expectAccessible(s, "staff support (RFQ)");
  } finally {
    await Promise.all(opened.map((x) => x.close()));
  }
});

/**
 * Phase 5, Step 5.5, test plan B-E against the real API: accessibility and
 * layout. The comparison at 360 px (no page-level horizontal scroll) with
 * axe; a keyboard-only award (Tab, Enter, Escape returns focus); and the
 * staff support page (audited reads) with axe, used by a staff viewer.
 * axe on the other new pages runs in rfq, quotations, award and orders specs.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedStaff } from "./helpers";
import type { Actor } from "./sourcing";
import { acceptAndDraft, actor, inviteFactories, publishedRfq, submitDraft, verifiedFactory } from "./sourcing";

/** Press Tab until the focused element is the named control (bounded). */
async function tabTo(p: Page, name: string): Promise<void> {
  for (let i = 0; i < 80; i++) {
    await p.keyboard.press("Tab");
    const focused = await p.evaluate(() => {
      const el = document.activeElement;
      return el ? (el.getAttribute("aria-label") ?? el.textContent).trim() : "";
    });
    if (focused === name) return;
  }
  throw new Error(`could not reach "${name}" with the keyboard`);
}

test("B-E: comparison at 360 px, keyboard-only award, staff support page", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const f = await verifiedFactory(browser, opened, `مصنع العرض ${stamp}`);
    const g = await verifiedFactory(browser, opened, `مصنع الطول ${stamp}`);
    const b = (await actor(browser, "مالك المشتري", opened)).page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري التخطيط ${stamp}` });
    const title = `علب للتخطيط ${stamp}`;
    const rfqPath = await publishedRfq(b, buyerOrg, title);
    await inviteFactories(b, stamp, [f.name, g.name]);
    for (const [factory, price] of [
      [f, "2.5"],
      [g, "1234567.8912"],
    ] as const) {
      await acceptAndDraft(factory.page, factory.orgId, title, price);
      await submitDraft(factory.page);
    }
    await b.goto(rfqPath);
    await b.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
    await b.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();

    // The comparison at 360 px: the page itself never scrolls sideways.
    await b.setViewportSize({ width: 360, height: 740 });
    await b.goto(`${rfqPath}/compare`);
    await expect(b.getByRole("button", { name: "ترسية على هذا العرض" }).first()).toBeAttached();
    const overflow = await b.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(1);
    await expectAccessible(b, "comparison at 360 px");

    // Keyboard only: open the award dialog, Escape returns focus, then award.
    await b.setViewportSize({ width: 1280, height: 800 });
    await b.reload();
    await expect(b.getByRole("button", { name: "ترسية على هذا العرض" }).first()).toBeVisible();
    await tabTo(b, "ترسية على هذا العرض");
    await b.keyboard.press("Enter");
    const dialog = b.getByRole("dialog", { name: "ترسية الطلب" });
    await expect(dialog).toBeVisible();
    await b.keyboard.press("Escape");
    await expect(dialog).toHaveCount(0);
    await expect(b.getByRole("button", { name: "ترسية على هذا العرض" }).first()).toBeFocused();
    await b.keyboard.press("Enter");
    await expect(dialog).toBeVisible();
    await tabTo(b, "ترسية وإصدار أمر الشراء");
    await b.keyboard.press("Enter");
    const heading = b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ });
    await expect(heading).toBeVisible();
    const orderNumber = /(\d+)/.exec((await heading.textContent()) ?? "")?.[1] ?? "";

    // A staff viewer reads the order through the audited support page.
    const staff = await actor(browser, "موظف الدعم", opened);
    seedStaff(staff.email, "viewer");
    const s = staff.page;
    await s.goto("/admin/sourcing");
    await expect(s.getByRole("heading", { name: "دعم طلبات التسعير والأوامر" })).toBeVisible();
    await expectAccessible(s, "staff support (empty)");
    await s.getByLabel("سبب الاطلاع").selectOption("customer_request");
    await s.getByLabel("البحث برقم").selectOption("order");
    await s.getByLabel("الرقم").fill(orderNumber);
    await s.getByRole("button", { name: "بحث" }).click();
    await expect(s.getByRole("heading", { name: `أمر شراء رقم ${orderNumber}` })).toBeVisible();
    await expect(s.getByText(f.name).first()).toBeVisible();
    await s.getByRole("button", { name: /^طلب التسعير رقم/ }).click();
    await expect(s.getByRole("heading", { name: new RegExp(title) })).toBeVisible();
    await expectAccessible(s, "staff support (RFQ)");
  } finally {
    await Promise.all(opened.map((x) => x.close()));
  }
});

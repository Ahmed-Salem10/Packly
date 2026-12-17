/**
 * Phase 6A.6 against the real API (decision record A-9; the browser-test
 * server runs with the suggestions flag on): a factory adds a product with
 * an empty product type (the D6 note is shown), a buyer opens a published
 * RFQ and sees the factory suggested with each item's status as text, the
 * panel is accessible, right-to-left and fits a phone, inviting from it
 * goes through the normal keyed invite, and a viewer never sees it.
 */
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership } from "./helpers";
import { actor, type Actor, publishedRfq, verifiedFactory } from "./sourcing";

const NOTE_START = "تحديد نوع المنتج يساعد على مطابقة منتجك مع طلبات المشترين بدقة.";

test("a buyer sees suggested factories with item statuses and invites from them", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const factoryName = `مصنع الاقتراحات ${stamp}`;

    // The factory: verified and listed (test seed), one product of the first
    // packaging type with the product type left empty and no materials.
    const factory = await verifiedFactory(browser, opened, factoryName);
    const f = factory.page;
    await f.goto(`/o/${factory.orgId}/factory/products`);
    await f.getByRole("button", { name: "إضافة منتج أو خدمة" }).click();
    await f.getByLabel("نوع التغليف").selectOption({ index: 1 });
    const productType = f.getByRole("combobox", { name: "نوع المنتج (اختياري)" });
    await expect(productType).toHaveAccessibleDescription(new RegExp(`^${NOTE_START}`));
    await expect(f.getByText(NOTE_START)).toBeVisible();
    await expect(productType).toHaveValue("");
    await f.getByLabel("وصف مختصر").fill("علب كرتون للاقتراحات");
    await f.getByLabel("الحد الأدنى للطلب", { exact: true }).fill("500");
    await f.getByLabel("مدة التنفيذ", { exact: true }).fill("10");
    await expectAccessible(f, "capability form with the product type note");
    await f.getByRole("button", { name: "إضافة", exact: true }).click();
    await expect(f.getByRole("list", { name: "المنتجات والخدمات" })).toContainText("علب كرتون للاقتراحات");

    // The buyer owner publishes an RFQ (first packaging type, 1000 pieces).
    const bOwner = await actor(browser, "مالك مشتري الاقتراحات", opened);
    const b = bOwner.page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الاقتراحات ${stamp}` });
    const rfqPath = await publishedRfq(b, buyerOrg, `علب للاقتراحات ${stamp}`);

    const panel = b.getByRole("region", { name: "مصانع مقترحة" });
    await expect(panel.getByRole("heading", { level: 3, name: "مصانع مقترحة" })).toBeVisible();
    const list = panel.getByRole("list", { name: "المصانع المقترحة" });
    const row = list.getByRole("listitem").filter({ hasText: factoryName }).first();
    await expect(row).toBeVisible();
    await expect(row).toContainText("يغطي 1 من 1 بند");
    const items = row.getByRole("list", { name: `مطابقة البنود: ${factoryName}` });
    await expect(items).toContainText("البند 1: علبة 30 سم");
    await expect(items).toContainText("لم يذكر المصنع خاماته");
    await expect(items).toContainText("الكمية تفي بالحد الأدنى المذكور");
    await expect(b.locator("html")).toHaveAttribute("dir", "rtl");
    await expectAccessible(b, "RFQ with suggested factories");

    // A phone: the panel fits without sideways scrolling.
    await b.setViewportSize({ width: 390, height: 844 });
    await expect(row).toBeVisible();
    expect(await b.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expectAccessible(b, "RFQ with suggested factories (mobile)");
    await b.setViewportSize({ width: 1280, height: 720 });

    // Inviting: the existing keyed invite; the factory is then invited and
    // no longer suggested.
    await row.getByRole("checkbox").check();
    await panel.getByRole("button", { name: "دعوة المصانع المختارة (1)" }).click();
    await expect(b.getByText("أُرسلت 1 دعوة.")).toBeVisible();
    await expect(b.getByRole("list", { name: "الدعوات" }).getByText(factoryName)).toBeVisible();
    await expect(list.getByRole("listitem").filter({ hasText: factoryName })).toHaveCount(0);

    // A viewer of the buyer never sees the panel (the server would refuse).
    const viewer = await actor(browser, "مشاهد الاقتراحات", opened);
    seedMembership(buyerOrg, viewer.email, "viewer");
    await viewer.page.goto(rfqPath);
    await expect(viewer.page.getByRole("region", { name: "المصانع المدعوة" })).toBeVisible();
    await expect(viewer.page.getByRole("region", { name: "مصانع مقترحة" })).toHaveCount(0);
  } finally {
    for (const a of opened) await a.close();
  }
});

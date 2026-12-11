/**
 * Step 2.7 against the real API (design 8, E8): a staff viewer sees the
 * organization directory and the organization, but no verification control;
 * a staff member verifies the (buyer) organization and the audit event appears.
 * Non-staff get the not-found page. axe on every new screen.
 */
import type { Browser, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedStaff, signUp } from "./helpers";

async function actor(browser: Browser, name: string): Promise<{ page: Page; email: string }> {
  const page = await (await browser.newContext()).newPage();
  const email = await signUp(page, name);
  return { page, email };
}

async function openOrganization(page: Page, orgName: string) {
  await page.goto("/admin/organizations");
  await expect(page.getByRole("heading", { level: 1, name: "المنشآت" })).toBeVisible();
  await page.getByRole("list", { name: "المنشآت" }).getByRole("link", { name: new RegExp(orgName) }).click();
  await expect(page.getByRole("heading", { level: 1, name: orgName })).toBeVisible();
}

test("E8: a staff viewer cannot verify; a staff member verifies and the event appears", async ({ browser }) => {
  test.setTimeout(150_000); // three sign-ups; Windows WebKit is slow (like app-flows)
  // A buyer: since Phase 4 the legacy switch is for buyers only; factories are
  // verified through the review workflow (409 verification_workflow_required,
  // covered by factory.spec.ts).
  const tenant = await actor(browser, "مالك المتجر");
  const orgName = `متجر التوثيق ${Date.now()}`;
  await createOrganization(tenant.page, { type: "buyer", name: orgName });

  // Not staff: the staff pages are not found and the menu has no staff section.
  await tenant.page.goto("/admin/organizations");
  await expect(tenant.page.getByRole("heading", { level: 1, name: "المنشآت" })).toHaveCount(0);
  await expect(tenant.page.getByRole("navigation", { name: "فريق Packly" })).toHaveCount(0);

  const viewer = await actor(browser, "مشاهد الفريق");
  seedStaff(viewer.email, "viewer");
  await viewer.page.reload();
  await expect(viewer.page.getByRole("navigation", { name: "فريق Packly" })).toBeVisible();
  await openOrganization(viewer.page, orgName);
  await expect(viewer.page.getByText("غير موثقة")).toBeVisible();
  await expect(viewer.page.getByRole("button", { name: "توثيق المنشأة" })).toHaveCount(0);
  await expectAccessible(viewer.page, "staff viewer organization page");

  const member = await actor(browser, "عضو الفريق");
  seedStaff(member.email, "member");
  await member.page.reload();
  await openOrganization(member.page, orgName);
  await member.page.getByRole("button", { name: "توثيق المنشأة" }).click();
  await expect(member.page.getByText("تم توثيق المنشأة.")).toBeVisible();
  const events = member.page.getByRole("list", { name: "سجل التدقيق" });
  await expect(events.getByText("تغيير حالة التوثيق: موثقة")).toBeVisible();
  await expectAccessible(member.page, "staff member after verifying");

  // The directory reflects the change.
  await member.page.goto("/admin/organizations");
  await expect(member.page.getByRole("list", { name: "المنشآت" }).getByRole("link", { name: new RegExp(orgName) })).toContainText("موثقة");
  await expectAccessible(member.page, "staff directory");
  // Step 2.8 (B4): the staff screens at phone width, without sideways scrolling.
  await member.page.setViewportSize({ width: 390, height: 844 });
  await expectAccessible(member.page, "staff directory (mobile)");
  expect(await member.page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await openOrganization(member.page, orgName);
  await expectAccessible(member.page, "staff organization page (mobile)");
  expect(await member.page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

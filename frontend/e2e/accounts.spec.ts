/**
 * Staff account controls, subscriptions and dark mode against the real API.
 * axe on every new screen, in light and dark, and at phone width.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { expectAccessible, seedStaffOwner } from "./helpers";
import type { Actor } from "./sourcing";
import { actor, verifiedFactory } from "./sourcing";

const opened: Actor[] = [];
test.afterEach(async () => {
  for (const a of opened.splice(0)) await a.page.context().close();
});

async function confirm(page: Page, name: string, reason?: string) {
  await page.getByRole("button", { name }).click();
  const dialog = page.getByRole("dialog");
  if (reason !== undefined) await dialog.getByLabel("السبب").fill(reason);
  await dialog.getByRole("button", { name }).click();
  await expect(dialog).toHaveCount(0);
}

test("staff record a subscription, block RFQs, and suspend and restore a factory", async ({ browser }) => {
  test.setTimeout(180_000);
  const name = `مصنع الاشتراك ${Date.now()}`;
  const factory = await verifiedFactory(browser, opened, name);
  const f = factory.page;
  await f.goto(`/o/${factory.orgId}`);
  await expect(f.getByRole("region", { name: "الاشتراك" }).getByText("بدون اشتراك")).toBeVisible();
  await expectAccessible(f, "factory dashboard with the subscription card");

  const staff = await actor(browser, "مالك Packly", opened);
  seedStaffOwner(staff.email);
  const s = staff.page;
  await s.goto(`/admin/organizations/${factory.orgId}`);
  await expect(s.getByRole("heading", { name: "التحكم في الحساب" })).toBeVisible();
  await expectAccessible(s, "account controls");

  await s.getByRole("button", { name: "تفعيل اشتراك" }).click();
  await s.getByRole("dialog").getByRole("radio", { name: /3 شهور/ }).check();
  await expect(s.getByRole("dialog").getByLabel("المبلغ المدفوع (جنيه)")).toHaveValue("2000");
  await expectAccessible(s, "subscription dialog");
  await s.getByRole("dialog").getByRole("button", { name: "تفعيل اشتراك" }).click();
  await expect(s.getByRole("list", { name: "سجل الاشتراكات" })).toContainText("2,000 جنيه");
  await f.reload();
  await expect(f.getByRole("region", { name: "الاشتراك" }).getByText("ساري", { exact: true })).toBeVisible();

  await confirm(s, "منع الطلبات", "تأخير متكرر");
  await f.reload();
  await expect(f.getByRole("alert")).toContainText("تأخير متكرر");

  await confirm(s, "إيقاف الحساب", "مستندات غير صحيحة");
  await f.goto(`/o/${factory.orgId}/orders`);
  await expect(f.getByRole("heading", { level: 1, name: "حساب المنشأة موقوف" })).toBeVisible();
  await expect(f.getByText("مستندات غير صحيحة")).toBeVisible();
  await expectAccessible(f, "suspended organization");

  await confirm(s, "إعادة تشغيل الحساب");
  await f.getByRole("button", { name: "تحديث" }).click();
  await expect(f.getByRole("heading", { level: 1, name: "حساب المنشأة موقوف" })).toHaveCount(0);
  await s.setViewportSize({ width: 390, height: 844 });
  await expectAccessible(s, "account controls (mobile)");
  expect(await s.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
});

test("dark mode is remembered, readable, and leaves the landing page light", async ({ browser }) => {
  test.setTimeout(150_000);
  const factory = await verifiedFactory(browser, opened, `مصنع داكن ${Date.now()}`);
  const f = factory.page;
  // Dark is the default; the switch turns it off and on.
  const toggle = f.getByRole("button", { name: "الوضع الداكن" });
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "false");
  await toggle.click();
  await expect(toggle).toHaveAttribute("aria-pressed", "true");
  for (const path of ["", "/factory/profile", "/factory/products", "/factory/verification", "/members", "/orders", "/rfq-invitations", "/settings"]) {
    await f.goto(`/o/${factory.orgId}${path}`);
    await expect(f.locator("html")).toHaveAttribute("data-theme", "dark");
    await expect(f.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(f.locator("[aria-busy=true]")).toHaveCount(0);
    await expectAccessible(f, `dark ${path || "dashboard"}`);
  }
  // On a phone the switch is in the account menu.
  await f.setViewportSize({ width: 390, height: 844 });
  await expect(toggle).toBeHidden();
  await f.getByRole("button", { name: /قائمة الحساب/ }).click();
  await f.getByRole("menuitem", { name: "الوضع الفاتح" }).click();
  await expect(f.locator("html")).toHaveAttribute("data-theme", "light");
  await f.getByRole("button", { name: /قائمة الحساب/ }).click();
  await f.getByRole("menuitem", { name: "الوضع الداكن" }).click();
  // Signed out, the same browser: the sign-in page is dark, the landing page is not.
  await f.context().clearCookies();
  await f.goto("/login");
  await expect(f.getByRole("heading", { level: 1 })).toBeVisible();
  await expect(f.locator("html")).toHaveAttribute("data-theme", "dark");
  await expectAccessible(f, "dark sign-in");
  await f.goto("/");
  await expect(f.locator("html")).toHaveAttribute("data-theme", "light");
});

/**
 * Step 2.4 against the real API (plan 4.4): E1 (register → welcome → create
 * → organization home), E2 (switch organizations with no new code), the
 * creation limit's Arabic 429 message, owner edits, and a non-member who
 * opens another organization's URL. axe on every new screen.
 */
import { expect, test } from "@playwright/test";
import {
  backendEvents,
  createOrganization,
  expectAccessible,
  home,
  orgSwitcher,
  seedMembership,
  signUp,
} from "./helpers";

const ORG_URL = /\/o\/[0-9a-f-]{36}$/;

test("E1: a new user lands on the welcome screen and creates a buyer organization", async ({ page }) => {
  await signUp(page, "منى عادل");
  await expect(page).toHaveURL(/\/welcome$/);
  await expect(home(page)).toHaveText("أهلاً منى");
  // The setup steps, on a page without the app's menu.
  await expect(page.getByRole("navigation", { name: "التنقل الرئيسي" })).toHaveCount(0);
  await expect(orgSwitcher(page)).toHaveCount(0);
  await expectAccessible(page, "welcome");

  // Validation state: nothing chosen, then nothing typed.
  await page.getByRole("button", { name: "التالي" }).click();
  await expect(page.getByText("اختار الأول: علامة تجارية أو مصنع.")).toBeVisible();
  await page.getByRole("radio", { name: /^مشتري/ }).check();
  await page.getByRole("button", { name: "التالي" }).click();
  await page.getByRole("button", { name: "إنشاء المنشأة" }).click();
  await expect(page.getByText("اكتب اسم المنشأة.")).toBeVisible();
  await expectAccessible(page, "setup details (errors)");

  await page.getByLabel("اسم المنشأة").fill("  شركة الأمل للتعبئة  ");
  await page.getByRole("button", { name: "إنشاء المنشأة" }).click();

  await expect(page).toHaveURL(ORG_URL);
  await expect(page.getByRole("heading", { level: 1, name: "شركة الأمل للتعبئة" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("تم إنشاء المنشأة");
  await expect(page.getByText("مشتري / علامة تجارية").first()).toBeVisible();
  await expect(page.getByText("غير موثقة")).toBeVisible();
  const facts = page.locator("dl");
  await expect(facts).toContainText("مالك");
  await expect(facts).toContainText("1");
  await expect(facts).toContainText("لم يُضف عنوان بعد");
  await expect(orgSwitcher(page)).toContainText("شركة الأمل للتعبئة");
  await expectAccessible(page, "organization home");

  // The root now opens this organization, also after a reload.
  // So do the start and creation pages: a brand owner has one organization.
  for (const path of ["/welcome", "/organizations/new", "/"]) {
    await page.goto(path);
    await expect(page).toHaveURL(ORG_URL);
  }
  await expect(page.getByRole("heading", { level: 1, name: "شركة الأمل للتعبئة" })).toBeVisible();
});

test("a new factory fills in its details in the setup steps", async ({ page }) => {
  await signUp(page, "سيف نبيل");
  await page.getByRole("radio", { name: /^مصنع/ }).check();
  await page.getByRole("button", { name: "التالي" }).click();
  const name = `مصنع الخطوات ${Date.now()}`;
  await page.getByLabel("اسم المصنع").fill(name);
  await page.getByLabel("المحافظة").selectOption({ label: "القاهرة" });
  await page.getByLabel(/^نبذة عن المصنع/).fill("علب كرتون مطبوعة.");
  await expectAccessible(page, "setup factory details");
  await page.getByRole("button", { name: "التالي" }).click();
  await page.getByLabel("رقم الواتساب").fill(`010${String(Date.now()).slice(-8)}`);
  await page.getByRole("checkbox", { name: "بوصّل لكل المحافظات" }).check();
  await expectAccessible(page, "setup factory contact");
  await page.getByRole("button", { name: "إنشاء المنشأة" }).click();
  await expect(page).toHaveURL(ORG_URL);
  await page.goto(`${page.url()}/factory/profile`);
  await expect(page.getByLabel("اسم المصنع")).toHaveValue(name);
  await expect(page.getByLabel(/^نبذة عن المصنع/)).toHaveValue("علب كرتون مطبوعة.");
});

test("owner edits the profile; the switcher and page follow the server", async ({ page }) => {
  await signUp(page);
  // A buyer: factory organizations get the Phase 4 menu and dashboard
  // (factory.spec.ts); the organization settings page is the same for both.
  const orgId = await createOrganization(page, { type: "buyer", name: "مصنع الدلتا", address: "طنطا" });
  await page.getByRole("link", { name: "ملف المنشأة" }).first().click();
  await expect(page).toHaveURL(new RegExp(`/o/${orgId}/settings$`));
  const save = page.getByRole("button", { name: "حفظ التغييرات" });
  await expect(save).toBeDisabled();
  await expectAccessible(page, "settings (owner)");

  await page.getByLabel("اسم المنشأة").fill("");
  await save.click();
  await expect(page.getByText("اكتب اسم المنشأة.")).toBeVisible();

  await page.getByLabel("اسم المنشأة").fill("مصنع الدلتا الحديث");
  await page.getByLabel("العنوان (اختياري)").fill("");
  await save.click();
  await expect(page.getByRole("status").filter({ hasText: "تم حفظ التغييرات." })).toBeVisible();
  await expect(orgSwitcher(page)).toContainText("مصنع الدلتا الحديث");

  await page.reload();
  await expect(page.getByLabel("اسم المنشأة")).toHaveValue("مصنع الدلتا الحديث");
  await expect(page.getByLabel("العنوان (اختياري)")).toHaveValue("");
  await page.getByRole("link", { name: "الرئيسية" }).click();
  await expect(page.locator("dl")).toContainText("لم يُضف عنوان بعد");
});

test("E2: switching organizations needs no new code; the address and menu update", async ({ page, browser }) => {
  const email = await signUp(page);
  // A brand owner has one organization; the second one comes from an invitation.
  const other = await browser.newContext();
  const factoryOwner = await other.newPage();
  await signUp(factoryOwner);
  const factory = await createOrganization(factoryOwner, { type: "factory", name: "مصنع الكرتون" });
  await other.close();
  const buyer = await createOrganization(page, { type: "buyer", name: "متجر الورد" });
  seedMembership(factory, email, "member");
  await page.goto(`/o/${factory}`);
  // A new code would mean a new sign-in; switching must not need one.
  const signInsBefore = backendEvents("auth.signed_in");

  await expect(page).toHaveURL(new RegExp(`/o/${factory}$`));
  await orgSwitcher(page).click();
  const menu = page.getByRole("menu");
  await expect(menu.getByRole("menuitem")).toHaveCount(2); // no "new": a brand owner has one organization
  await expectAccessible(page, "organization switcher");
  await menu.getByRole("menuitem", { name: /متجر الورد/ }).click();

  await expect(page).toHaveURL(new RegExp(`/o/${buyer}$`));
  await expect(page.getByRole("heading", { level: 1, name: "متجر الورد" })).toBeVisible();
  await expect(orgSwitcher(page)).toContainText("متجر الورد");
  const nav = page.getByRole("navigation", { name: "التنقل الرئيسي" });
  await expect(nav.getByRole("link", { name: "ملف المنشأة" })).toHaveAttribute("href", `/o/${buyer}/settings`);
  await expect(page.locator("aside")).toContainText("مشتري / علامة تجارية");

  await orgSwitcher(page).click();
  await page.getByRole("menuitem", { name: /مصنع الكرتون/ }).click();
  await expect(page).toHaveURL(new RegExp(`/o/${factory}$`));
  await expect(page.locator("aside")).toContainText("مصنع");
  expect(backendEvents("auth.signed_in")).toBe(signInsBefore);
  await expect(page.getByLabel("كود التأكيد")).toHaveCount(0);

  // Mobile: the switcher stays in the header; the drawer shows this organization's menu.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(orgSwitcher(page)).toBeVisible();
  await page.getByRole("button", { name: "فتح القائمة" }).click();
  const drawer = page.getByRole("dialog", { name: "القائمة" });
  await expect(drawer.getByRole("link", { name: "إعدادات المنشأة" })).toHaveAttribute("href", `/o/${factory}/settings`);
  await expectAccessible(page, "mobile drawer with organization");
});

test("the sixth organization in an hour is refused with an Arabic message", async ({ page }) => {
  await signUp(page);
  for (let i = 1; i <= 5; i++) {
    await createOrganization(page, { type: "factory", name: `منشأة ${i}` });
  }
  await page.goto("/organizations/new");
  await expect(page.getByRole("radio", { name: /^مشتري/ })).toHaveCount(0);
  await page.getByRole("radio", { name: /^مصنع/ }).check();
  await page.getByLabel("اسم المنشأة").fill("منشأة 6");
  await page.getByRole("button", { name: "إنشاء المنشأة" }).click();
  const alert = page.getByRole("alert");
  await expect(alert).toContainText("وصلت إلى الحد المسموح لإنشاء المنشآت (5 في الساعة و20 في اليوم).");
  await expect(alert).toContainText(/حاول مرة أخرى بعد \d+ دقيقة|حاول مرة أخرى بعد دقيقة واحدة/);
  await expect(page).toHaveURL(/\/organizations\/new$/);
  await expectAccessible(page, "creation limit message");
  await orgSwitcher(page).click();
  await expect(page.getByRole("menuitem", { name: /منشأة 6/ })).toHaveCount(0);
});

test("a non-member opening another organization's URL sees not-found and no data", async ({ browser }) => {
  const ownerContext = await browser.newContext();
  const owner = await ownerContext.newPage();
  await signUp(owner);
  const orgId = await createOrganization(owner, { type: "factory", name: "مصنع سري", address: "العاشر من رمضان" });
  await ownerContext.close();

  const strangerContext = await browser.newContext();
  const stranger = await strangerContext.newPage();
  await signUp(stranger);
  for (const path of [`/o/${orgId}`, `/o/${orgId}/settings`]) {
    await stranger.goto(path);
    await expect(stranger.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeVisible();
    await expect(stranger.getByText("مصنع سري")).toHaveCount(0);
    await expect(stranger.getByText("العاشر من رمضان")).toHaveCount(0);
  }
  await stranger.goto("/o/not-a-uuid");
  await expect(stranger.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeVisible();
  await strangerContext.close();
});

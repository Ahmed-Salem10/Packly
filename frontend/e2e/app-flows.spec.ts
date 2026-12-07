/** Step 2.2 screens against the real API: sign-in, registration, states, accessibility. */
import { expect, test } from "@playwright/test";
import {
  expectAccessible,
  freshEmail,
  home,
  openUserMenu,
  readCode,
  signInWithCode,
  signUp,
  waitForCooldown,
} from "./helpers";

test("a protected page sends a signed-out visitor to sign-in and back", async ({ page }) => {
  await page.goto("/somewhere/deep?x=1");
  await expect(page).toHaveURL(/\/login\?next=%2Fsomewhere%2Fdeep%3Fx%3D1$/);
  await expect(page.locator("html")).toHaveAttribute("dir", "rtl");
  await expect(page.locator("html")).toHaveAttribute("lang", "ar");
  await expectAccessible(page, "login");
});

test("registration: wrong code, then the right one, then profile", async ({ page }) => {
  const email = freshEmail("reg");
  await page.goto("/register");
  await page.getByRole("button", { name: "أرسل الكود" }).click();
  await expect(page.getByText("اكتب بريداً إلكترونياً صحيحاً")).toBeVisible();
  await expectAccessible(page, "register (validation error)");
  await page.getByLabel("البريد الإلكتروني").fill(email);
  await page.getByRole("button", { name: "أرسل الكود" }).click();
  const code = await readCode(email);
  await expectAccessible(page, "code step");
  const wrong = code === "000000" ? "111111" : "000000";
  await page.getByLabel("كود الدخول").fill(wrong);
  await page.getByRole("button", { name: "تأكيد الكود" }).click();
  await expect(page.getByRole("alert")).toContainText("الكود غير صحيح");
  await page.getByLabel("كود الدخول").fill(code);
  await page.getByRole("button", { name: "تأكيد الكود" }).click();
  await page.getByLabel("الاسم").fill("سارة منصور");
  await page.getByLabel("رقم الموبايل (اختياري)").fill("123");
  await page.getByRole("button", { name: "إنشاء الحساب" }).click();
  await expect(page.getByText("اكتب رقم موبايل مصرياً صحيحاً")).toBeVisible();
  await page.getByLabel("رقم الموبايل (اختياري)").fill(`010${String(Date.now()).slice(-8)}`);
  await page.getByRole("button", { name: "إنشاء الحساب" }).click();
  await expect(home(page)).toHaveText("أهلاً سارة");
  await expect(page.getByRole("heading", { name: "لا تنتمي إلى أي منشأة بعد" })).toBeVisible();
  await expectAccessible(page, "home");
});

test("sign out, then sign in again with an emailed code (Arabic digits accepted)", async ({ page }) => {
  test.setTimeout(150_000);
  const email = await signUp(page, "أحمد سالم");
  const first = await readCode(email);
  // A new history entry that shows account data (the email in the header).
  await page.goto("/no-such-page");
  await expect(page.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeVisible();
  await expectAccessible(page, "not found");
  await expect(page.getByText(email)).toBeVisible();
  await openUserMenu(page);
  await page.getByRole("menuitem", { name: "تسجيل الخروج" }).click();
  await expect(page).toHaveURL(/\/login$/);
  // E9: after logout, Back shows no account data. Logout replaced the
  // /no-such-page entry, so Back returns to the document where sign-up landed:
  // /welcome for a user without an organization (Step 2.4). That document
  // loads afresh, signed out and without this tab's in-memory logout flag, so
  // the guard keeps the address it was asked for, like any protected page.
  await page.goBack();
  await expect(page).toHaveURL(/\/login\?next=%2Fwelcome$/);
  await expect(home(page)).toHaveCount(0);
  await expect(page.getByText(email)).toHaveCount(0);
  await page.goto("/login");
  await page.getByLabel("البريد الإلكتروني").fill(email);
  await page.getByRole("button", { name: "أرسل الكود" }).click();
  // The per-address cooldown answers 429; the page says so in Arabic.
  await expect(page.getByRole("alert")).toContainText("محاولات كثيرة في وقت قصير. حاول مرة أخرى بعد");
  await waitForCooldown(page, email);
  await page.getByRole("button", { name: "أرسل الكود" }).click();
  const code = await readCode(email, first);
  const arabic = code.replace(/\d/g, (d) => "٠١٢٣٤٥٦٧٨٩"[Number(d)] ?? d);
  await page.getByLabel("كود الدخول").fill(arabic);
  await page.getByRole("button", { name: "تأكيد الكود" }).click();
  await expect(home(page)).toHaveText("أهلاً أحمد");
});

test("sign out of every device ends sessions in other browsers too", async ({ page, browser }) => {
  test.setTimeout(150_000);
  const email = await signUp(page);
  const other = await browser.newContext({ ignoreHTTPSErrors: true });
  const otherPage = await other.newPage();
  await otherPage.goto("/login");
  const previous = await readCode(email);
  await signInWithCode(otherPage, otherPage, email, previous);
  await expect(home(otherPage)).toBeVisible();

  await openUserMenu(page);
  await page.getByRole("menuitem", { name: "الخروج من كل الأجهزة" }).click();
  await expect(page).toHaveURL(/\/login$/);
  // The other browser did not sign out itself: after its next sign-in it goes
  // back to where it was (/welcome, as it has no organization yet).
  await otherPage.reload();
  await expect(otherPage).toHaveURL(/\/login\?next=%2Fwelcome$/);
  await other.close();
});

test("an expired session opens the sign-in dialog over the page and keeps it", async ({ page, context }) => {
  test.setTimeout(150_000);
  const email = await signUp(page);
  // End the session from another tab's point of view: revoke on the server.
  const tab = await context.newPage();
  await tab.goto("/");
  await tab.evaluate(() => fetch("/v1/auth/logout", { method: "POST", mode: "cors", headers: { "X-Packly-CSRF": "1" } }));
  await tab.close();
  // The first page learns at its next API call (no signal was sent).
  await page.waitForTimeout(32_000);
  await page.evaluate(() => window.dispatchEvent(new Event("visibilitychange")));
  const dialog = page.getByRole("dialog", { name: "انتهت الجلسة" });
  await expect(dialog).toBeVisible();
  // The page stays underneath (hidden from assistive tech while the modal is open).
  await expect(page.locator('nav[aria-label="التنقل الرئيسي"]')).toBeAttached();
  const previous = await readCode(email);
  await signInWithCode(page, dialog, email, previous);
  await expect(dialog).toBeHidden();
  await expect(home(page)).toBeVisible();
});

test("mobile: the navigation opens as a drawer", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await signUp(page);
  await expect(page.getByRole("navigation", { name: "التنقل الرئيسي" })).toBeHidden();
  await page.getByRole("button", { name: "فتح القائمة" }).click();
  await expect(page.getByRole("dialog", { name: "القائمة" }).getByRole("link", { name: "البداية" })).toBeVisible();
  await expectAccessible(page, "mobile drawer");
});

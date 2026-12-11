/**
 * Phase 4 against the real API (requirements 5, 12):
 * - J1 onboarding, J3 staff review with an audited download and approval,
 *   J6 a locked-field edit after verification (re-review, PD-7), J5 revocation;
 * - J2 a stale save (409 version_mismatch, the form reloads) and J4 correction
 *   after "changes requested" (accepted documents reused, the flagged one
 *   replaced, the earlier request kept in the history);
 * - isolation: another organization's factory screens are not found;
 * - buyers keep their menu; staff see the vocabulary and the unmapped values.
 * axe on every new screen, and the main screens at 360 px without sideways
 * scrolling.
 */
import type { Browser, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedStaff, seedStaffOwner, seedUnmapped, signUp } from "./helpers";

async function actor(browser: Browser, name: string): Promise<{ page: Page; email: string }> {
  const page = await (await browser.newContext()).newPage();
  const email = await signUp(page, name);
  return { page, email };
}

const PNG = Buffer.concat([Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), Buffer.alloc(64, 1)]);
const PDF = Buffer.from("%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << /Root 1 0 R >>\n%%EOF\n");
const pdf = (name: string) => ({ name, mimeType: "application/pdf", buffer: PDF });
// "Action: item" buttons name the item in a visually hidden span; browsers may
// put a space before it (an absolutely positioned span), so match either way.
const itemAction = (action: string, item: string) => new RegExp(`^${action}\\s*:\\s*${item}$`);
const DOCUMENTS = [
  ["السجل التجاري", "cr.pdf"],
  ["البطاقة الضريبية", "tax.pdf"],
  ["الرخصة الصناعية", "licence.pdf"],
] as const;
const DECIDED = "تم تسجيل القرار وإبلاغ المصنع.";

async function narrow(page: Page, label: string) {
  await page.setViewportSize({ width: 360, height: 800 });
  await expectAccessible(page, `${label} (360 px)`);
  expect(await page.evaluate(() => document.documentElement.scrollWidth), label).toBeLessThanOrEqual(360);
  await page.setViewportSize({ width: 1280, height: 800 });
}

/** Basics and one capability: the factory becomes ready to submit. */
async function setUpFactory(p: Page, orgId: string, orgName: string, { audit = false } = {}) {
  await p.goto(`/o/${orgId}/factory/profile`);
  await p.getByLabel("اسم المصنع").fill(orgName);
  await p.getByLabel("المحافظة").selectOption({ index: 1 });
  await p.getByLabel("رقم الواتساب").fill(`+2010${String(Date.now()).slice(-8)}`);
  await p.getByLabel("التوصيل لكل المحافظات").check();
  if (audit) await expectAccessible(p, "factory profile form");
  await p.getByRole("button", { name: "حفظ البيانات الأساسية" }).click();
  await expect(p.getByText("تم حفظ البيانات الأساسية.")).toBeVisible();

  await p.goto(`/o/${orgId}/factory/products`);
  await p.getByRole("button", { name: "إضافة منتج أو خدمة" }).click();
  await p.getByLabel("نوع التغليف").selectOption({ index: 1 });
  await p.getByLabel("وصف مختصر").fill("علب كرتون مطبوعة");
  await p.getByLabel("الحد الأدنى للطلب", { exact: true }).fill("500");
  await p.getByLabel("مدة التنفيذ", { exact: true }).fill("10");
  if (audit) await expectAccessible(p, "capability form");
  await p.getByRole("button", { name: "إضافة", exact: true }).click();
  await expect(p.getByRole("list", { name: "المنتجات والخدمات" })).toContainText("علب كرتون مطبوعة");
}

async function attach(p: Page, label: string, file: string) {
  await p.getByLabel(new RegExp(`ارفع ${label}`)).setInputFiles(pdf(file));
  // The visible row "name (size)", not the remove button's hidden ": name".
  await expect(p.getByText(new RegExp(`^${file.replace(".", "\\.")} \\(`))).toBeVisible();
}

const SENT = "أُرسل طلب التوثيق. سيراجعه فريق Packly.";

/** A staff member opens the organization's open request from the queue. */
async function openRequest(s: Page, orgName: string) {
  await s.goto("/admin/verification");
  await s.getByRole("list", { name: "طلبات التوثيق المفتوحة" }).getByRole("link", { name: orgName }).click();
  await expect(s.getByRole("heading", { level: 1, name: orgName })).toBeVisible();
}

test("J1, J3, J6, J5: onboarding, review and approval, re-review, then revocation", async ({ browser }) => {
  test.setTimeout(300_000); // two sign-ups and several uploads; Windows WebKit is slow
  const owner = await actor(browser, "مالك المصنع");
  const p = owner.page;
  const orgName = `مصنع المراجعة ${Date.now()}`;
  const orgId = await createOrganization(p, { type: "factory", name: orgName });

  // Dashboard (requirements 6) and the factory menu (requirements 12).
  const nav = p.getByRole("navigation", { name: "التنقل الرئيسي" });
  await expect(nav.getByRole("link", { name: "المستندات والتوثيق" })).toBeVisible();
  await expect(p.getByRole("heading", { name: "اكتمال الملف" })).toBeVisible();
  await expect(p.getByText("غير موثق", { exact: true })).toBeVisible();
  await expectAccessible(p, "factory dashboard (empty)");
  await p.getByRole("link", { name: "متابعة الإعداد" }).click();
  await expect(p.getByRole("heading", { level: 1, name: "إعداد المصنع" })).toBeVisible();
  await expectAccessible(p, "factory setup");

  await setUpFactory(p, orgId, orgName, { audit: true });

  // A gallery image (recommended item).
  await p.goto(`/o/${orgId}/factory/gallery`);
  await p.getByLabel(/أضف صوراً/).setInputFiles({ name: "line.png", mimeType: "image/png", buffer: PNG });
  await expect(p.getByText("أُضيفت الصورة.")).toBeVisible();
  await expect(p.getByRole("list", { name: "صور المعرض بالترتيب" })).toContainText("line.png");
  await expectAccessible(p, "gallery");

  // Documents and submission (owner only, enabled only when ready).
  await p.goto(`/o/${orgId}/factory/verification`);
  const send = p.getByRole("button", { name: "إرسال الطلب" });
  await expect(send).toBeDisabled();
  for (const [label, file] of DOCUMENTS) await attach(p, label, file);
  await expectAccessible(p, "verification documents");
  await expect(send).toBeEnabled();
  await send.click();
  await expect(p.getByText(SENT)).toBeVisible();
  await expect(p.getByText("قيد المراجعة").first()).toBeVisible();
  // Locked while the request is open (PD-3).
  await p.goto(`/o/${orgId}/factory/profile`);
  await expect(p.getByLabel("اسم المصنع")).toBeDisabled();

  // Staff review (J3).
  const staff = await actor(browser, "مراجع التوثيق");
  seedStaff(staff.email, "member");
  const s = staff.page;
  await s.goto("/admin/verification");
  await expect(s.getByRole("link", { name: /قائمة التوثيق/ })).toBeVisible();
  await expectAccessible(s, "verification queue");
  await openRequest(s, orgName);
  await expectAccessible(s, "verification request");
  const download = s.waitForEvent("download");
  await s.getByRole("button", { name: itemAction("تنزيل", "السجل التجاري") }).click();
  expect((await download).suggestedFilename()).toBe("cr.pdf");
  for (const [label] of DOCUMENTS) {
    await s.getByRole("button", { name: itemAction("قبول", label) }).click();
    await expect(s.getByRole("listitem").filter({ hasText: label }).getByText("مقبول")).toBeVisible();
  }
  await narrow(s, "verification request");
  await s.getByRole("button", { name: "اعتماد التوثيق" }).click();
  await expect(s.getByText(DECIDED)).toBeVisible();

  // The factory sees the decision and the in-app notification.
  await p.goto(`/o/${orgId}`);
  await expect(p.getByText("موثق", { exact: true })).toBeVisible();
  await narrow(p, "factory dashboard (verified)");
  await p.goto("/notifications");
  await expect(p.getByText(/تم توثيق منشأتك على Packly/)).toBeVisible();

  // J6: the owner changes a locked field of the verified factory (PD-7): a
  // confirmation, then a re-review while the badge stays.
  await p.goto(`/o/${orgId}/factory/profile`);
  await expect(p.getByText("تعديله يفتح إعادة مراجعة للتوثيق.").first()).toBeVisible();
  await p.getByLabel("اسم المصنع").fill(`${orgName} الجديد`);
  await p.getByRole("button", { name: "حفظ التغييرات" }).click();
  const reReview = p.getByRole("dialog", { name: "فتح إعادة مراجعة؟" });
  await expectAccessible(p, "re-review confirmation");
  await reReview.getByRole("button", { name: "حفظ وفتح إعادة المراجعة" }).click();
  await expect(p.getByText("تم حفظ التغييرات.")).toBeVisible();
  await p.goto(`/o/${orgId}/factory/verification`);
  await expect(p.getByText("موثق — قيد إعادة المراجعة").first()).toBeVisible();
  await expectAccessible(p, "verification (re-review)");
  // Staff approve the re-review: the grant stays.
  await openRequest(s, orgName);
  await expect(s.getByText("إعادة مراجعة").first()).toBeVisible();
  await expect(s.getByRole("radio", { name: "طلب تعديلات" })).toHaveCount(0); // no changes on a re-review
  // Every attached document must be accepted before an approval.
  for (const [label] of DOCUMENTS) {
    await s.getByRole("button", { name: itemAction("قبول", label) }).click();
    await expect(s.getByRole("listitem").filter({ hasText: label }).getByText("مقبول")).toBeVisible();
  }
  await s.getByRole("button", { name: "اعتماد التوثيق" }).click();
  await expect(s.getByText(DECIDED)).toBeVisible();
  await p.reload();
  await expect(p.getByText("موثق", { exact: true }).first()).toBeVisible();

  // J5: revocation with a reason; the badge disappears.
  await s.goto(`/admin/organizations/${orgId}`);
  await expect(s.getByRole("heading", { name: "توثيق المصنع" })).toBeVisible();
  await expect(s.getByRole("button", { name: "توثيق المنشأة" })).toHaveCount(0); // legacy switch: buyers only
  await s.getByRole("button", { name: "إلغاء التوثيق" }).click();
  const dialog = s.getByRole("dialog", { name: "إلغاء توثيق المصنع؟" });
  await expectAccessible(s, "revoke dialog");
  await dialog.getByRole("button", { name: "إلغاء التوثيق" }).click();
  await expect(dialog).toHaveCount(0);
  await p.goto(`/o/${orgId}/factory/verification`);
  await expect(p.getByText("أُلغي التوثيق").first()).toBeVisible();
  await expect(p.getByRole("button", { name: "إرسال الطلب" })).toBeVisible(); // may submit again (PD-4)
});

test("J2, J4: a stale save reloads; after changes requested the flagged document is replaced", async ({ browser }) => {
  test.setTimeout(300_000);
  const owner = await actor(browser, "مالك مصنع التصحيح");
  const p = owner.page;
  const orgName = `مصنع التصحيح ${Date.now()}`;
  const orgId = await createOrganization(p, { type: "factory", name: orgName });
  await setUpFactory(p, orgId, orgName);

  // J2: two tabs edit the profile; the second save carries a stale version.
  const other = await p.context().newPage();
  await p.goto(`/o/${orgId}/factory/profile`);
  await other.goto(`/o/${orgId}/factory/profile`);
  const about = "نبذة عن المصنع (اختياري)";
  await other.getByLabel(about).fill("نبذة من التبويب الآخر");
  await other.getByRole("button", { name: "حفظ التغييرات" }).click();
  await expect(other.getByText("تم حفظ التغييرات.")).toBeVisible();
  await p.getByLabel(about).fill("نبذة قديمة");
  await p.getByRole("button", { name: "حفظ التغييرات" }).click();
  await expect(p.getByText("تغيرت هذه البيانات من جلسة أخرى. أعدنا تحميلها؛ راجعها ثم احفظ مرة أخرى.")).toBeVisible();
  await expect(p.getByLabel(about)).toHaveValue("نبذة من التبويب الآخر");
  await p.getByLabel(about).fill("نبذة بعد إعادة التحميل");
  await p.getByRole("button", { name: "حفظ التغييرات" }).click();
  await expect(p.getByText("تم حفظ التغييرات.")).toBeVisible();
  await other.close();

  await p.goto(`/o/${orgId}/factory/verification`);
  for (const [label, file] of DOCUMENTS) await attach(p, label, file);
  await p.getByRole("button", { name: "إرسال الطلب" }).click();
  await expect(p.getByText(SENT)).toBeVisible();

  // Staff accept two documents, flag the tax card and request changes.
  const staff = await actor(browser, "مراجع التصحيح");
  seedStaff(staff.email, "member");
  const s = staff.page;
  await openRequest(s, orgName);
  await s.getByRole("button", { name: itemAction("قبول", "السجل التجاري") }).click();
  await s.getByRole("button", { name: itemAction("قبول", "الرخصة الصناعية") }).click();
  await s.getByLabel(itemAction("سبب الاستبدال", "البطاقة الضريبية")).selectOption("document_expired");
  await s.getByRole("button", { name: itemAction("يحتاج استبدال", "البطاقة الضريبية") }).click();
  // The recorded reason (a span), not the hidden <option> of the same text.
  await expect(s.getByRole("listitem").filter({ hasText: "البطاقة الضريبية" }).locator("span", { hasText: "مستند منتهي الصلاحية" })).toBeVisible();
  await s.getByRole("radio", { name: "طلب تعديلات" }).check();
  await s.getByRole("group", { name: /الأسباب/ }).getByRole("checkbox").first().check();
  await expectAccessible(s, "request changes");
  await s.getByRole("button", { name: "إرسال طلب التعديلات" }).click();
  await expect(s.getByText(DECIDED)).toBeVisible();

  // J4: the factory sees the outcome; the accepted documents are reused and
  // only the flagged one must be uploaded again.
  await p.reload();
  await expect(p.getByText("مطلوب تعديل").first()).toBeVisible();
  await expect(p.getByText("مقبول سابقاً")).toHaveCount(2);
  const send = p.getByRole("button", { name: "إرسال الطلب" });
  await expect(send).toBeDisabled();
  await expect(p.getByText(/مستندات مطلوبة لم تُرفع بعد: البطاقة الضريبية$/)).toBeVisible();
  await expectAccessible(p, "resubmission");
  await attach(p, "البطاقة الضريبية", "tax-new.pdf");
  await expect(send).toBeEnabled();
  await send.click();
  await expect(p.getByText(SENT)).toBeVisible();
  // The earlier request stays in the history, read-only.
  const history = p.getByRole("list", { name: "سجل طلبات التوثيق" });
  await expect(history).toContainText("مطلوب تعديل");
  await expect(history).toContainText("قيد المراجعة");
  await narrow(p, "verification history");
});

test("isolation: another organization's factory screens are not found", async ({ browser }) => {
  test.setTimeout(150_000);
  const a = await actor(browser, "مالك المصنع الأول");
  const nameA = `مصنع معزول ${Date.now()}`;
  const orgA = await createOrganization(a.page, { type: "factory", name: nameA });
  const b = await actor(browser, "مالك المصنع الثاني");
  await createOrganization(b.page, { type: "factory", name: `مصنع آخر ${Date.now()}` });
  for (const screen of ["", "/factory/profile", "/factory/products", "/factory/gallery", "/factory/verification", "/factory/setup"]) {
    await b.page.goto(`/o/${orgA}${screen}`);
    await expect(b.page.getByRole("heading", { level: 1, name: "الصفحة غير موجودة" }), screen).toBeVisible();
    await expect(b.page.getByText(nameA)).toHaveCount(0);
  }
  await expectAccessible(b.page, "another organization's factory screen");
});

test("buyers keep their menu and cannot open factory screens; staff see the vocabulary", async ({ browser }) => {
  test.setTimeout(150_000);
  const buyer = await actor(browser, "مالك المتجر");
  const orgId = await createOrganization(buyer.page, { type: "buyer", name: `متجر ${Date.now()}` });
  const nav = buyer.page.getByRole("navigation", { name: "التنقل الرئيسي" });
  await expect(nav.getByRole("link", { name: "ملف المنشأة" })).toBeVisible();
  await expect(nav.getByRole("link", { name: "المستندات والتوثيق" })).toHaveCount(0);
  await buyer.page.goto(`/o/${orgId}/factory/profile`);
  await expect(buyer.page.getByLabel("اسم المصنع")).toHaveCount(0);
  await buyer.page.goto("/admin/vocabulary");
  await expect(buyer.page.getByRole("heading", { level: 1, name: "القوائم المرجعية" })).toHaveCount(0);

  const viewer = await actor(browser, "مشاهد القوائم");
  seedStaff(viewer.email, "viewer");
  await viewer.page.goto("/admin/vocabulary");
  await expect(viewer.page.getByRole("heading", { level: 1, name: "القوائم المرجعية" })).toBeVisible();
  await expect(viewer.page.getByText("تعديل القوائم متاح لمالكي فريق Packly فقط.")).toBeVisible();
  await expect(viewer.page.getByRole("button", { name: /^إيقاف/ })).toHaveCount(0);
  await expectAccessible(viewer.page, "vocabulary (staff viewer)");
  await narrow(viewer.page, "vocabulary");

  // An unmapped legacy value (M2): listed with its source; mapping is for
  // staff owners only (the next test maps one).
  const legacy = `محافظة قديمة ${Date.now()}`;
  seedUnmapped(legacy);
  await viewer.page.goto("/admin/vocabulary/unmapped");
  await expect(viewer.page.getByRole("heading", { level: 1, name: "قيم قديمة غير مربوطة" })).toBeVisible();
  const item = viewer.page.getByRole("list", { name: "القيم غير المربوطة" }).getByRole("listitem").filter({ hasText: legacy });
  await expect(item).toContainText("factories.governorate");
  await expect(viewer.page.getByText("الربط متاح لمالكي فريق Packly فقط.")).toBeVisible();
  await expect(item.getByRole("button", { name: "ربط" })).toHaveCount(0);
  await expectAccessible(viewer.page, "unmapped values");
  await narrow(viewer.page, "unmapped values");
  await viewer.page.goto("/admin/verification");
  await expectAccessible(viewer.page, "verification queue (viewer)");
});

test("a staff owner maps an unmapped legacy value to a vocabulary value", async ({ browser }) => {
  test.setTimeout(120_000);
  const owner = await actor(browser, "مالك فريق القوائم");
  seedStaffOwner(owner.email);
  const legacy = `محافظة للربط ${Date.now()}`;
  seedUnmapped(legacy);
  const s = owner.page;
  await s.goto("/admin/vocabulary/unmapped");
  await expect(s.getByRole("heading", { level: 1, name: "قيم قديمة غير مربوطة" })).toBeVisible();
  await expect(s.getByText("الربط متاح لمالكي فريق Packly فقط.")).toHaveCount(0);
  const list = s.getByRole("list", { name: "القيم غير المربوطة" });
  const item = list.getByRole("listitem").filter({ hasText: legacy });
  const choice = item.getByLabel(`القيمة المطابقة لـ «${legacy}»`);
  await expect(choice.locator("option")).not.toHaveCount(1); // the governorate values have loaded
  await expect(item.getByRole("button", { name: "ربط" })).toBeDisabled();
  await choice.selectOption({ label: "الجيزة" });
  await expectAccessible(s, "unmapped values (staff owner)");
  await item.getByRole("button", { name: "ربط" }).click();
  // Mapped: the value leaves the list (the API test checks the factory row and the audit).
  await expect(s.getByText(`«${legacy}»`)).toHaveCount(0);
});

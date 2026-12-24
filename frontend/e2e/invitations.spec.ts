/**
 * Step 2.6 against the real API (design 8, 10): E3 (invite, register, see
 * the badge and the invitation, accept, owner sees the member), decline,
 * cancel, and a member's view of the owner-only page. axe on every new
 * screen and dialog.
 */
import type { Browser, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, freshEmail, signUp } from "./helpers";

interface Actor {
  page: Page;
  email: string;
  close: () => Promise<void>;
}

async function actor(browser: Browser, name: string, email?: string): Promise<Actor> {
  const context = await browser.newContext();
  const page = await context.newPage();
  const used = await signUp(page, name, email);
  return { page, email: used, close: () => context.close() };
}

const pendingList = (page: Page) => page.getByRole("list", { name: "الدعوات المعلقة" });
const badge = (page: Page) => page.getByRole("link", { name: /^دعواتي/ });

async function invite(page: Page, orgId: string, email: string, role: "عضو" | "مشاهدة فقط") {
  await page.goto(`/o/${orgId}/invitations`);
  await expect(page.getByRole("heading", { level: 1, name: "الدعوات" })).toBeVisible();
  await page.getByLabel("البريد الإلكتروني").fill(email);
  await page.getByRole("radio", { name: new RegExp(`^${role}`) }).check();
  await page.getByRole("button", { name: "إرسال الدعوة" }).click();
  await expect(page.getByText(`تمت دعوة ${email}`)).toBeVisible();
  await expect(pendingList(page).getByText(email)).toBeVisible();
}

test("E3: an owner invites an address; the new user registers, accepts and appears as a member", async ({
  browser,
}) => {
  const owner = await actor(browser, "مالكة الدعوات");
  const orgName = `منشأة الدعوات ${Date.now()}`;
  const orgId = await createOrganization(owner.page, { type: "buyer", name: orgName });
  const inviteeEmail = freshEmail("inv");
  await invite(owner.page, orgId, inviteeEmail, "مشاهدة فقط");
  await expectAccessible(owner.page, "owner invitations page");

  const invitee = await actor(browser, "مدعو جديد", inviteeEmail);
  // The welcome steps (no app header) show the invitation, ready to accept.
  await expect(invitee.page.getByRole("heading", { name: "دعوات بانتظارك" })).toBeVisible();
  await expect(invitee.page.getByRole("button", { name: `قبول دعوة ${orgName}` })).toBeVisible();
  await expectAccessible(invitee.page, "welcome with an invitation");
  // Elsewhere in the app the header link counts it.
  await invitee.page.goto("/notifications");
  await expect(badge(invitee.page)).toHaveAccessibleName("دعواتي (1)");
  await badge(invitee.page).click();
  await expect(invitee.page.getByRole("heading", { level: 1, name: "دعواتي" })).toBeVisible();
  await expect(invitee.page.getByText(orgName)).toBeVisible();
  await expect(invitee.page.getByText("غير موثقة")).toBeVisible();
  await expectAccessible(invitee.page, "my invitations");
  await invitee.page.getByRole("button", { name: `قبول دعوة ${orgName}` }).click();
  await expect(invitee.page.getByRole("heading", { level: 1, name: orgName })).toBeVisible();
  await expect(badge(invitee.page)).toHaveAccessibleName("دعواتي");

  // The owner sees the new member; nothing is pending any more.
  await owner.page.goto(`/o/${orgId}/members`);
  await expect(owner.page.getByRole("table", { name: "أعضاء المنشأة" }).getByText("مدعو جديد")).toBeVisible();
  await owner.page.goto(`/o/${orgId}/invitations`);
  await expect(owner.page.getByText("لا توجد دعوات معلقة.")).toBeVisible();

  // A viewer has no invitations entry and the page explains why.
  await expect(invitee.page.getByRole("link", { name: "الدعوات", exact: true })).toHaveCount(0);
  await invitee.page.goto(`/o/${orgId}/invitations`);
  await expect(invitee.page.getByText("إدارة الدعوات متاحة لمالكي المنشأة فقط.")).toBeVisible();
  await expect(pendingList(invitee.page)).toHaveCount(0);

  await invitee.close();
  await owner.close();
});

test("an invitee declines after confirming, and an owner cancels a pending invitation", async ({ browser }) => {
  const owner = await actor(browser, "مالك ثانٍ");
  const orgName = `منشأة الرفض ${Date.now()}`;
  const orgId = await createOrganization(owner.page, { type: "factory", name: orgName });
  const declinerEmail = freshEmail("dec");
  const cancelledEmail = freshEmail("can");
  await invite(owner.page, orgId, declinerEmail, "عضو");
  await invite(owner.page, orgId, cancelledEmail, "عضو");

  // Cancel one, with confirmation.
  await owner.page.getByRole("button", { name: `إلغاء دعوة ${cancelledEmail}` }).click();
  const dialog = owner.page.getByRole("alertdialog", { name: "إلغاء الدعوة" }).or(
    owner.page.getByRole("dialog", { name: "إلغاء الدعوة" }),
  );
  await expect(dialog).toBeVisible();
  await expectAccessible(owner.page, "cancel invitation dialog");
  await dialog.getByRole("button", { name: "إلغاء الدعوة" }).click();
  await expect(owner.page.getByText(`أُلغيت دعوة ${cancelledEmail}.`)).toBeVisible();
  await expect(pendingList(owner.page).getByText(cancelledEmail)).toHaveCount(0);

  // The cancelled address sees nothing; the other declines.
  const cancelled = await actor(browser, "ملغاة", cancelledEmail);
  await cancelled.page.goto("/invitations");
  await expect(cancelled.page.getByText("لا توجد دعوات بانتظارك.")).toBeVisible();
  await cancelled.close();

  const decliner = await actor(browser, "رافض", declinerEmail);
  await decliner.page.goto("/invitations");
  // Step 2.8 (B4): my invitations at phone width, without sideways scrolling.
  await decliner.page.setViewportSize({ width: 390, height: 844 });
  await expect(decliner.page.getByRole("button", { name: `رفض دعوة ${orgName}` })).toBeVisible();
  await expectAccessible(decliner.page, "my invitations (mobile)");
  expect(await decliner.page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await decliner.page.getByRole("button", { name: `رفض دعوة ${orgName}` }).click();
  const confirm = decliner.page.getByRole("alertdialog", { name: "رفض الدعوة" }).or(
    decliner.page.getByRole("dialog", { name: "رفض الدعوة" }),
  );
  await confirm.getByRole("button", { name: "رفض الدعوة" }).click();
  await expect(decliner.page.getByText("لا توجد دعوات بانتظارك.")).toBeVisible();
  await expect(decliner.page.getByRole("link", { name: orgName })).toHaveCount(0);

  await owner.page.reload();
  await expect(owner.page.getByText("لا توجد دعوات معلقة.")).toBeVisible();
  await decliner.close();
  await owner.close();
});

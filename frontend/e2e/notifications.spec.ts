/**
 * Phase 3, Step 3.5 against the real API: an invitation to an existing
 * account produces an in-app notification; the header link counts it, the
 * inbox opens it (marking it read) and email preferences keep security mail
 * on. axe on the inbox.
 */
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, signUp } from "./helpers";

const notificationsLink = (page: import("@playwright/test").Page) =>
  page.getByRole("link", { name: /^الإشعارات/ });

test("an invitation notifies an existing account; reading it and email preferences", async ({ browser }) => {
  const inviteeContext = await browser.newContext();
  const invitee = await inviteeContext.newPage();
  const inviteeEmail = await signUp(invitee, "مستلم الإشعار");
  // The welcome steps have no app header, so start from a page that does.
  await invitee.goto("/invitations");
  await expect(notificationsLink(invitee)).toHaveAccessibleName("الإشعارات");

  const ownerContext = await browser.newContext();
  const owner = await ownerContext.newPage();
  await signUp(owner, "مالك الإشعارات");
  const orgId = await createOrganization(owner, { type: "buyer", name: `منشأة الإشعارات ${Date.now()}` });
  await owner.goto(`/o/${orgId}/invitations`);
  await owner.getByLabel("البريد الإلكتروني").fill(inviteeEmail);
  await owner.getByRole("radio", { name: /^عضو/ }).check();
  await owner.getByRole("button", { name: "إرسال الدعوة" }).click();
  await expect(owner.getByText(`تمت دعوة ${inviteeEmail}`)).toBeVisible();

  await invitee.reload();
  await expect(notificationsLink(invitee)).toHaveAccessibleName("الإشعارات (1 غير مقروء)");
  await notificationsLink(invitee).click();
  await expect(invitee.getByRole("heading", { level: 1, name: "الإشعارات" })).toBeVisible();
  const inbox = invitee.getByRole("region", { name: "صندوق الإشعارات" });
  const item = inbox.getByRole("button", { name: /وصلتك دعوة جديدة/ });
  await expect(item).toContainText("(غير مقروء)");
  await expectAccessible(invitee, "notifications inbox");

  // Preferences: the invitation email can be turned off, security mail cannot.
  const prefs = invitee.getByRole("region", { name: "تفضيلات البريد الإلكتروني" });
  const invitations = prefs.getByRole("checkbox", { name: "دعوات الانضمام" });
  await expect(invitations).toBeChecked();
  await invitations.uncheck();
  await expect(invitations).not.toBeChecked();
  await expect(prefs.getByRole("checkbox", { name: "تنبيهات الأمان والملكية" })).toBeDisabled();
  await invitee.reload();
  await expect(
    invitee.getByRole("region", { name: "تفضيلات البريد الإلكتروني" }).getByRole("checkbox", { name: "دعوات الانضمام" }),
  ).not.toBeChecked();

  // Opening the notification marks it read and goes to the invitations.
  await invitee
    .getByRole("region", { name: "صندوق الإشعارات" })
    .getByRole("button", { name: /وصلتك دعوة جديدة/ })
    .click();
  await expect(invitee.getByRole("heading", { level: 1, name: "دعواتي" })).toBeVisible();
  await expect(notificationsLink(invitee)).toHaveAccessibleName("الإشعارات");

  await ownerContext.close();
  await inviteeContext.close();
});

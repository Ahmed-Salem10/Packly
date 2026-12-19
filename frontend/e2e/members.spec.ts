/**
 * Step 2.5 against the real API (design 15.5): E4–E7, stepping down through
 * a transfer to a co-owner, leaving, a stale page, and the mobile layout.
 * Second members are seeded with `seed-membership` (U1, design 15.6) because
 * invitations arrive in Step 2.6. axe on every new screen and dialog.
 */
import type { Browser, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, orgSwitcher, seedMembership, signUp } from "./helpers";

interface Actor {
  page: Page;
  email: string;
  close: () => Promise<void>;
}

async function actor(browser: Browser, name: string): Promise<Actor> {
  const context = await browser.newContext();
  const page = await context.newPage();
  trackAccessToken(page);
  const email = await signUp(page, name);
  return { page, email, close: () => context.close() };
}

/**
 * The access token the page's session currently holds: the latest one the
 * server issued to this page (sign-in, refresh). Works against the Vite dev
 * server and the production build alike (no source module is imported).
 */
const accessTokens = new WeakMap<Page, string>();
function trackAccessToken(page: Page): void {
  page.on("response", async (response) => {
    if (!response.ok() || response.request().method() !== "POST") return;
    if (!new URL(response.url()).pathname.startsWith("/v1/auth/")) return;
    const body = (await response.json().catch(() => null)) as { access_token?: unknown } | null;
    if (typeof body?.access_token === "string") accessTokens.set(page, body.access_token);
  });
}
function tokenOf(page: Page): string {
  const token = accessTokens.get(page);
  if (token === undefined) throw new Error("this page has no session token yet");
  return token;
}
const membersUrl = (orgId: string) => `/o/${orgId}/members`;
const table = (page: Page) => page.getByRole("table", { name: "أعضاء المنشأة" });
const row = (page: Page, name: string) => table(page).getByRole("row").filter({ hasText: name });

async function openMembers(page: Page, orgId: string): Promise<void> {
  await page.goto(membersUrl(orgId));
  await expect(page.getByRole("heading", { level: 1, name: "الأعضاء" })).toBeVisible();
  await expect(table(page)).toBeVisible();
}

async function rowAction(page: Page, name: string, item: string): Promise<void> {
  await table(page).getByRole("button", { name: `إجراءات ${name}` }).click();
  await page.getByRole("menuitem", { name: item }).click();
}

/** From the page, with its own session token: the request the app's client sends. */
async function changeRoleFromPage(page: Page, orgId: string, userId: string, role: string) {
  return page.evaluate(
    async ([token, org, user, next]) => {
      const response = await fetch(
        `/v1/organizations/${encodeURIComponent(org)}/members/${encodeURIComponent(user)}`,
        {
          method: "PATCH",
          mode: "cors",
          credentials: "same-origin",
          cache: "no-store",
          headers: { Accept: "application/json", "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ role: next }),
        },
      );
      if (response.ok) return { status: 200, code: null as string | null };
      const body = (await response.json().catch(() => null)) as { code?: unknown } | null;
      return { status: response.status, code: typeof body?.code === "string" ? body.code : null };
    },
    [tokenOf(page), orgId, userId, role] as const,
  );
}

async function userIdFromPage(page: Page, orgId: string, email: string): Promise<string> {
  return page.evaluate(
    async ([token, org, address]) => {
      const response = await fetch(`/v1/organizations/${encodeURIComponent(org)}/members?limit=100`, {
        mode: "cors",
        credentials: "same-origin",
          cache: "no-store",
        headers: { Accept: "application/json", Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error(`members list: HTTP ${String(response.status)}`);
      const list = (await response.json()) as { items: { user: { id: string; email: string } }[] };
      const found = list.items.find((m) => m.user.email === address);
      if (!found) throw new Error("member not listed");
      return found.user.id;
    },
    [tokenOf(page), orgId, email] as const,
  );
}

async function changeRoleInUi(page: Page, name: string, label: RegExp, menuItem = "تغيير الدور") {
  await rowAction(page, name, menuItem);
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("radio", { name: label }).check();
  await dialog.getByRole("button", { name: "حفظ الدور" }).click();
  await expect(dialog).toHaveCount(0);
}

test("E4: a demoted member sees the new role and a direct change is refused with 403", async ({ browser }) => {
  const owner = await actor(browser, "Owner Amal");
  const member = await actor(browser, "Member Karim");
  const orgId = await createOrganization(owner.page, { type: "buyer", name: "متجر التحويل" });
  seedMembership(orgId, member.email, "member");

  await openMembers(owner.page, orgId);
  await expect(row(owner.page, "Member Karim")).toContainText("عضو");
  await expectAccessible(owner.page, "members (owner)");
  await rowAction(owner.page, "Member Karim", "تغيير الدور");
  await expectAccessible(owner.page, "role dialog");
  await owner.page.getByRole("dialog").getByRole("radio", { name: /^مشاهدة فقط/ }).check();
  await owner.page.getByRole("button", { name: "حفظ الدور" }).click();
  await expect(owner.page.getByRole("status")).toContainText("تم تغيير دور Member Karim إلى مشاهدة فقط.");
  await expect(row(owner.page, "Member Karim")).toContainText("مشاهدة فقط");

  await openMembers(member.page, orgId);
  await expect(row(member.page, "Member Karim")).toContainText("مشاهدة فقط");
  await expect(member.page.getByRole("button", { name: /^إجراءات/ })).toHaveCount(0);
  await expect(member.page.getByRole("button", { name: "نقل الملكية" })).toHaveCount(0);
  await expectAccessible(member.page, "members (viewer)");
  const ownerId = await userIdFromPage(member.page, orgId, owner.email);
  expect(await changeRoleFromPage(member.page, orgId, ownerId, "viewer")).toEqual({ status: 403, code: "forbidden" });

  await owner.page.reload();
  await expect(row(owner.page, "Owner Amal")).toContainText("مالك");
  await owner.close();
  await member.close();
});

test("E5: a removed member gets not-found with no member data, and the switcher drops it", async ({ browser }) => {
  const owner = await actor(browser, "Owner Hoda");
  const member = await actor(browser, "Member Sami");
  const orgId = await createOrganization(owner.page, { type: "factory", name: "مصنع الإزالة" });
  await createOrganization(member.page, { type: "buyer", name: "متجر سامي" });
  seedMembership(orgId, member.email, "member");
  await openMembers(member.page, orgId);
  await expect(row(member.page, "Owner Hoda")).toBeVisible();

  await openMembers(owner.page, orgId);
  await rowAction(owner.page, "Member Sami", "إزالة من المنشأة");
  const dialog = owner.page.getByRole("dialog", { name: "إزالة Member Sami من المنشأة؟" });
  await expect(dialog.getByRole("button", { name: "إلغاء" })).toBeFocused();
  await expectAccessible(owner.page, "remove dialog");
  await dialog.getByRole("button", { name: "إزالة" }).click();
  await expect(owner.page.getByRole("status")).toContainText("تمت إزالة Member Sami من المنشأة.");
  await expect(row(owner.page, "Member Sami")).toHaveCount(0);

  await member.page.reload();
  await expect(member.page.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeVisible();
  for (const secret of ["Owner Hoda", owner.email, "مصنع الإزالة"]) {
    await expect(member.page.getByText(secret)).toHaveCount(0);
  }
  await orgSwitcher(member.page).click();
  await expect(member.page.getByRole("menuitem", { name: /متجر سامي/ })).toBeVisible();
  await expect(member.page.getByRole("menuitem", { name: /مصنع الإزالة/ })).toHaveCount(0);
  await owner.close();
  await member.close();
});

test("E6: the sole owner hands over; the new sole owner cannot leave or step down", async ({ browser }) => {
  const a = await actor(browser, "Owner Adel");
  const m = await actor(browser, "Member Mona");
  const orgId = await createOrganization(a.page, { type: "buyer", name: "متجر النقل" });
  seedMembership(orgId, m.email, "member");

  await openMembers(a.page, orgId);
  await a.page.getByRole("button", { name: "نقل الملكية" }).click();
  const dialog = a.page.getByRole("dialog", { name: "نقل الملكية" });
  const confirm = dialog.getByRole("button", { name: "تأكيد النقل" });
  await expect(confirm).toBeDisabled();
  await dialog.getByRole("combobox").selectOption({ label: "Member Mona (عضو)" });
  await expect(confirm).toBeDisabled(); // both choices are required
  await dialog.getByRole("radio", { name: /^عضو/ }).check();
  await expect(dialog.getByRole("status")).toHaveText("سيصبح Member Mona مالكاً، وسيصبح دورك: عضو.");
  await expectAccessible(a.page, "transfer dialog");
  await confirm.click();
  await expect(a.page.getByRole("status")).toContainText("تم نقل الملكية.");
  await expect(a.page.getByRole("button", { name: /^إجراءات/ })).toHaveCount(0);
  await expect(a.page.getByRole("button", { name: "نقل الملكية" })).toHaveCount(0);
  await expect(row(a.page, "Owner Adel")).toContainText("عضو");

  await openMembers(m.page, orgId);
  await m.page.getByRole("button", { name: "مغادرة المنشأة" }).click();
  const leave = m.page.getByRole("dialog", { name: "مغادرة المنشأة؟" });
  await expect(leave).toContainText("أنت المالك الوحيد. انقل الملكية أو عيّن مالكاً آخر أولاً.");
  await expect(leave.getByRole("button", { name: "مغادرة" })).toBeDisabled();
  await expectAccessible(m.page, "sole-owner leave dialog");
  await leave.getByRole("button", { name: "إلغاء" }).click();

  // The server holds the rule too: stepping down alone is refused with the Arabic message.
  await rowAction(m.page, "Member Mona", "تغيير دوري");
  const self = m.page.getByRole("dialog", { name: "تغيير دوري" });
  await self.getByRole("radio", { name: /^عضو/ }).check();
  await self.getByRole("button", { name: "حفظ الدور" }).click();
  await expect(self.getByRole("alert")).toHaveText(
    "يجب أن يبقى للمنشأة مالك واحد على الأقل. عيّن مالكاً آخر أولاً.",
  );
  await self.getByRole("button", { name: "إلغاء" }).click();
  await m.page.reload();
  await expect(row(m.page, "Member Mona")).toContainText("مالك");
  await expect(row(m.page, "Owner Adel")).toContainText("عضو");
  await a.close();
  await m.close();
});

test("E7: a user of another organization sees not-found and no names or emails", async ({ browser }) => {
  const owner = await actor(browser, "Owner Rana");
  const orgId = await createOrganization(owner.page, { type: "factory", name: "مصنع خاص" });
  const stranger = await actor(browser, "Stranger Tamer");
  await createOrganization(stranger.page, { type: "buyer", name: "متجر آخر" });
  await stranger.page.goto(membersUrl(orgId));
  await expect(stranger.page.getByRole("heading", { name: "الصفحة غير موجودة" })).toBeVisible();
  const html = await stranger.page.content();
  for (const secret of ["Owner Rana", owner.email, "مصنع خاص"]) expect(html).not.toContain(secret);
  await owner.close();
  await stranger.close();
});

test("step down: transferring to a co-owner disables only 'keep owner'", async ({ browser }) => {
  const a = await actor(browser, "Owner Basma");
  const m = await actor(browser, "Member Nader");
  const orgId = await createOrganization(a.page, { type: "buyer", name: "متجر التنحي" });
  seedMembership(orgId, m.email, "member");
  await openMembers(a.page, orgId);
  await changeRoleInUi(a.page, "Member Nader", /^مالك/);
  await expect(row(a.page, "Member Nader")).toContainText("مالك");

  await rowAction(a.page, "Member Nader", "نقل الملكية إليه");
  const dialog = a.page.getByRole("dialog", { name: "نقل الملكية" });
  await expect(dialog.getByRole("combobox")).toHaveValue(await userIdFromPage(a.page, orgId, m.email));
  await expect(dialog.getByRole("radio", { name: /^أبقى مالكاً/ })).toBeDisabled();
  await expect(dialog.getByRole("radio", { name: /^عضو/ })).toBeEnabled();
  await expect(dialog.getByRole("radio", { name: /^مشاهدة فقط/ })).toBeEnabled();
  await expect(dialog).toContainText("هذا العضو مالك بالفعل. اختر دورك الجديد إن أردت التنحي");
  await dialog.getByRole("radio", { name: /^عضو/ }).check();
  await expect(dialog.getByRole("status")).toHaveText("سيبقى Member Nader مالكاً، وسيصبح دورك: عضو.");
  await expectAccessible(a.page, "transfer to co-owner");
  await dialog.getByRole("button", { name: "تأكيد النقل" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(row(a.page, "Owner Basma")).toContainText("عضو");
  await expect(row(a.page, "Member Nader")).toContainText("مالك");
  await a.close();
  await m.close();
});

test("leave: a seeded member leaves and lands on the welcome screen", async ({ browser }) => {
  const owner = await actor(browser, "Owner Salma");
  const member = await actor(browser, "Member Yasser");
  const orgId = await createOrganization(owner.page, { type: "factory", name: "مصنع المغادرة" });
  seedMembership(orgId, member.email, "viewer");

  await openMembers(member.page, orgId);
  await member.page.getByRole("button", { name: "مغادرة المنشأة" }).click();
  const dialog = member.page.getByRole("dialog", { name: "مغادرة المنشأة؟" });
  await expect(dialog).toContainText("مصنع المغادرة");
  await expectAccessible(member.page, "leave dialog");
  await dialog.getByRole("button", { name: "مغادرة" }).click();
  await expect(member.page).toHaveURL(/\/welcome$/);
  await expect(member.page.getByRole("heading", { name: "لا تنتمي إلى أي منشأة بعد" })).toBeVisible();

  await owner.page.goto(membersUrl(orgId));
  await expect(table(owner.page)).toBeVisible();
  await expect(row(owner.page, "Member Yasser")).toHaveCount(0);
  await owner.close();
  await member.close();
});

test("stale page: a change on a removed member shows member_not_found and refreshes", async ({ browser }) => {
  const a = await actor(browser, "Owner Lina");
  const b = await actor(browser, "Owner Fady");
  const m = await actor(browser, "Member Ola");
  const orgId = await createOrganization(a.page, { type: "buyer", name: "متجر المتزامن" });
  seedMembership(orgId, b.email, "member");
  seedMembership(orgId, m.email, "member");
  await openMembers(a.page, orgId);
  await changeRoleInUi(a.page, "Owner Fady", /^مالك/);

  await openMembers(b.page, orgId);
  await expect(row(b.page, "Member Ola")).toBeVisible();

  await rowAction(a.page, "Member Ola", "إزالة من المنشأة");
  await a.page.getByRole("dialog").getByRole("button", { name: "إزالة" }).click();
  await expect(row(a.page, "Member Ola")).toHaveCount(0);

  // B's page still lists Ola.
  await rowAction(b.page, "Member Ola", "تغيير الدور");
  const dialog = b.page.getByRole("dialog");
  await dialog.getByRole("radio", { name: /^مشاهدة فقط/ }).check();
  await dialog.getByRole("button", { name: "حفظ الدور" }).click();
  await expect(dialog.getByRole("alert")).toHaveText("لم يعد هذا الشخص عضواً في المنشأة.");
  await dialog.getByRole("button", { name: "إلغاء" }).click();
  await expect(row(b.page, "Member Ola")).toHaveCount(0);
  await a.close();
  await b.close();
  await m.close();
});

test("mobile 390×844: cards and the action menu", async ({ browser }) => {
  const owner = await actor(browser, "Owner Dina");
  const member = await actor(browser, "Member Wael");
  const orgId = await createOrganization(owner.page, { type: "factory", name: "مصنع الجوال" });
  seedMembership(orgId, member.email, "member");
  await owner.page.setViewportSize({ width: 390, height: 844 });
  await owner.page.goto(membersUrl(orgId));
  const cards = owner.page.getByRole("list", { name: "أعضاء المنشأة" });
  await expect(cards).toBeVisible();
  await expect(table(owner.page)).toBeHidden();
  await expect(cards.getByRole("listitem")).toHaveCount(2);
  await expect(cards.getByText(member.email)).toBeVisible();
  await expectAccessible(owner.page, "members (mobile)");
  const trigger = cards.getByRole("button", { name: "إجراءات Member Wael" });
  const box = await trigger.boundingBox();
  expect(box?.width).toBeGreaterThanOrEqual(44);
  expect(box?.height).toBeGreaterThanOrEqual(44);
  await trigger.click();
  await expect(owner.page.getByRole("menuitem")).toHaveCount(3);
  await expectAccessible(owner.page, "action menu (mobile)");
  await owner.page.getByRole("menuitem", { name: "إزالة من المنشأة" }).click();
  await expect(owner.page.getByRole("dialog", { name: "إزالة Member Wael من المنشأة؟" })).toBeVisible();
  await expectAccessible(owner.page, "remove dialog (mobile)");
  await owner.close();
  await member.close();
});

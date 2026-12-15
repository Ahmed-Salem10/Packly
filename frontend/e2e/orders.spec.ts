/**
 * Phase 5, Step 5.4 against the real API (targeted Playwright for orders):
 * the lifecycle by side and role (the factory owner confirms; a factory
 * member sees cancelling as owner-only, starts the work and requests
 * completion; the buyer owner completes), and a decline that returns the RFQ
 * to closed for re-sourcing, with the declined quotation marked as awarded
 * before. axe on the order page and its dialogs.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership } from "./helpers";
import type { Actor } from "./sourcing";
import { acceptAndDraft, actor, inviteFactories, publishedRfq, submitDraft, verifiedFactory } from "./sourcing";

interface Awarded {
  f: Page;
  b: Page;
  factoryOrg: string;
  rfqPath: string;
  orderId: string;
  factoryName: string;
}

/** A verified factory quotes on a buyer's RFQ; the buyer closes it and awards. */
async function awarded(browser: Parameters<typeof actor>[0], opened: Actor[], tag: string): Promise<Awarded> {
  const stamp = `${String(Date.now())}${tag}`;
  const factory = await verifiedFactory(browser, opened, `مصنع الأوامر ${stamp}`);
  const b = (await actor(browser, "مالك المشتري", opened)).page;
  const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الأوامر ${stamp}` });
  const title = `علب للأوامر ${stamp}`;
  const rfqPath = await publishedRfq(b, buyerOrg, title);
  await inviteFactories(b, stamp, [factory.name]);
  await acceptAndDraft(factory.page, factory.orgId, title, "2.5");
  await submitDraft(factory.page);

  await b.goto(rfqPath);
  await b.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
  await b.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();
  await b.getByRole("link", { name: "مقارنة العروض" }).click();
  await b.getByRole("button", { name: "ترسية على هذا العرض" }).click();
  await b.getByRole("dialog", { name: "ترسية الطلب" }).getByRole("button", { name: "ترسية وإصدار أمر الشراء" }).click();
  await expect(b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
  const orderId = /\/orders\/([^/?#]+)/.exec(b.url())?.[1] ?? "";
  expect(orderId).not.toBe("");
  return { f: factory.page, b, factoryOrg: factory.orgId, rfqPath, orderId, factoryName: factory.name };
}

async function act(p: Page, button: string, confirm: string, fill?: (dialog: ReturnType<Page["getByRole"]>) => Promise<void>) {
  await p.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: button }).click();
  const dialog = p.getByRole("dialog", { name: button });
  if (fill) await fill(dialog);
  await dialog.getByRole("button", { name: confirm }).click();
  await expect(p.getByText(`تم: ${button}.`)).toBeVisible();
}

test("orders: confirm, start, completion request and completion by side and role", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const { f, b, factoryOrg, orderId } = await awarded(browser, opened, "a");
    const factoryOrder = `/o/${factoryOrg}/orders/${orderId}`;

    // The factory owner confirms.
    await f.goto(factoryOrder);
    await expectAccessible(f, "order actions (factory owner)");
    await f.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: "تأكيد أمر الشراء" }).click();
    await expectAccessible(f, "confirm dialog");
    await f.getByRole("dialog", { name: "تأكيد أمر الشراء" }).getByRole("button", { name: "تأكيد الأمر" }).click();
    await expect(f.getByText("تم: تأكيد أمر الشراء.")).toBeVisible();
    await expect(f.getByText("مؤكد", { exact: true }).first()).toBeVisible();

    // A factory member: cancelling is owner-only; start and request completion.
    const member = await actor(browser, "عضو المصنع", opened);
    seedMembership(factoryOrg, member.email, "member");
    const m = member.page;
    await m.goto(factoryOrder);
    const actions = m.getByRole("group", { name: "إجراءات أمر الشراء" });
    await expect(actions.getByRole("button", { name: "إلغاء أمر الشراء" })).toBeDisabled();
    await expect(m.getByText("هذا الإجراء متاح لمالك المنشأة فقط.")).toBeVisible();
    await act(m, "بدء التنفيذ", "بدء التنفيذ");
    await act(m, "طلب تأكيد الإتمام", "إرسال الطلب", async (dialog) => {
      await dialog.getByLabel("ملاحظة (اختيارية)").fill("سُلّمت الشحنة كاملة.");
    });
    await expect(m.getByText(/طلبت منشأتك من المشتري تأكيد الاكتمال/)).toBeVisible();

    // The buyer owner sees the request and completes.
    await b.reload();
    await expect(b.getByText(/طلب المصنع تأكيد اكتمال الأمر/)).toBeVisible();
    await expect(b.getByText("سُلّمت الشحنة كاملة.")).toBeVisible();
    await act(b, "تأكيد اكتمال الأمر", "تأكيد الاكتمال");
    await expect(b.getByText("مكتمل", { exact: true }).first()).toBeVisible();
    await expect(b.getByRole("group", { name: "إجراءات أمر الشراء" })).toHaveCount(0);
    await expectAccessible(b, "completed order (buyer)");
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

test("orders: a decline returns the RFQ to closed for another award", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const { f, b, factoryOrg, rfqPath, orderId } = await awarded(browser, opened, "d");
    await f.goto(`/o/${factoryOrg}/orders/${orderId}`);
    await f.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: "الاعتذار عن الأمر" }).click();
    const dialog = f.getByRole("dialog", { name: "الاعتذار عن الأمر" });
    await dialog.getByLabel("السبب").selectOption("other");
    await expect(dialog.getByRole("button", { name: "الاعتذار عن الأمر" })).toBeDisabled();
    await dialog.getByLabel("ملاحظة (مطلوبة)").fill("تغيّرت خطة الإنتاج.");
    await expectAccessible(f, "decline dialog");
    await dialog.getByRole("button", { name: "الاعتذار عن الأمر" }).click();
    await expect(f.getByText(/اعتذر المصنع عن هذا الأمر: سبب آخر — تغيّرت خطة الإنتاج./)).toBeVisible();

    // The buyer: the order ended, the RFQ is closed (not reopened) and the
    // declined quotation cannot be awarded again.
    await b.reload();
    await expect(b.getByText(/يمكنك الترسية على عرض مصنع آخر ما زال صالحاً، أو إلغاء الطلب/)).toBeVisible();
    await b.goto(rfqPath);
    await expect(b.getByText(/إذا انتهى أمر شراء سابق لهذا الطلب دون إتمام/)).toBeVisible();
    await b.getByRole("link", { name: "مقارنة العروض" }).click();
    await expect(b.getByText("سبقت ترسية هذا العرض").first()).toBeVisible();
    await expectAccessible(b, "comparison after a decline");
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

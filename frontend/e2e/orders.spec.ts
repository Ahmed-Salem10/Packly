/**
 * Phase 5, Step 5.4 against the real API (targeted Playwright for orders):
 * the lifecycle by side and role (the factory owner confirms; a factory
 * member sees cancelling as owner-only, starts the work and requests
 * completion; the buyer owner completes), and a decline that returns the RFQ
 * to closed for re-sourcing, with the declined quotation marked as awarded
 * before. axe on the order page and its dialogs. The conversation of a
 * confirmed order from both sides, and what the Packly owner sees of it.
 */
import { readFile } from "node:fs/promises";
import path from "node:path";
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership, seedStaffOwner } from "./helpers";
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

/** For looking at the pages: `SHOTS=<folder>` keeps a picture of each. */
async function shot(p: Page, name: string) {
  if (process.env.SHOTS) await p.screenshot({ path: `${process.env.SHOTS}/${name}.png` });
}

test("orders: the two sides write to each other, and the Packly owner can review it", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const { f, b, factoryOrg, orderId, factoryName } = await awarded(browser, opened, "c");
    // No conversation before the factory confirms.
    await expect(b.getByText(/المحادثة مع المصنع/)).toHaveCount(0);
    await f.goto(`/o/${factoryOrg}/orders/${orderId}`);
    await f.getByRole("group", { name: "إجراءات أمر الشراء" }).getByRole("button", { name: "تأكيد أمر الشراء" }).click();
    await f.getByRole("dialog", { name: "تأكيد أمر الشراء" }).getByRole("button", { name: "تأكيد الأمر" }).click();
    await expect(f.getByText("تم: تأكيد أمر الشراء.")).toBeVisible();

    // The buyer writes on a phone, full screen.
    await b.setViewportSize({ width: 375, height: 812 });
    await b.reload();
    await b.getByRole("button", { name: /المحادثة مع المصنع/ }).click();
    const phone = b.getByRole("dialog", { name: "المحادثة" });
    await phone.getByLabel("رسالتك").fill("السلام عليكم، العينة هتوصل إمتى؟");
    await phone.getByRole("button", { name: "إرسال" }).click();
    await expect(phone.getByRole("region", { name: "سجل المحادثة" }).getByText("العينة هتوصل إمتى؟")).toBeVisible();

    // The factory reads beside its order, and answers with a picture.
    await f.setViewportSize({ width: 1440, height: 900 });
    await f.goto(`/o/${factoryOrg}/orders`);
    await expect(f.getByText(/رسائل جديدة: 1/)).toBeVisible();
    await f.goto(`/o/${factoryOrg}/orders/${orderId}`);
    const beside = f.getByRole("region", { name: "المحادثة", exact: true });
    await expect(beside.getByText("العينة هتوصل إمتى؟")).toBeVisible();
    await beside.getByLabel("ملف للرسالة").setInputFiles({
      name: "sample.png",
      mimeType: "image/png",
      // Not a screenshot: WebKit takes one with a style of its own, which the page's CSP reports.
      buffer: await readFile(path.join(import.meta.dirname, "../public/images/brand/packly-logo-120.png")),
    });
    await beside.getByLabel("رسالتك").fill("بكرة إن شاء الله، ودي صورتها.");
    await beside.getByRole("button", { name: "إرسال" }).click();
    await expect(beside.getByText("بكرة إن شاء الله، ودي صورتها.", { exact: true }).last()).toBeVisible();
    await expect(beside.getByLabel("رسالتك")).toHaveValue("");
    await expectAccessible(f, "order with its conversation");
    await shot(f, "chat-desktop");

    // It reaches the open phone by itself, and the first one is marked as read.
    await expect(phone.getByText("بكرة إن شاء الله، ودي صورتها.")).toBeVisible({ timeout: 15_000 });
    await expect(phone.getByRole("img", { name: /sample\.png/ })).toBeVisible();
    await expectAccessible(b, "conversation (phone)");
    await shot(b, "chat-phone");

    // The Packly owner: the figures, the order, and the conversation on demand.
    const packly = await actor(browser, "مالك Packly", opened);
    seedStaffOwner(packly.email);
    const o = packly.page;
    await o.setViewportSize({ width: 1440, height: 900 });
    await o.goto("/admin/activity");
    await expect(o.getByRole("heading", { name: "الشغل ماشي لحد فين" })).toBeVisible();
    const line = o.getByRole("list", { name: "كل أوامر الشراء" }).getByRole("listitem").filter({ hasText: factoryName });
    await line.getByRole("button", { name: /رحلة أمر الشراء/ }).click();
    await expect(o.getByText(`المشتري اختار ${factoryName}`)).toBeVisible();
    await expectAccessible(o, "owner activity");
    await shot(o, "owner-desktop");
    await o.setViewportSize({ width: 375, height: 812 });
    await shot(o, "owner-phone");
    expect(await o.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await o.setViewportSize({ width: 1440, height: 900 });
    await o.getByRole("link", { name: "التفاصيل والمحادثة" }).click();
    await o.getByRole("button", { name: "افتح المحادثة" }).click();
    await expect(o.getByText("السلام عليكم، العينة هتوصل إمتى؟")).toBeVisible();
    await expect(o.getByRole("img", { name: /sample\.png/ })).toBeVisible();
    await expectAccessible(o, "owner order");
    await shot(o, "owner-order");
    await o.getByRole("link", { name: factoryName }).click();
    await expect(o.getByRole("list", { name: "دعوات المصنع" })).toBeVisible();
    await expect(o.getByRole("list", { name: "أوامر شراء المنشأة" })).toBeVisible();
    await expectAccessible(o, "organization with its activity");
    await shot(o, "owner-organization");
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

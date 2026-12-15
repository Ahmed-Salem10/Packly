/**
 * Phase 5, Step 5.5, test plan B-C against the real API: unauthorized
 * access. A factory that was not invited, another buyer, and another factory
 * on a quotation URL each see not-found with no data; a buyer member sees
 * closing and awarding as owner-only; a factory viewer sees no order action.
 * (Publish by a buyer member and submit by a factory member are covered in
 * rfq.spec.ts and quotations.spec.ts; staff support reads are API-tested,
 * I-STF.)
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, seedMembership } from "./helpers";
import type { Actor } from "./sourcing";
import { acceptAndDraft, actor, inviteFactories, publishedRfq, submitDraft, verifiedFactory } from "./sourcing";

const NOT_FOUND = "الصفحة غير موجودة";

/** Not found, whichever way the page says it, and none of `secrets` shown. */
async function seesNothing(p: Page, path: string, secrets: string[]): Promise<void> {
  await p.goto(path);
  await expect(p.getByRole("heading", { name: NOT_FOUND }).or(p.getByRole("alert")).first()).toBeVisible();
  for (const secret of secrets) await expect(p.getByText(secret)).toHaveCount(0);
}

test("B-C: other organizations see not-found; members and viewers see no owner action", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const f = await verifiedFactory(browser, opened, `مصنع مدعو ${stamp}`);
    const g = await verifiedFactory(browser, opened, `مصنع آخر ${stamp}`);
    const b = (await actor(browser, "مالك المشتري", opened)).page;
    const buyerOrg = await createOrganization(b, { type: "buyer", name: `مشتري الصلاحيات ${stamp}` });
    const title = `علب سرية ${stamp}`;
    const rfqPath = await publishedRfq(b, buyerOrg, title);
    const rfqId = rfqPath.split("/").pop() ?? "";
    await inviteFactories(b, stamp, [f.name]);
    await acceptAndDraft(f.page, f.orgId, title, "7.25");
    await submitDraft(f.page);
    const invitationPath = new URL(f.page.url()).pathname;
    const invitationId = invitationPath.split("/").pop() ?? "";

    // A factory that was not invited: the invitation is not found, by any path.
    await seesNothing(g.page, `/o/${g.orgId}/rfq-invitations/${invitationId}`, [title]);
    await seesNothing(g.page, invitationPath, [title]);
    await g.page.goto(`/o/${g.orgId}/rfq-invitations`);
    await expect(g.page.getByText(title)).toHaveCount(0);

    // The buyer's quotation URL.
    await b.goto(rfqPath);
    await b.getByRole("button", { name: "إغلاق الطلب الآن" }).click();
    await b.getByRole("dialog", { name: "إغلاق الطلب الآن" }).getByRole("button", { name: "إغلاق", exact: true }).click();
    await b.getByRole("link", { name: "مقارنة العروض" }).click();
    await expect(b.getByRole("button", { name: "ترسية على هذا العرض" })).toBeVisible();
    await b.goto(rfqPath);
    await b.getByRole("link", { name: f.name }).first().click();
    await expect(b).toHaveURL(/\/quotations\//);
    const quotationPath = new URL(b.url()).pathname;
    const quotationId = quotationPath.split("/").pop() ?? "";

    // Another factory on the quotation URL, and another buyer on the RFQ.
    await seesNothing(g.page, quotationPath, [title, "7.25"]);
    await seesNothing(g.page, `/o/${g.orgId}/rfqs/${rfqId}/quotations/${quotationId}`, [title, "7.25"]);
    const c = (await actor(browser, "مشتري آخر", opened)).page;
    const otherBuyer = await createOrganization(c, { type: "buyer", name: `مشتري آخر ${stamp}` });
    await seesNothing(c, rfqPath, [title]);
    await seesNothing(c, `/o/${otherBuyer}/rfqs/${rfqId}`, [title]);
    await seesNothing(c, `/o/${otherBuyer}/rfqs/${rfqId}/compare`, [title, "7.25"]);

    // A buyer member: the award is owner-only (disabled, with the hint).
    const member = await actor(browser, "عضو المشتري", opened);
    seedMembership(buyerOrg, member.email, "member");
    await member.page.goto(`${rfqPath}/compare`);
    const memberAward = member.page.getByRole("button", { name: "ترسية", exact: true });
    await expect(memberAward.first()).toBeDisabled();
    await expect(memberAward.first()).toHaveAccessibleDescription(/^الترسية: /);
    await expect(member.page.getByRole("button", { name: "ترسية على هذا العرض" })).toHaveCount(0);

    // The owner awards; a factory viewer sees the order without any action.
    await b.goto(`${rfqPath}/compare`);
    await b.getByRole("button", { name: "ترسية على هذا العرض" }).click();
    await b.getByRole("dialog", { name: "ترسية الطلب" }).getByRole("button", { name: "ترسية وإصدار أمر الشراء" }).click();
    await expect(b.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
    const orderId = /\/orders\/([^/?#]+)/.exec(b.url())?.[1] ?? "";
    const viewer = await actor(browser, "مشاهد المصنع", opened);
    seedMembership(f.orgId, viewer.email, "viewer");
    await viewer.page.goto(`/o/${f.orgId}/orders/${orderId}`);
    await expect(viewer.page.getByRole("heading", { level: 1, name: /^أمر شراء رقم/ })).toBeVisible();
    await expect(viewer.page.getByRole("group", { name: "إجراءات أمر الشراء" })).toHaveCount(0);
    // And the other factory cannot open the order.
    await seesNothing(g.page, `/o/${g.orgId}/orders/${orderId}`, [title, "7.25"]);
  } finally {
    await Promise.all(opened.map((a) => a.close()));
  }
});

/**
 * Pressing a button again and again leaves one draft, not one per press:
 * saving a new request, going back after saving, and copying a request.
 */
import type { Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, signUp } from "./helpers";
import { fillRequest, sendRequest } from "./sourcing";

/** Ten real presses at one place on the screen, whatever is there by then. */
async function pressTenTimes(page: Page, name: string): Promise<void> {
  const button = page.getByRole("button", { name });
  await button.scrollIntoViewIfNeeded();
  const box = await button.boundingBox();
  if (!box) throw new Error(`${name}: not on the screen`);
  for (let i = 0; i < 10; i++) {
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    await page.waitForTimeout(300);
  }
}

test("ten presses make one draft", async ({ page }) => {
  await signUp(page, "مالك المشتري");
  const orgId = await createOrganization(page, { type: "buyer", name: `مشتري التكرار ${String(Date.now())}` });
  const list = `/o/${orgId}/rfqs`;
  const rows = page.getByRole("list", { name: "طلبات التسعير" }).getByRole("listitem");

  await test.step("save a new draft", async () => {
    await page.goto(list);
    await page.getByRole("link", { name: "طلب تسعير جديد" }).click();
    await fillRequest(page, "علب العسل");
    await pressTenTimes(page, "حفظ المسودة");
    await expect(page.getByRole("heading", { level: 1, name: "علب العسل" })).toBeVisible();
  });
  const saved = page.url();

  await test.step("back does not reopen the form that was saved", async () => {
    await page.goBack();
    await expect(page.getByRole("heading", { level: 1, name: "طلبات التسعير" })).toBeVisible();
    await expect(rows).toHaveCount(1);
  });

  await test.step("copy: none on a draft, one from a published one", async () => {
    await page.goto(saved);
    await expect(page.getByRole("button", { name: "حذف المسودة" })).toBeVisible();
    const copy = page.getByRole("button", { name: "نسخ كمسودة جديدة" });
    await expect(copy).toHaveCount(0);

    await page.getByRole("link", { name: "تعديل المسودة" }).click();
    await fillRequest(page, "علب العسل");
    await sendRequest(page);

    await pressTenTimes(page, "نسخ كمسودة جديدة");
    await expect(page.getByText("مسودة", { exact: true })).toBeVisible();
    await page.goto(list);
    await expect(rows).toHaveCount(2);
  });
});

import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible } from "./helpers";
import { actor, verifiedFactory, type Actor } from "./sourcing";

/**
 * A buyer opens a factory from the directory and sees its products and the
 * photos of its work. A photo reaches the buyer without the place it was
 * taken in, and the page is gone once the factory hides itself.
 */
const PLACE = "GPS 30.0444 31.2357";

/** A real photo with a comment and an EXIF block that name a place. */
function phonePhoto(file: string): Buffer {
  const photo = fs.readFileSync(path.resolve(import.meta.dirname, "../src/assets/videos", file));
  const segment = (marker: number, body: Buffer) => {
    const head = Buffer.from([0xff, marker, 0, 0]);
    head.writeUInt16BE(body.length + 2, 2);
    return Buffer.concat([head, body]);
  };
  return Buffer.concat([
    photo.subarray(0, 2),
    segment(0xe1, Buffer.from(`Exif\0\0${PLACE}`)),
    segment(0xfe, Buffer.from(PLACE)),
    photo.subarray(2),
  ]);
}

test("a buyer opens a factory's page: its products and its photos, without their place", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const stamp = String(Date.now());
    const name = `مصنع الصفحة ${stamp}`;
    const factory = await verifiedFactory(browser, opened, name);
    const f = factory.page;
    await f.goto(`/o/${factory.orgId}/factory/products`);
    await f.getByRole("button", { name: "إضافة منتج أو خدمة" }).click();
    await f.getByLabel("نوع التغليف").selectOption({ index: 1 });
    await f.getByLabel("وصف مختصر").fill("علب كرتون مطبوعة");
    await f.getByLabel("الحد الأدنى للطلب", { exact: true }).fill("1500");
    await f.getByLabel("مدة التنفيذ", { exact: true }).fill("10");
    await f.getByRole("button", { name: "إضافة", exact: true }).click();
    await expect(f.getByRole("list", { name: "المنتجات والخدمات" })).toContainText("علب كرتون مطبوعة");
    await f.goto(`/o/${factory.orgId}/factory/gallery`);
    await expect(f.getByText("هذه الصور يراها المشترون في صفحة مصنعك.")).toBeVisible();
    await f.getByLabel(/أضف صوراً/).setInputFiles([
      { name: "first.jpg", mimeType: "image/jpeg", buffer: phonePhoto("factory-guide.jpg") },
      { name: "second.jpg", mimeType: "image/jpeg", buffer: phonePhoto("buyer-guide.jpg") },
    ]);
    await expect(f.getByText("أُضيفت الصور.")).toBeVisible();

    const b = (await actor(browser, "مشتري الصفحة", opened)).page;
    const buyer = await createOrganization(b, { type: "buyer", name: `مشتري الصفحة ${stamp}` });
    await b.goto(`/o/${buyer}/factories`);
    await b.getByLabel("اسم المصنع").fill(name);
    await b.getByRole("link", { name }).click();
    await expect(b).toHaveURL(new RegExp(`/o/${buyer}/factories/${factory.orgId}$`));
    await expect(b.getByRole("heading", { level: 1, name })).toBeVisible();
    await expect(b.getByText("موثق", { exact: true })).toBeVisible();
    const products = b.getByRole("list", { name: "المنتجات والخدمات" });
    await expect(products).toContainText("علب كرتون مطبوعة");
    await expect(products).toContainText("1,500");
    await expect(b.getByRole("main")).not.toContainText("+2012");

    const photos = b.getByRole("list", { name: "صور من شغل المصنع" });
    const thumbs = photos.locator("img");
    await expect(thumbs).toHaveCount(2);
    for (const i of [0, 1])
      await expect.poll(() => thumbs.nth(i).evaluate((el: HTMLImageElement) => el.naturalWidth)).toBeGreaterThan(100);
    await expectAccessible(b, "a factory's page");

    const [download] = await Promise.all([
      b.waitForResponse((r) => /\/photos\/.+\/content$/.test(r.url())),
      b.reload(),
    ]);
    const served = await download.body();
    expect(served.subarray(0, 2)).toEqual(Buffer.from([0xff, 0xd8]));
    expect(served.includes(PLACE)).toBe(false);

    await photos.getByRole("button").first().click();
    const large = b.getByRole("dialog", { name: `صورة 1 من شغل ${name}` });
    await expect(large.getByRole("img")).toBeVisible();
    await expectAccessible(b, "a photo of the factory, enlarged");
    await large.getByRole("button", { name: "التالية" }).click();
    await expect(b.getByRole("dialog", { name: `صورة 2 من شغل ${name}` }).getByRole("img")).toBeVisible();
    await b.keyboard.press("Escape");
    await expect(b.getByRole("dialog")).toBeHidden();

    await b.setViewportSize({ width: 390, height: 844 });
    expect(await b.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
    await expectAccessible(b, "a factory's page (mobile)");

    await f.goto(`/o/${factory.orgId}/factory/profile`);
    await f.getByRole("button", { name: "إلغاء الإدراج" }).click();
    await expect(f.getByRole("button", { name: "إدراج المصنع في الدليل" })).toBeVisible();
    await b.reload();
    await expect(b.getByText("هذا المصنع غير متاح")).toBeVisible();
  } finally {
    for (const a of opened) await a.close();
  }
});

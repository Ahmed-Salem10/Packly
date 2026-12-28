/**
 * The brand starter against the real API: a visitor without an account makes a
 * brand, registers, and finds it in Studio, in the brand kit and in a request.
 */
import { expect, test } from "@playwright/test";
import { PASSWORD, expectAccessible, freshEmail, readCode } from "./helpers";

test("a visitor's brand follows them into their account and a request", async ({ page }) => {
  // Without a graphics card, as in CI, the pictures alone take a minute or more.
  test.setTimeout(process.env.SHOTS ? 480_000 : 300_000);
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));

  // From the home page, with the name typed there.
  await page.goto("/");
  await page.getByRole("heading", { name: "عندك فكرة؟ شوفها براند." }).scrollIntoViewIfNeeded();
  await page.getByLabel("اسم مشروعك").fill("وهج");
  await page.getByRole("button", { name: "وقّف الحركة" }).click();
  await expectAccessible(page, "home (brand starter)");
  await page.getByRole("button", { name: "شكّل براندك" }).click();

  await expect(page.getByLabel("اسم مشروعك")).toHaveValue("وهج");
  await page.getByRole("button", { name: "كيوت" }).click();
  await page.getByRole("button", { name: "مينت" }).click();
  await expectAccessible(page, "start (idea)");
  await page.getByRole("button", { name: "وريني الأشكال" }).click();
  await page.getByRole("button", { name: "نقشات", exact: true }).click();
  await page.getByRole("button", { name: "الشكل رقم 2" }).click();
  await expectAccessible(page, "start (looks)");
  await page.getByRole("button", { name: "كمّل بالشكل ده" }).click();
  await page.getByRole("button", { name: "ختم" }).click();
  await page.getByRole("button", { name: "خيامية", exact: true }).click();
  await page.getByRole("button", { name: "رسمة تانية من نفس النقشة" }).click();
  await expectAccessible(page, "start (brand)");
  await page.getByRole("button", { name: "وريني النتيجة" }).click();
  await expect(page.getByRole("img", { name: /براند وهج في الاستوديو/ })).toBeVisible();
  await expectAccessible(page, "start (studio)");
  await page.getByRole("button", { name: "لونك واسمك" }).click();
  await expect(page.getByRole("img", { name: /^معاينة مجسمة/ })).toBeVisible();
  await expectAccessible(page, "start (own colour)");
  await page.getByRole("button", { name: "في مكان", exact: true }).click();
  await page.getByRole("button", { name: /مكان كمان/ }).click();
  await page.getByRole("button", { name: "بيت", exact: true }).click();
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "نزّل الصورة" }).click();
  expect((await download).suggestedFilename()).toBe("packly-brand.png");
  await page.getByRole("button", { name: "300" }).click();
  await expectAccessible(page, "start (share)");
  // The page is not lost to a reload.
  await page.reload();
  await page.getByRole("button", { name: "اطلب سعر للتغليف ده" }).click();

  // Registration already knows what this account is for.
  await expect(page.getByLabel("اسم المنشأة")).toHaveValue("وهج");
  await expect(page.getByRole("radio", { name: /^مشتري/ })).toBeChecked();
  const email = freshEmail("brand");
  await page.getByLabel("الاسم", { exact: true }).fill("نور");
  await page.getByLabel("البريد الإلكتروني").fill(email);
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByLabel("تأكيد كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("button", { name: "إنشاء الحساب" }).click();
  await page.getByLabel("كود التأكيد").fill(await readCode(email));
  await page.getByRole("button", { name: "تأكيد الكود" }).click();

  await expect(page.getByRole("heading", { name: "براندك جاهز يا نور" })).toBeVisible();
  await expectAccessible(page, "start (save)");
  await page.getByRole("button", { name: "احفظ وكمّل طلب السعر" }).click();

  // Studio opens on the check before a request; the colours are the team's now.
  const send = page.getByRole("button", { name: "ثبّت النسخة وأكمل طلب السعر" });
  await expect(send).toBeEnabled({ timeout: 20_000 });
  await expectAccessible(page, "studio (from the starter)");
  await send.click();
  await expect(page).toHaveURL(/\/rfqs\/new$/, { timeout: 30_000 });
  await page.getByRole("button", { name: "التالي" }).click();
  await expect(page.getByLabel(/^الكمية/)).toHaveValue("300");
  const org = /\/o\/([0-9a-f-]{36})\//.exec(page.url())?.[1] ?? "";
  await page.goto(`/o/${org}/tools`);
  await page.getByRole("list", { name: "التصميمات المحفوظة" }).getByRole("link", { name: /^وهج - / }).click();
  await page.getByRole("navigation", { name: "أدوات الاستوديو" }).getByRole("button", { name: "علامتك", exact: true }).click();
  await expect(page.getByRole("heading", { name: "الألوان (3/24)" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "اللوجوهات (1/12)" })).toBeVisible();

  // The app's own menu leads back to the starter.
  await page.goto(`/o/${org}`);
  await page.getByRole("navigation", { name: "التنقل الرئيسي" }).getByRole("link", { name: "شكّل براندك" }).click();
  await expect(page.getByRole("link", { name: "حسابي" })).toBeVisible();

  // A finished design: its picture, with the name on it, goes with the request.
  await page.goto("/start");
  await page.getByLabel("اسم مشروعك").fill("سكّرة");
  await page.getByRole("button", { name: "وريني الأشكال" }).click();
  await page.getByRole("button", { name: /تصميم كمان/ }).click();
  await page.getByRole("button", { name: "علبة شوكولاتة" }).click();
  await expectAccessible(page, "start (finished designs)");
  if (process.env.SHOTS) {
    for (const [size, width, height] of [["desktop", 1366, 860], ["phone", 390, 844]] as const) {
      await page.setViewportSize({ width, height });
      for (const [i, one] of (await page.getByRole("group", { name: /تصميم جاهز/ }).getByRole("button").all()).entries()) {
        if (size === "phone" && i % 6) continue;
        await one.click();
        await page.waitForTimeout(700);
        await page.screenshot({ path: `${process.env.SHOTS}/${size}-${String(i).padStart(2, "0")}.png` });
      }
      await page.getByRole("button", { name: "علبة شوكولاتة" }).click();
    }
    await page.setViewportSize({ width: 1280, height: 720 });
  }
  await page.getByRole("button", { name: "كمّل بالشكل ده" }).click();
  await expect(page.getByRole("img", { name: "علبة شوكولاتة باسم سكّرة" })).toBeVisible();
  const picture = page.waitForEvent("download");
  await page.getByRole("button", { name: "نزّل الصورة" }).click();
  expect((await picture).suggestedFilename()).toBe("packly-design.png");
  await page.getByRole("button", { name: "500", exact: true }).click();
  await expectAccessible(page, "start (finished design, share)");
  await page.getByRole("button", { name: "اطلب سعر للتغليف ده" }).click();
  await expect(page.getByRole("img", { name: "علبة شوكولاتة باسم سكّرة" })).toBeVisible();
  await page.getByRole("button", { name: "احفظ وكمّل طلب السعر" }).click();
  await expect(send).toBeEnabled({ timeout: 20_000 });
  await send.click();
  await expect(page).toHaveURL(/\/rfqs\/new$/, { timeout: 30_000 });
  await page.getByRole("button", { name: "المواصفات" }).click();
  await page.getByRole("checkbox", { name: "مش متأكد، محتاج مساعدة من المصنع" }).check();
  await page.getByRole("button", { name: "الملفات والتسليم" }).click();
  await expect(page.getByText("packly-design.png").first()).toBeVisible();

  // The other ending: the same brand opens in Studio to be changed by hand.
  await page.goto("/start");
  await page.getByLabel("اسم مشروعك").fill("نول");
  await page.getByRole("button", { name: "وريني الأشكال" }).click();
  await page.getByRole("button", { name: "كمّل بالشكل ده" }).click();
  await page.getByRole("button", { name: "وريني النتيجة" }).click();
  await page.getByRole("button", { name: "عدّل فيه بنفسك" }).click();
  await page.getByRole("button", { name: "احفظ وعدّل فيه" }).click();
  await expect(page).toHaveURL(/\/tools\/designs\/[0-9a-f-]{36}$/, { timeout: 30_000 });
  await expect(page.getByRole("navigation", { name: "أدوات الاستوديو" })).toBeVisible();

  // Nothing is left on the device to save twice.
  await page.goto("/start/save");
  await expect(page.getByText("مفيش براند مستني الحفظ")).toBeVisible();
  expect(errors).toEqual([]);
});

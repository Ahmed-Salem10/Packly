/**
 * Packly Studio against the real API: the whole way from an empty design to a
 * request a factory can read, the fixed version staying as it was, recovery
 * after a lost connection, every export, and the roles.
 */
import { readFile } from "node:fs/promises";
import type { Download, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";
import { createOrganization, expectAccessible, seedMembership } from "./helpers";
import type { Actor } from "./sourcing";
import { actor, cairoDate, inviteFactories, verifiedFactory } from "./sourcing";

const stage = (p: Page) => p.getByRole("group", { name: /^مساحة التصميم/ });
const saved = (p: Page) => expect(p.getByRole("status").filter({ hasText: /^·محفوظ$/ })).toBeVisible({ timeout: 15_000 });
const tool = (p: Page, name: string) => p.getByRole("navigation", { name: "أدوات الاستوديو" }).getByRole("button", { name, exact: true });

async function blank(p: Page, orgId: string, product: string): Promise<string> {
  await p.goto(`/o/${orgId}/tools`);
  await p.getByRole("button", { name: "من الصفر" }).click();
  await p.getByRole("button", { name: product, exact: true }).click();
  await expect(stage(p)).toBeVisible();
  return new URL(p.url()).pathname;
}

/** A one-page PDF with one filled square. */
function pdf(): Buffer {
  const body = "0.1 0.5 0.9 rg 20 20 60 60 re f";
  const parts = [
    "<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
    "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 100 100] /Contents 4 0 R /Resources << >> >>",
    `<< /Length ${String(body.length)} >>\nstream\n${body}\nendstream`,
  ];
  let text = "%PDF-1.4\n";
  const at = parts.map((part, i) => {
    const from = text.length;
    text += `${String(i + 1)} 0 obj\n${part}\nendobj\n`;
    return from;
  });
  const xref = text.length;
  text += `xref\n0 5\n0000000000 65535 f \n${at.map((a) => `${String(a).padStart(10, "0")} 00000 n \n`).join("")}trailer\n<< /Size 5 /Root 1 0 R >>\nstartxref\n${String(xref)}\n%%EOF\n`;
  return Buffer.from(text, "latin1");
}
const LOGO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><script>window.hacked = 1</script><circle cx="50" cy="50" r="40" fill="#e0247a" onload="window.hacked = 1"/><path d="M30 50h40" stroke="#ffffff" stroke-width="8"/></svg>';

test("from an empty design to a request, and the sent version never changes", async ({ browser }) => {
  test.setTimeout(240_000);
  const opened: Actor[] = [];
  try {
    const tag = String(Date.now());
    const factory = await verifiedFactory(browser, opened, `مصنع الاستوديو ${tag}`);
    const { page: p } = await actor(browser, "مشتري الاستوديو", opened);
    const orgId = await createOrganization(p, { type: "buyer", name: `متجر الاستوديو ${tag}` });
    const path = await blank(p, orgId, "علبة منتج");
    await expectAccessible(p, "studio (blank)");

    // Nothing to send yet.
    await p.getByRole("button", { name: "اطلب عروض أسعار بالتصميم" }).click();
    await expect(p.getByRole("button", { name: "ثبّت النسخة وأكمل طلب السعر" })).toBeDisabled();
    await expectAccessible(p, "studio (check)");
    await p.keyboard.press("Escape");

    // Text, typed straight on the design.
    await tool(p, "نص").click();
    await p.getByRole("button", { name: "إضافة عنوان", exact: true }).click();
    await stage(p).getByRole("button", { name: "نص: عنوان كبير" }).dblclick();
    await p.getByLabel("اكتب النص على التصميم").fill("قهوة الصباح");
    await p.keyboard.press("Escape");
    const title = stage(p).getByRole("button", { name: "نص: قهوة الصباح" });
    await expect(title).toBeVisible();
    const before = await title.boundingBox();
    if (!before) throw new Error("no box");
    await p.mouse.move(before.x + before.width / 2, before.y + before.height / 2);
    await p.mouse.down();
    await p.mouse.move(before.x + before.width / 2, before.y + before.height / 2 - 60, { steps: 5 });
    await p.mouse.up();
    expect((await title.boundingBox())?.y).toBeLessThan(before.y - 30);

    // A shape, a drawing, an SVG and a PDF page.
    await tool(p, "عناصر").click();
    await p.getByRole("button", { name: "إضافة نجمة", exact: true }).click();
    await p.getByRole("button", { name: "إضافة رسم قهوة", exact: true }).click();
    await expect(p.getByRole("heading", { name: "2 عناصر مختارة" })).toBeVisible();
    await expectAccessible(p, "studio (group chosen)");
    await tool(p, "صور وملفات").click();
    await p.getByLabel("ملف للتصميم").setInputFiles({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from(LOGO) });
    await expect(stage(p).getByRole("button", { name: "logo 1" })).toBeVisible();
    expect(await p.evaluate(() => "hacked" in window)).toBe(false);
    await p.getByLabel("ملف للتصميم").setInputFiles({ name: "artwork.pdf", mimeType: "application/pdf", buffer: pdf() });
    await expect(stage(p).getByRole("button", { name: /artwork\.pdf/ })).toBeVisible({ timeout: 30_000 });
    await tool(p, "التشطيب").click();
    await p.getByRole("group", { name: "طلاء العبوة كلها" }).getByRole("button", { name: "مط" }).click();
    await saved(p);

    // Everything is still there after a reload.
    await p.reload();
    await expect(stage(p).getByRole("button")).toHaveCount(7);
    for (const view of ["مجسم", "مفرود"]) {
      await p.getByRole("button", { name: view, exact: true }).click();
      await expectAccessible(p, `studio (${view})`);
    }

    // Send it.
    await p.getByRole("button", { name: "اطلب عروض أسعار بالتصميم" }).click();
    await p.getByRole("button", { name: "ثبّت النسخة وأكمل طلب السعر" }).click();
    await expect(p.getByLabel("عنوان الطلب")).toBeVisible({ timeout: 30_000 });
    await expect(p.getByText("artwork.pdf").first()).toBeVisible();
    const name = `علب القهوة ${tag}`;
    await p.getByLabel("عنوان الطلب").fill(name);
    await p.getByLabel("محافظة التسليم").selectOption({ index: 1 });
    await p.getByLabel("تاريخ التسليم المطلوب").fill(cairoDate(20));
    await p.getByLabel("التاريخ", { exact: true }).fill(cairoDate(3));
    await p.getByLabel("الوقت", { exact: true }).fill("12:00");
    const item = p.getByRole("group", { name: /^البند 1/ });
    await expect(item.getByLabel("نوع التغليف")).not.toHaveValue("");
    await item.getByLabel("الكمية").fill("1000");
    await item.getByLabel("الخامة").selectOption({ index: 1 });
    await p.getByRole("button", { name: "حفظ المسودة" }).click();
    await expect(p.getByRole("heading", { level: 1, name })).toBeVisible();
    const sent = p.getByRole("region", { name: "التصميم المرفق" });
    await expect(sent.getByText(/النسخة \d+/)).toBeVisible();
    const proof = await sent.textContent();
    const rfqPath = new URL(p.url()).pathname;
    await p.getByRole("button", { name: "نشر الطلب" }).click();
    await p.getByRole("dialog", { name: "نشر طلب التسعير" }).getByRole("button", { name: "نشر", exact: true }).click();
    await expect(p.getByText("منشور ويستقبل العروض")).toBeVisible();
    await inviteFactories(p, tag, [factory.name]);

    // Later edits, even deleting everything, do not reach the request.
    await p.goto(path);
    await expect(stage(p).getByRole("button")).toHaveCount(7);
    await stage(p).getByRole("button").first().focus();
    await p.keyboard.press("Control+a");
    await p.keyboard.press("Delete");
    await expect(stage(p).getByRole("button")).toHaveCount(0);
    await saved(p);
    await p.goto(rfqPath);
    await expect(sent).toHaveText(proof ?? "");
    const version = p.waitForResponse((r) => r.url().includes("/designs/versions/"));
    await sent.getByRole("button", { name: "افتح النسخة" }).click();
    const body = (await (await version).json()) as { document: { sides: { front: { layers: unknown[] } } } };
    expect(body.document.sides.front.layers).toHaveLength(7);
    await expect(p.getByRole("img", { name: /معاينة مجسمة/ })).toBeVisible();
    await expectAccessible(p, "sent version");

    // The factory sees which version it is, and downloads its files.
    const f = factory.page;
    await f.goto(`/o/${factory.orgId}/rfq-invitations`);
    await f.getByRole("link", { name }).click();
    await expect(f.getByRole("region", { name: "التصميم المرفق" }).getByText(/النسخة \d+/)).toBeVisible();
    await expect(f.getByRole("button", { name: "افتح النسخة" })).toHaveCount(0);
    const files = f.getByRole("region", { name: "المرفقات" }).getByRole("listitem");
    await expect(files).toHaveCount(2);
    const [download] = await Promise.all([f.waitForEvent("download"), files.first().getByRole("button").click()]);
    expect((await bytes(download)).subarray(0, 5).toString()).toBe("%PDF-");

    // The numbers on the tools page come from this.
    await p.goto(`/o/${orgId}/tools`);
    const stats = p.getByRole("region", { name: "نشاط التصميم" });
    await expect(stats.locator("div", { hasText: "طلبات فيها تصميم" }).last().locator("dd")).toHaveText("1");
    await expectAccessible(p, "tools");
  } finally {
    for (const a of opened) await a.close();
  }
});

const bytes = async (d: Download) => readFile(await d.path());

test("exports, versions, brand kit, templates and roles", async ({ browser }) => {
  test.setTimeout(240_000);
  const opened: Actor[] = [];
  try {
    const { page: p } = await actor(browser, "مالك العلامة", opened);
    const orgId = await createOrganization(p, { type: "buyer", name: `علامة ${String(Date.now())}` });
    await p.goto(`/o/${orgId}/tools`);
    await p.getByRole("button", { name: "شنطة ورقية", exact: true }).click();
    await expect(stage(p)).toBeVisible();
    const path = new URL(p.url()).pathname;

    // Two shapes become one, and come back with one undo.
    const shapes = stage(p).getByRole("button", { name: /^شكل/ });
    const had = await shapes.count();
    await tool(p, "عناصر").click();
    await p.getByRole("button", { name: "إضافة دائرة", exact: true }).click();
    await p.getByRole("button", { name: "إضافة نجمة", exact: true }).click();
    await p.getByRole("region", { name: "العناصر" }).getByRole("button", { name: "شكل: دائرة", exact: true }).click({ modifiers: ["Shift"] });
    await expect(p.getByRole("heading", { name: "2 عناصر مختارة" })).toBeVisible();
    await expect(shapes).toHaveCount(had + 2);
    await p.getByRole("button", { name: "دمج", exact: true }).click();
    await expect(p.getByRole("heading", { name: "2 عناصر مختارة" })).toBeHidden();
    await expect(stage(p).getByRole("button", { name: "شكل: دائرة" })).toHaveCount(0);
    await p.getByRole("button", { name: "تراجع" }).click();
    await expect(shapes).toHaveCount(had + 2);

    await tool(p, "المقاس والشكل").click();
    await p.getByRole("button", { name: "هوامش الطباعة" }).click();
    const bleed = p.getByLabel("زيادة القص (مم)");
    await bleed.fill("3");
    await bleed.press("Enter");
    await saved(p);

    await p.getByRole("button", { name: "تصدير" }).click();
    await expectAccessible(p, "export");
    const starts: Record<string, string> = { "ملف المصنع المرجعي (PDF)": "%PDF-", "مقاس حقيقي (PDF)": "%PDF-", "صورة المجسم (PNG)": "\x89PNG", "وجه «الأمام» (PNG)": "\x89PNG", "وجه «الأمام» (SVG)": "<svg " };
    for (const [file, start] of Object.entries(starts)) {
      const [download] = await Promise.all([p.waitForEvent("download", { timeout: 60_000 }), p.getByRole("button", { name: `تنزيل ${file}`, exact: true }).click()]);
      const data = await bytes(download);
      expect(data.subarray(0, start.length).toString("latin1"), file).toBe(start);
      expect(data.length, file).toBeGreaterThan(1_000);
      if (file.startsWith("مقاس")) {
        // The front is 240 × 310 mm, with 3 mm to cut and 8 mm for the marks on each edge.
        const box = /\/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]/.exec(data.toString("latin1"));
        const size = [Number(box?.[1]), Number(box?.[2])].map((v) => (v / 72) * 25.4 - 22);
        for (const mm of size) expect(Math.abs(mm - Math.round(mm)), `${String(mm)} mm`).toBeLessThan(0.01);
      }
      if (file.endsWith("(SVG)")) expect(data.toString()).not.toMatch(/<script|<text/);
    }
    await p.keyboard.press("Escape");

    // A saved version, a change, and back again.
    await p.getByRole("button", { name: "نسخ التصميم" }).click();
    await p.getByLabel("اسم النسخة (اختياري)").fill("المعتمدة");
    await p.getByRole("button", { name: "احفظ نسخة الآن" }).click();
    const version = p.getByRole("button", { name: /النسخة \d+: المعتمدة/ });
    await expect(version).toBeVisible();
    await p.keyboard.press("Escape");
    const count = await stage(p).getByRole("button").count();
    await tool(p, "نص").click();
    await p.getByRole("button", { name: "إضافة نص", exact: true }).click();
    await expect(stage(p).getByRole("button")).toHaveCount(count + 1);
    await saved(p);
    await p.getByRole("button", { name: "نسخ التصميم" }).click();
    await version.click();
    await expectAccessible(p, "versions");
    await p.getByRole("button", { name: /^ارجع للنسخة/ }).click();
    await expect(p.getByRole("dialog")).toHaveCount(0);
    await expect(stage(p).getByRole("button")).toHaveCount(count);

    // The brand's colours, and the design as the team's template.
    await tool(p, "علامتك").click();
    await p.getByRole("button", { name: /أضف ألوان هذا التصميم/ }).click();
    await expect(p.getByRole("heading", { name: /الألوان \([1-9]/ })).toBeVisible();
    await tool(p, "الخلفية").click();
    await expect(p.getByRole("button", { name: /^لون علامتك #/ }).first()).toBeVisible();
    await tool(p, "قوالب").click();
    await p.getByRole("button", { name: "احفظ التصميم الحالي كقالب" }).click();
    await expect(p.getByRole("button", { name: /^حذف قالب/ })).toBeVisible();
    await saved(p);
    await p.goto(`/o/${orgId}/tools`);
    await expect(p.getByRole("list", { name: "قوالب منشأتك" }).getByRole("listitem")).toHaveCount(1);
    await expect(p.getByRole("list", { name: "التصميمات المحفوظة" }).getByRole("listitem")).toHaveCount(1);

    // A viewer looks and exports; an outsider finds nothing.
    const viewer = await actor(browser, "مشاهد", opened);
    seedMembership(orgId, viewer.email, "viewer");
    await viewer.page.goto(path);
    await expect(stage(viewer.page)).toBeVisible();
    await expect(viewer.page.getByRole("button", { name: "اطلب عروض أسعار بالتصميم" })).toHaveCount(0);
    await expect(viewer.page.getByLabel("اسم التصميم")).toHaveAttribute("readonly");
    await expectAccessible(viewer.page, "studio (viewer)");
    const outsider = await actor(browser, "غريب", opened);
    await outsider.page.goto(path);
    await expect(outsider.page.getByRole("heading", { level: 1, name: "الصفحة غير موجودة" })).toBeVisible();
  } finally {
    for (const a of opened) await a.close();
  }
});

test("work survives a lost connection and a closed tab", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const { page: p } = await actor(browser, "بدون نت", opened);
    const orgId = await createOrganization(p, { type: "buyer", name: `انقطاع ${String(Date.now())}` });
    const path = await blank(p, orgId, "كوب ورقي");
    await p.route("**/designs/*", (route) => (route.request().method() === "PUT" ? route.abort() : route.continue()));
    await tool(p, "نص").click();
    await p.getByRole("button", { name: "إضافة عنوان", exact: true }).click();
    await expect(p.getByText(/سنعيد المحاولة تلقائياً/)).toBeVisible();
    const context = p.context();
    await p.close();

    const again = await context.newPage();
    await again.goto(path);
    await expect(stage(again)).toBeVisible();
    await expect(stage(again).getByRole("button")).toHaveCount(0);
    await expect(again.getByText(/لم تصل للسيرفر/)).toBeVisible();
    await expectAccessible(again, "studio (recovery)");
    await again.getByRole("button", { name: "استرجعها" }).click();
    await expect(stage(again).getByRole("button", { name: "نص: عنوان كبير" })).toBeVisible();
    await saved(again);
    await again.reload();
    await expect(stage(again).getByRole("button", { name: "نص: عنوان كبير" })).toBeVisible();
    await expect(again.getByText(/لم تصل للسيرفر/)).toHaveCount(0);
  } finally {
    for (const a of opened) await a.close();
  }
});

test("a factory's own drawing, on a phone", async ({ browser }) => {
  const opened: Actor[] = [];
  try {
    const { page: p } = await actor(browser, "موبايل", opened);
    const orgId = await createOrganization(p, { type: "buyer", name: `موبايل ${String(Date.now())}` });
    await p.setViewportSize({ width: 375, height: 740 });
    await p.goto(`/o/${orgId}/tools`);
    await p.getByRole("button", { name: /عندي قالب من المصنع/ }).click();
    await p.getByLabel("ملف قالب المصنع").setInputFiles({
      name: "die.svg", mimeType: "image/svg+xml",
      buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" width="400mm" height="200mm" viewBox="0 0 400 200"><path d="M0 0H400V200H0Z" fill="none" stroke="#f00"/><path d="M200 0V200" fill="none" stroke="#00f" stroke-dasharray="4"/></svg>'),
    });
    await expect(p.getByLabel("عرض الرسم كاملاً بالمليمتر")).toHaveValue("400");
    await expectAccessible(p, "dieline");
    await p.getByRole("button", { name: "ابدأ التصميم على القالب" }).click();
    await expect(stage(p)).toBeVisible();
    await expect(p.getByText("400 × 200")).toBeVisible();
    await tool(p, "عناصر").click();
    await p.getByRole("button", { name: "إضافة دائرة", exact: true }).click();
    await tool(p, "العنصر").click();
    await expect(p.getByRole("region", { name: "العنصر المختار" })).toBeVisible();
    await expect(stage(p)).toBeInViewport();
    expect(await p.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await expectAccessible(p, "studio (phone)");
    await saved(p);
  } finally {
    for (const a of opened) await a.close();
  }
});

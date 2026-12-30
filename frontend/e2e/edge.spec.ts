import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";
import "../src/lib/analytics"; // the type of window.dataLayer

// Phase 7.1B: positive control for the production-build CSP check. Runs only
// behind Caddy with the test-only report hook (playwright.prod.config.ts);
// the dev server sends no such policy, so the test skips there.
//
// It provokes exactly one violation (an inline script) and records it in
// e2e/.run/csp-canaries; web-container-teardown.mjs then requires the number
// of reports in Caddy's log to equal the number of canaries. This proves the
// reporting path works, so "0 unexpected violations" is not vacuous.
const canaries = path.resolve(import.meta.dirname, ".run", "csp-canaries");

test("Google Tag Manager runs under the production CSP and is told each page once", async ({ page }) => {
  const loads: string[] = [];
  await page.route("https://www.googletagmanager.com/**", async (route) => {
    loads.push(route.request().url());
    await route.fulfill({ contentType: "text/javascript", body: "window.__gtmRan = (window.__gtmRan ?? 0) + 1" });
  });
  const response = await page.goto("/login?next=%2Fo%2Fsecret&utm_source=facebook");
  const policy = response?.headers()["content-security-policy"] ?? "";
  test.skip(!policy.includes("report-uri"), "only behind the production edge");

  await page.getByRole("link", { name: "أنشئ حساباً" }).click();
  await expect(page).toHaveURL(/\/register/);
  const views = () => page.evaluate(() => (window.dataLayer ?? []).filter((e) => e.event === "page_view").map((e) => e.page_location));
  await expect.poll(views).toEqual([
    "https://localhost:5443/login?utm_source=facebook",
    "https://localhost:5443/register",
  ]);
  expect(loads).toEqual(["https://www.googletagmanager.com/gtm.js?id=GTM-MNS4HZL4"]);
  expect(await page.evaluate(() => (window as { __gtmRan?: number }).__gtmRan)).toBe(1);
});

test("an inline script is blocked and reported by the production CSP", async ({ page }) => {
  const response = await page.goto("/");
  const policy = response?.headers()["content-security-policy"] ?? "";
  test.skip(!policy.includes("report-uri"), "only behind the production edge");

  expect(policy).toContain("script-src 'self'");
  expect(policy).not.toContain("unsafe-inline");
  const report = page.waitForRequest((request) => request.url().endsWith("/csp-report"));
  await page.evaluate(() => {
    const script = document.createElement("script");
    script.textContent = "window.__packlyCanary = 1";
    document.body.append(script);
  });
  await report;
  fs.appendFileSync(canaries, "inline-script\n");
  expect(await page.evaluate(() => (window as { __packlyCanary?: number }).__packlyCanary)).toBeUndefined();
});

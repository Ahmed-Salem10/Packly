import AxeBuilder from "@axe-core/playwright";
import { execFileSync } from "node:child_process";
import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import type { APIRequestContext, BrowserContext, Page } from "@playwright/test";
import { expect, request as playwrightRequest, test } from "@playwright/test";
import { formatViolations, reportViolations } from "./axeReport";
import { REVIEW, REVIEW_COOKIE } from "./review.mjs";

export const APP = "https://localhost:5443";
export const SAME_SITE = "https://localhost:5444";
export const CROSS_SITE = "https://127.0.0.1:5445";
export const COOKIE = "__Host-packly_rt";
const RUN = path.resolve(import.meta.dirname, ".run");
const BACKEND = path.resolve(import.meta.dirname, "../../packly");

/**
 * Test-only: add an existing, verified user to an organization as member or
 * viewer, through `scripts/e2e_server.py seed-membership` (Step 2.5 design
 * 15.6). Fixed arguments, never a shell; it refuses (exit 3) anything but
 * packly_e2e, a buyer/factory organization with an owner, and a new member.
 */
export function seedMembership(orgId: string, email: string, role: "member" | "viewer"): void {
  execFileSync(
    "uv",
    ["run", "python", "scripts/e2e_server.py", "seed-membership", "--org-id", orgId, "--email", email, "--role", role],
    { cwd: BACKEND, stdio: ["ignore", "ignore", "inherit"] },
  );
}

/**
 * Test-only: make an existing, verified user a staff member or viewer of
 * packly_e2e's staff organization (`e2e_server.py seed-staff`, Step 2.7 S8).
 * Same guards as `seedMembership`; never grants owner.
 */
export function seedStaff(email: string, role: "member" | "viewer"): void {
  execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "seed-staff", "--email", email, "--role", role], {
    cwd: BACKEND,
    stdio: ["ignore", "ignore", "inherit"],
  });
}

/**
 * Test-only: make an existing, verified user an OWNER of packly_e2e's staff
 * organization, for the owner-only staff screens (vocabulary mapping). A
 * separate command on purpose: `seedStaff` never grants owner.
 */
export function seedStaffOwner(email: string): void {
  execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "seed-staff-owner", "--email", email], {
    cwd: BACKEND,
    stdio: ["ignore", "ignore", "inherit"],
  });
}

/**
 * Test-only: one unclaimed legacy factory with an unmatched governorate text
 * in packly_e2e (`e2e_server.py seed-unmapped`, Step 4.7), as the M2
 * migration leaves them for staff to map.
 */
export function seedUnmapped(text: string): void {
  execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "seed-unmapped", "--text", text], {
    cwd: BACKEND,
    stdio: ["ignore", "ignore", "inherit"],
  });
}

/**
 * Test-only: verify and list one factory organization of packly_e2e that has
 * a profile (`e2e_server.py seed-verified-factory`, Phase 5, Step 5.2), so a
 * buyer can invite it without the whole staff review (Phase 4's specs cover
 * that). Refuses a buyer, a factory without a profile, or a verified one.
 */
export function seedVerifiedFactory(orgId: string): void {
  execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "seed-verified-factory", "--org-id", orgId], {
    cwd: BACKEND,
    stdio: ["ignore", "ignore", "inherit"],
  });
}

export function freshEmail(tag = "u"): string {
  return `e2e-${tag}-${Date.now()}-${crypto.randomBytes(3).toString("hex")}@example.com`;
}

const OTP_COOLDOWN_MS = 61_000; // backend: one code per address per 60 s
const issuedAt = new Map<string, number>();

/** Wait until the backend's per-address cooldown allows another code. */
export async function waitForCooldown(page: Page, email: string): Promise<void> {
  const since = issuedAt.get(email);
  if (since === undefined) return;
  const left = since + OTP_COOLDOWN_MS - Date.now();
  if (left > 0) await page.waitForTimeout(left);
}

/** The OTP the backend's outbox sender (O8) wrote for this address. */
export async function readCode(email: string, notEqual?: string): Promise<string> {
  const file = path.join(
    RUN,
    "outbox",
    crypto.createHash("sha256").update(email.trim().toLowerCase()).digest("hex") + ".code",
  );
  let code = "";
  await expect
    .poll(
      () => {
        code = fs.existsSync(file) ? fs.readFileSync(file, "ascii") : "";
        return /^\d{6}$/.test(code) && code !== notEqual;
      },
      { timeout: 10_000 },
    )
    .toBe(true);
  issuedAt.set(email, Date.now());
  return code;
}

export function backendEvents(name: string): number {
  const text = fs.readFileSync(path.join(RUN, "backend.log"), "utf8");
  return text.split("\n").filter((line) => line.includes(`"event": "${name}"`)).length;
}

/** Every request for `path` that reached the API, from its access log. */
export function apiRequests(path_: string): { method: string; status: number }[] {
  const text = fs.readFileSync(path.join(RUN, "backend.log"), "utf8");
  return text
    .split("\n")
    .filter((line) => line.includes('"event": "request"') && line.includes(`"path": "${path_}"`))
    .map((line) => JSON.parse(line) as { method: string; status: number })
    .map(({ method, status }) => ({ method, status }));
}

export const home = (page: Page) => page.getByRole("heading", { level: 1, name: /^أهلاً/ });
export const expiredDialog = (page: Page) => page.getByRole("dialog", { name: "انتهت الجلسة" });

/** The password of every account `signUp` creates. */
export const PASSWORD = "Carton-e2e-2027";

/**
 * Register a new account through the UI, without an organization (as someone
 * who was invited); ends on the welcome page.
 */
export async function signUp(page: Page, name = "مستخدم الاختبار", address?: string): Promise<string> {
  const email = address ?? freshEmail();
  await page.goto("/register");
  await page.getByLabel("الاسم", { exact: true }).fill(name);
  await page.getByLabel("البريد الإلكتروني").fill(email);
  await page.getByLabel("كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByLabel("تأكيد كلمة المرور", { exact: true }).fill(PASSWORD);
  await page.getByRole("checkbox", { name: /دعوة/ }).check();
  await page.getByRole("button", { name: "إنشاء الحساب" }).click();
  await page.getByLabel("كود التأكيد").fill(await readCode(email));
  await page.getByRole("button", { name: "تأكيد الكود" }).click();
  await expect(home(page)).toBeVisible();
  return email;
}

/** Sign in an existing account through the UI, in `scope` (page or dialog). */
export async function signIn(
  scope: Page | ReturnType<Page["getByRole"]>,
  email: string,
  password = PASSWORD,
): Promise<void> {
  await scope.getByLabel("البريد الإلكتروني").fill(email);
  await scope.getByLabel("كلمة المرور", { exact: true }).fill(password);
  await scope.getByRole("button", { name: "دخول", exact: true }).click();
}

export async function refreshCookie(context: BrowserContext) {
  return (await context.cookies(APP)).find((c) => c.name === COOKIE);
}

/**
 * A client outside the browser (its own cookie jar): used to deliver a
 * refresh to the server whose response the browser never receives.
 */
export async function outsideClient(): Promise<APIRequestContext> {
  return playwrightRequest.newContext({ ignoreHTTPSErrors: true });
}

const gateCookie = REVIEW ? `${REVIEW_COOKIE.name}=${REVIEW_COOKIE.value}; ` : "";

export async function refreshOutside(api: APIRequestContext, cookieValue: string) {
  return api.post(`${APP}/v1/auth/refresh`, {
    headers: { Cookie: `${gateCookie}${COOKIE}=${cookieValue}`, Origin: APP, "X-Packly-CSRF": "1" },
  });
}

export async function openUserMenu(page: Page) {
  await page.getByRole("button", { name: "قائمة الحساب" }).click();
}

/** Fails on serious or critical axe violations (WCAG 2.0/2.1 A and AA rules).
 * On failure the message and an attached JSON name each offending element
 * (selector, HTML, axe's summary; colours and ratio for color-contrast). */
export async function expectAccessible(page: Page, label: string): Promise<void> {
  // Audit the settled page. A colour transition in flight (e.g. a submit
  // button easing from its disabled shade to its hover colour right after a
  // click) shows intermediate colours no user reads; WebKit's axe sampled one
  // (#5095cc = 40% from primary/50 to primary-hover). Infinite animations
  // (spinners) are not awaited. Every rule still runs, on the final colours.
  await page.waitForFunction(() =>
    document
      .getAnimations()
      .every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity),
  );
  const result = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21aa"]).analyze();
  const serious = result.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  let message = label;
  if (serious.length > 0) {
    const reports = reportViolations(serious);
    message = `${label} (${result.url})\n${formatViolations(reports)}`;
    await test.info().attach(`axe-${label}.json`, {
      body: JSON.stringify({ label, url: result.url, timestamp: result.timestamp, violations: reports }, null, 2),
      contentType: "application/json",
    });
  }
  expect(serious.map((v) => `${v.id}: ${v.help}`), message).toEqual([]);
}

/** Create an organization through the UI; returns its id (from the URL). */
export async function createOrganization(
  page: Page,
  input: { type: "buyer" | "factory"; name: string; address?: string },
): Promise<string> {
  await page.goto("/organizations/new");
  await page.getByRole("radio", { name: input.type === "buyer" ? /^مشتري/ : /^مصنع/ }).check();
  await page.getByLabel("اسم المنشأة").fill(input.name);
  if (input.address !== undefined) await page.getByLabel("العنوان (اختياري)").fill(input.address);
  await page.getByRole("button", { name: "إنشاء المنشأة" }).click();
  await expect(page.getByRole("heading", { level: 1, name: input.name })).toBeVisible();
  const match = /\/o\/([0-9a-f-]{36})$/.exec(new URL(page.url()).pathname);
  if (!match?.[1]) throw new Error(`unexpected URL ${page.url()}`);
  return match[1];
}

export const orgSwitcher = (page: Page) => page.getByRole("button", { name: /تبديل المنشأة|اختيار منشأة/ });

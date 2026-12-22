/**
 * BT0–BT12 (Step 2.1 design 12.2) in Chromium, Firefox and WebKit, against
 * the real API over HTTPS (packly_e2e). No mocked API responses: route
 * interception only withholds a real server response from the browser to
 * simulate a lost or abandoned response (BT9, BT12), or delays delivery of a
 * request to the server and then hands the browser the server's real answer
 * (BT10b).
 */
import type { Page, Response } from "@playwright/test";
import { expect, test } from "@playwright/test";
import {
  apiRequests,
  APP,
  backendEvents,
  COOKIE,
  CROSS_SITE,
  expiredDialog,
  home,
  openUserMenu,
  outsideClient,
  refreshCookie,
  refreshOutside,
  SAME_SITE,
  signUp,
} from "./helpers";
import { REVIEW } from "./review.mjs";


/** POST /v1/auth/refresh from inside `page`, returning status and code. */
function refreshFrom(
  page: Page,
  url: string,
  init: { mode: RequestMode; referrerPolicy?: ReferrerPolicy; header?: boolean; credentials?: RequestCredentials },
) {
  return page.evaluate(
    async ({ url, init }) => {
      try {
        const res = await fetch(url, {
          method: "POST",
          mode: init.mode,
          credentials: init.credentials ?? "same-origin",
          ...(init.referrerPolicy ? { referrerPolicy: init.referrerPolicy } : {}),
          headers: init.header === false ? {} : { "X-Packly-CSRF": "1" },
        });
        if (res.type === "opaque") return { status: 0, code: "opaque" };
        const body = (await res.json().catch(() => ({}))) as { code?: string };
        return { status: res.status, code: body.code ?? null };
      } catch (e) {
        return { status: -1, code: String(e) };
      }
    },
    { url, init },
  );
}

async function sessionIsLive(page: Page) {
  const r = await refreshFrom(page, "/v1/auth/refresh", { mode: "cors" });
  expect(r.status, "the session is still live").toBe(200);
}

test("BT0: sign-in sets __Host-packly_rt with Secure, HttpOnly, SameSite=Strict, Path=/", async ({ page, context, browserName }) => {
  const issued: string[] = [];
  page.on("response", (r) => {
    if (r.url().endsWith("/v1/auth/register")) {
      void r.headerValue("set-cookie").then((v) => v && issued.push(v));
    }
  });
  await signUp(page);
  // What the server sent (every engine).
  expect(issued).toHaveLength(1);
  const attributes = (issued[0] ?? "").split(";").slice(1).map((a) => a.trim().toLowerCase());
  expect(attributes).toEqual(expect.arrayContaining(["httponly", "path=/", "samesite=strict", "secure"]));
  expect(attributes.some((a) => a.startsWith("domain="))).toBe(false);
  // What the browser stored. Playwright's WebKit port for Windows does not
  // keep SameSite in its cookie store (it reports "None" although the header
  // says Strict); that build is not Safari, and the Linux CI WebKit is checked.
  const cookie = await refreshCookie(context);
  expect(cookie).toBeDefined();
  const windowsWebKit = browserName === "webkit" && process.platform === "win32";
  if (windowsWebKit) {
    test.info().annotations.push({ type: "known engine limitation", description: `stored sameSite=${cookie?.sameSite ?? "?"}` });
  }
  expect(cookie).toMatchObject({
    name: COOKIE,
    secure: true,
    httpOnly: true,
    path: "/",
    ...(windowsWebKit ? {} : { sameSite: "Strict" }),
  });
  expect(cookie?.domain.replace(/^\./, "")).toBe("localhost");
  // Never readable from the page.
  expect(await page.evaluate(() => document.cookie)).not.toContain(COOKIE);
});

test("BT1: same-origin fetch in cors mode sends the app Origin under every referrer policy", async ({ page }) => {
  await signUp(page);
  for (const referrerPolicy of [undefined, "no-referrer", "same-origin"] as const) {
    const r = await refreshFrom(page, "/v1/auth/refresh", { mode: "cors", ...(referrerPolicy ? { referrerPolicy } : {}) });
    expect(r, `policy ${referrerPolicy ?? "default"}`).toEqual({ status: 200, code: null });
  }
});

test("BT2: same-origin mode under no-referrer: refused, or sent with the genuine Origin", async ({ page, browserName }) => {
  // Fetch Standard: outside "cors" mode, no-referrer serializes Origin as
  // "null" and the guard must refuse. Whether each engine does so was
  // unverified (design 6.5) and is recorded here. The only acceptable
  // outcomes: a refusal, or acceptance, which the guard grants only for the
  // exact allowed app Origin. The app itself always uses "cors" mode.
  await signUp(page);
  const before = backendEvents("auth.csrf_rejected");
  const r = await refreshFrom(page, "/v1/auth/refresh", { mode: "same-origin", referrerPolicy: "no-referrer" });
  test.info().annotations.push({ type: "BT2 outcome", description: `${browserName}: HTTP ${r.status}` });
  if (r.status === 403) {
    expect(r.code).toBe("csrf_rejected");
    expect(backendEvents("auth.csrf_rejected")).toBe(before + 1);
  } else {
    expect(r).toEqual({ status: 200, code: null });
    expect(backendEvents("auth.csrf_rejected")).toBe(before);
  }
  await sessionIsLive(page);
});

test("BT3/BT4: other-site and same-site pages cannot use the session", async ({ page, context, browserName }) => {
  await signUp(page);
  const cookieBefore = (await refreshCookie(context))?.value;
  const attacker = await context.newPage();
  const seen: Record<string, boolean | null> = {};
  const watch = (label: string) => {
    const handler = (req: import("@playwright/test").Request) => {
      if (!req.url().endsWith("/v1/auth/refresh")) return;
      void req.allHeaders().then((h) => {
        seen[label] = h.cookie === undefined ? null : h.cookie.includes(COOKIE);
      });
    };
    attacker.on("request", handler);
    return () => attacker.off("request", handler);
  };

  // BT3: another site (127.0.0.1): a form post and a no-cors fetch.
  let before = backendEvents("auth.csrf_rejected");
  const reached = apiRequests("/v1/auth/refresh");
  await attacker.goto(CROSS_SITE);
  let stop = watch("cross-site form");
  await Promise.all([
    attacker.waitForURL(`${APP}/v1/auth/refresh`),
    attacker.evaluate((target) => {
      const form = document.createElement("form");
      form.method = "POST";
      form.action = target;
      document.body.append(form);
      form.submit();
    }, `${APP}/v1/auth/refresh`),
  ]);
  // Review deployment: the reviewers' cookie is SameSite=Lax, so a cross-site
  // POST comes without it and stops at the gate. Otherwise the API refuses it.
  if (!REVIEW) expect(await attacker.textContent("body")).toContain("csrf_rejected");
  stop();
  await attacker.goto(CROSS_SITE);
  stop = watch("cross-site no-cors");
  const opaque = await refreshFrom(attacker, `${APP}/v1/auth/refresh`, { mode: "no-cors", header: false, credentials: "include" });
  expect(opaque.status).toBe(0);
  if (REVIEW) {
    // Neither attempt reached the API, not even as another method. The answer
    // of the same-site attempt below proves that this log would show it.
    expect(apiRequests("/v1/auth/refresh")).toEqual(reached);
    expect(backendEvents("auth.csrf_rejected")).toBe(before);
  } else {
    await expect.poll(() => backendEvents("auth.csrf_rejected")).toBe(before + 2);
  }
  stop();
  expect((await refreshCookie(context))?.value).toBe(cookieBefore);

  // BT4: same site, different origin (localhost:5444): cookie sent, still refused.
  before = backendEvents("auth.csrf_rejected");
  await attacker.goto(SAME_SITE);
  stop = watch("same-site form");
  await Promise.all([
    attacker.waitForURL(`${APP}/v1/auth/refresh`),
    attacker.evaluate((target) => {
      const form = document.createElement("form");
      form.method = "POST";
      form.action = target;
      document.body.append(form);
      form.submit();
    }, `${APP}/v1/auth/refresh`),
  ]);
  expect(await attacker.textContent("body")).toContain("csrf_rejected");
  stop();
  await attacker.goto(SAME_SITE);
  await refreshFrom(attacker, `${APP}/v1/auth/refresh`, { mode: "no-cors", header: false, credentials: "include" });
  await expect.poll(() => backendEvents("auth.csrf_rejected")).toBe(before + 2);

  // Every attempt that reached the API got a 403, never a new session.
  const attempts = apiRequests("/v1/auth/refresh").slice(reached.length);
  expect(attempts).toEqual(Array(REVIEW ? 2 : 4).fill({ method: "POST", status: 403 }));

  // The session is unchanged: same cookie, still usable from the app.
  expect((await refreshCookie(context))?.value).toBe(cookieBefore);
  await sessionIsLive(page);

  // Where the engine exposes the Cookie header, SameSite=Strict is observable.
  test.info().annotations.push({ type: "cookie-header", description: JSON.stringify(seen) });
  // Playwright's WebKit port for Windows does not implement SameSite (see BT0):
  // there the cross-site cookie is recorded, not asserted. The guard's refusal
  // and the unchanged session above are asserted in every engine; Linux CI
  // WebKit enforces this assertion too.
  const windowsWebKit = browserName === "webkit" && process.platform === "win32";
  if (seen["same-site form"] === true && !windowsWebKit) {
    expect(seen["cross-site form"], "cross-site form must not carry the cookie").not.toBe(true);
  }
  if (windowsWebKit) {
    test.info().annotations.push({
      type: "known engine limitation",
      description: `cross-site form carried the cookie: ${String(seen["cross-site form"])}`,
    });
  }
});

test("BT5: a cross-origin fetch with X-Packly-CSRF is stopped at the preflight", async ({ page, context }) => {
  await signUp(page);
  const attacker = await context.newPage();
  await attacker.goto(CROSS_SITE);
  const before = backendEvents("auth.csrf_rejected");
  const posts: string[] = [];
  attacker.on("request", (req) => {
    if (req.method() === "POST") posts.push(req.url());
  });
  const r = await refreshFrom(attacker, `${APP}/v1/auth/refresh`, { mode: "cors", credentials: "include" });
  expect(r.status).toBe(-1); // TypeError: the preflight is not approved
  // The POST never reached the API (a refused POST would log csrf_rejected).
  await page.waitForTimeout(500);
  expect(backendEvents("auth.csrf_rejected")).toBe(before);
  await sessionIsLive(page);
  test.info().annotations.push({ type: "posts-seen-by-browser", description: JSON.stringify(posts) });
});

test("BT6: two tabs with expired tokens call the API at once: both succeed, no reuse", async ({ page, context }) => {
  test.setTimeout(120_000);
  await signUp(page);
  const second = await context.newPage();
  await second.goto("/");
  await expect(home(second)).toBeVisible();
  const reuse = backendEvents("auth.refresh_reuse");
  const refreshes: Response[] = [];
  for (const p of [page, second]) {
    p.on("response", (r) => {
      if (r.url().endsWith("/v1/auth/refresh")) refreshes.push(r);
    });
  }
  // Access TTL is 45 s and the app refreshes 30 s before expiry; /me is
  // stale after 30 s. Waiting 32 s makes the next /me need a refresh.
  await page.waitForTimeout(32_000);
  const meCalls = [page, second].map((p) => p.waitForResponse((r) => r.url().endsWith("/v1/me")));
  await Promise.all(
    [page, second].map((p) => p.evaluate(() => window.dispatchEvent(new Event("visibilitychange")))),
  );
  const answers = await Promise.all(meCalls);
  expect(answers.map((r) => r.status())).toEqual([200, 200]);
  expect(refreshes.length).toBeGreaterThanOrEqual(2);
  expect(refreshes.every((r) => r.status() === 200)).toBe(true);
  expect(backendEvents("auth.refresh_reuse")).toBe(reuse);
  await sessionIsLive(page);
});

test("BT7: five tabs reloaded at once stay signed in, no reuse", async ({ page, context }) => {
  await signUp(page);
  const tabs = [page];
  for (let i = 0; i < 4; i++) tabs.push(await context.newPage());
  await Promise.all(tabs.slice(1).map((t) => t.goto("/")));
  const reuse = backendEvents("auth.refresh_reuse");
  await Promise.all(tabs.map((t) => t.reload()));
  for (const t of tabs) await expect(home(t)).toBeVisible();
  expect(backendEvents("auth.refresh_reuse")).toBe(reuse);
});

test("BT8: logout in tab A shows sign-in in tab B; B's next request 401, then refresh 401", async ({ page, context }) => {
  await signUp(page);
  const tabB = await context.newPage();
  const tokenB = tabB
    .waitForResponse((r) => r.url().endsWith("/v1/auth/refresh") && r.status() === 200)
    .then(async (r) => ((await r.json()) as { access_token: string }).access_token);
  await tabB.goto("/");
  await expect(home(tabB)).toBeVisible();
  const oldToken = await tokenB;

  await openUserMenu(page);
  await page.getByRole("menuitem", { name: "تسجيل الخروج" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await expect(expiredDialog(tabB)).toBeVisible();

  const after = await tabB.evaluate(async (token) => {
    const me = await fetch("/v1/me", { mode: "cors", headers: { Authorization: `Bearer ${token}` } });
    const rf = await fetch("/v1/auth/refresh", { method: "POST", mode: "cors", headers: { "X-Packly-CSRF": "1" } });
    return [me.status, rf.status];
  }, oldToken);
  expect(after).toEqual([401, 401]);
});

test("BT9: a tab closed, or reloaded, during its refresh: the next refresh is a replay", async ({ page, context }) => {
  await signUp(page);
  const api = await outsideClient();
  for (const variant of ["closed", "reloaded"] as const) {
    const tab = await context.newPage();
    const replayed = backendEvents("auth.refresh_replayed");
    const reuse = backendEvents("auth.refresh_reuse");
    let delivered!: () => void;
    const reachedServer = new Promise<void>((r) => (delivered = r));
    // The route is deliberately never fulfilled: the response is withheld.
    await tab.route("**/v1/auth/refresh", async () => {
      const value = (await refreshCookie(context))?.value ?? "";
      const res = await refreshOutside(api, value); // the server rotates…
      expect(res.status()).toBe(200);
      delivered(); // …and the tab never receives the response
    });
    void tab.goto("/").catch(() => undefined);
    await reachedServer;
    if (variant === "closed") {
      await tab.close();
    } else {
      await tab.unroute("**/v1/auth/refresh");
      await tab.reload();
      await expect(home(tab)).toBeVisible();
    }
    const fresh = await context.newPage();
    await fresh.goto("/");
    await expect(home(fresh)).toBeVisible();
    expect(backendEvents("auth.refresh_replayed"), variant).toBeGreaterThan(replayed);
    expect(backendEvents("auth.refresh_reuse"), variant).toBe(reuse);
    await fresh.close();
  }
  await sessionIsLive(page);
  await api.dispose();
});

test("BT10: without Web Locks, two and five tabs refreshing at once stay signed in", async ({ page, context }) => {
  await context.addInitScript(() => {
    delete (Navigator.prototype as unknown as Record<string, unknown>).locks;
  });
  await signUp(page);
  expect(await page.evaluate(() => "locks" in navigator)).toBe(false);
  const tabs = [page];
  for (let i = 0; i < 4; i++) tabs.push(await context.newPage());
  await Promise.all(tabs.slice(1).map((t) => t.goto("/")));
  const reuse = backendEvents("auth.refresh_reuse");
  for (const group of [tabs.slice(0, 2), tabs]) {
    await Promise.all(group.map((t) => t.reload()));
    for (const t of group) await expect(home(t)).toBeVisible();
  }
  expect(backendEvents("auth.refresh_reuse")).toBe(reuse);
  await expect(page.getByText(/غير مدعوم|unsupported/i)).toHaveCount(0);
});

test("BT10b: a refresh carrying T0, delayed until another tab rotated twice, is superseded and retried with the current cookie", async ({ page, context }) => {
  await signUp(page);
  const api = await outsideClient();
  const reuse = backendEvents("auth.refresh_reuse");
  const superseded = backendEvents("auth.refresh_superseded");
  const t0 = (await refreshCookie(context))?.value ?? "";
  expect(t0).not.toBe("");

  let rotatedTwice!: () => void;
  const otherTabDone = new Promise<void>((r) => (rotatedTwice = r));
  let held!: () => void;
  const requestHeld = new Promise<void>((r) => (held = r));
  const seen: { status: number; cookie: string }[] = [];
  const late = await context.newPage();
  await late.route("**/v1/auth/refresh", async (route) => {
    const cookie = (await refreshCookie(context))?.value ?? "";
    if (seen.length === 0) {
      // The browser sent this request with T0. Hold it in the network until
      // another tab has rotated T0 → T1 → T2, then deliver it to the server
      // with exactly that cookie and give the browser the server's answer.
      expect(cookie).toBe(t0);
      held();
      await otherTabDone;
      const response = await refreshOutside(api, t0);
      seen.push({ status: response.status(), cookie });
      await route.fulfill({ response });
      return;
    }
    // A new request: the browser attaches whatever cookie it holds now.
    const response = await route.fetch();
    seen.push({ status: response.status(), cookie });
    await route.fulfill({ response });
  });
  void late.goto("/").catch(() => undefined);
  await requestHeld;

  // Another tab rotates twice while the late request is still in flight.
  const rotations: string[] = [];
  for (let i = 0; i < 2; i++) {
    expect(await refreshFrom(page, "/v1/auth/refresh", { mode: "cors" })).toEqual({ status: 200, code: null });
    rotations.push((await refreshCookie(context))?.value ?? "");
  }
  expect(new Set([t0, ...rotations]).size).toBe(3);
  rotatedTwice();

  await expect(home(late)).toBeVisible();
  expect(seen[0]).toEqual({ status: 409, cookie: t0 });
  expect(seen[1]).toEqual({ status: 200, cookie: rotations[1] }); // the current cookie, T2
  expect(seen).toHaveLength(2);
  expect(backendEvents("auth.refresh_superseded")).toBe(superseded + 1);
  expect(backendEvents("auth.refresh_reuse")).toBe(reuse);
  await expect(expiredDialog(late)).toHaveCount(0);
  await late.unroute("**/v1/auth/refresh");
  await sessionIsLive(page);
  await api.dispose();
});

test("BT11: without Web Locks and BroadcastChannel, logout reaches tab B via storage; no token in web storage", async ({ page, context }) => {
  await context.addInitScript(() => {
    delete (Navigator.prototype as unknown as Record<string, unknown>).locks;
    delete (window as unknown as Record<string, unknown>).BroadcastChannel;
    const writes: string[] = [];
    (window as unknown as { __writes: string[] }).__writes = writes;
    // eslint-disable-next-line @typescript-eslint/unbound-method -- re-bound with call() below
    const original = Storage.prototype.setItem;
    Storage.prototype.setItem = function (key: string, value: string) {
      writes.push(`${key}=${value}`);
      original.call(this, key, value);
    };
  });
  const tokens: string[] = [];
  context.on("response", (r) => {
    if (/\/v1\/auth\/(refresh|register|email\/otp\/verify)$/.test(r.url()) && r.ok()) {
      void r.json().then((b: { access_token?: string }) => b.access_token && tokens.push(b.access_token)).catch(() => undefined);
    }
  });
  await signUp(page);
  const cookie = (await refreshCookie(context))?.value ?? "";
  const tabB = await context.newPage();
  await tabB.goto("/");
  await expect(home(tabB)).toBeVisible();
  expect(await tabB.evaluate(() => typeof (window as unknown as Record<string, unknown>).BroadcastChannel)).toBe("undefined");

  await openUserMenu(page);
  await page.getByRole("menuitem", { name: "تسجيل الخروج" }).click();
  await expect(expiredDialog(tabB)).toBeVisible();

  expect(tokens.length).toBeGreaterThan(0);
  for (const p of [page, tabB]) {
    const stored = await p.evaluate(() => ({
      writes: (window as unknown as { __writes: string[] }).__writes,
      local: JSON.stringify(Object.keys(localStorage).map((k) => [k, localStorage.getItem(k)])),
      session: JSON.stringify(Object.keys(sessionStorage).map((k) => [k, sessionStorage.getItem(k)])),
    }));
    const text = JSON.stringify(stored);
    for (const secret of [...tokens, cookie]) expect(text).not.toContain(secret);
  }
});

test("BT12: a lost refresh response is retried and answered by replay; the user stays signed in", async ({ page, context }) => {
  await signUp(page);
  const api = await outsideClient();
  const replayed = backendEvents("auth.refresh_replayed");
  const reuse = backendEvents("auth.refresh_reuse");
  let first = true;
  await page.route("**/v1/auth/refresh", async (route) => {
    if (!first) return route.continue();
    first = false;
    const value = (await refreshCookie(context))?.value ?? "";
    expect((await refreshOutside(api, value)).status()).toBe(200); // reached the server
    await route.abort("failed"); // the browser never gets the response
  });
  const retry = page.waitForResponse((r) => r.url().endsWith("/v1/auth/refresh"));
  await page.reload();
  expect((await retry).status()).toBe(200);
  await expect(home(page)).toBeVisible();
  expect(backendEvents("auth.refresh_replayed")).toBeGreaterThan(replayed);
  expect(backendEvents("auth.refresh_reuse")).toBe(reuse);
  await page.unroute("**/v1/auth/refresh");
  await sessionIsLive(page);
  await api.dispose();
});

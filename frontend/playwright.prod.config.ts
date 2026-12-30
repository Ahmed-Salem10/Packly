import { defineConfig, devices } from "@playwright/test";
import base, { APP } from "./playwright.config";

// Phase 7.1B: the browser suite against the PRODUCTION build, served exactly
// as deployed (the web image: Caddy, the strict CSP and the edge routing) on
// https://localhost:5443, instead of the Vite dev server. Run:
//   docker build -f frontend/Dockerfile -t packly-web:ci .   (repository root)
//   node e2e/prepare.mjs && npx playwright test -c playwright.prod.config.ts --project chromium
// (or --project webkit)
// The browser reports every Content-Security-Policy violation to Caddy, and
// e2e/web-container-teardown.mjs fails the run if there was any.
const servers = Array.isArray(base.webServer) ? base.webServer : [];

export default defineConfig({
  ...base,
  globalTeardown: "./e2e/web-container-teardown.mjs",
  reporter: [["list"], ["html", { open: "never", outputFolder: "playwright-report-prod" }]],
  outputDir: "test-results-prod",
  use: {
    ...base.use,
    // The build carries Google Tag Manager. Nothing but this computer is
    // reachable from the tests: they are not counted as visitors, and a tag
    // added to the container later cannot fail them.
    proxy: { server: "http://127.0.0.1:9", bypass: "localhost,127.0.0.1" },
    // Failure traces WITHOUT DOM snapshots: the snapshotter fetch()es blob:
    // images from inside the page (the gallery's protected images), which the
    // production CSP rightly blocks with connect-src 'self' and reports, so
    // the run would fail on the harness, not the app. Actions, console,
    // network and screenshots are still recorded. The CSP is unchanged.
    trace: { mode: "retain-on-failure", snapshots: false, screenshots: true, sources: true },
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    // WebKit's CI run uses this build, not the dev server: on Linux, tabs that
    // load Vite's dozens of unbundled modules at the same moment sometimes
    // never get an answer for one of them, and wait forever. The production
    // build has no such files (docs/operations/frontend-serving.md).
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
  ],
  webServer: servers.map((server) =>
    server.command === "npx vite"
      ? {
          command: "node e2e/web-container.mjs",
          url: APP,
          ignoreHTTPSErrors: true,
          reuseExistingServer: false,
          timeout: 120_000,
          gracefulShutdown: { signal: "SIGTERM", timeout: 10_000 },
        }
      : server,
  ),
});

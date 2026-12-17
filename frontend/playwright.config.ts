import path from "node:path";
import { defineConfig, devices } from "@playwright/test";

// Browser tests BT0–BT12 (Step 2.1 design 12.2) over HTTPS on localhost.
// Run `npm run e2e` (prepare.mjs, then this config). The backend runs against
// packly_e2e only (packly/scripts/e2e_server.py).
const run = path.resolve(import.meta.dirname, "e2e/.run");
export const APP = "https://localhost:5443";
export const API_PORT = 8100;
export const ACCESS_TTL = 45; // short, so BT6 can wait for expiry

export default defineConfig({
  testDir: "e2e",
  testMatch: /.*\.spec\.ts/,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  timeout: 90_000,
  expect: { timeout: 10_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL: APP,
    ignoreHTTPSErrors: true,
    locale: "ar-EG",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", use: { ...devices["Desktop Firefox"] } },
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
  ],
  webServer: [
    {
      command: [
        "uv run python scripts/e2e_server.py serve",
        `--port ${API_PORT}`,
        `--origin ${APP}`,
        `--outbox "${path.join(run, "outbox")}"`,
        `--log-file "${path.join(run, "backend.log")}"`,
        `--access-ttl ${ACCESS_TTL}`,
        // Phase 5, Step 5.5 (B-D): a deadline the browser test can reach.
        "--rfq-min-deadline-seconds 60",
        // Phase 6A.6: every browser test runs with the suggestions panel on
        // (suggestions.spec.ts; the other specs must coexist with it).
        "--factory-suggestions",
      ].join(" "),
      cwd: path.resolve(import.meta.dirname, "../packly"),
      url: `http://127.0.0.1:${API_PORT}/healthz`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: "npx vite",
      url: APP,
      ignoreHTTPSErrors: true,
      reuseExistingServer: false,
      env: {
        PACKLY_API_URL: `http://127.0.0.1:${API_PORT}`,
        PACKLY_HTTPS_CERT: path.join(run, "cert.pem"),
        PACKLY_HTTPS_KEY: path.join(run, "key.pem"),
        PACKLY_WEB_PORT: "5443",
      },
      timeout: 60_000,
    },
    {
      command: "node e2e/attacker-server.mjs 5444 localhost",
      url: "https://localhost:5444",
      ignoreHTTPSErrors: true,
      reuseExistingServer: false,
    },
    {
      command: "node e2e/attacker-server.mjs 5445 127.0.0.1",
      url: "https://127.0.0.1:5445",
      ignoreHTTPSErrors: true,
      reuseExistingServer: false,
    },
  ],
});

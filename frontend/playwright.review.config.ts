import { defineConfig } from "@playwright/test";

// The production build behind the reviewers' gate (docs/operations/
// review-deployment.md): the same specs as playwright.prod.config.ts, in a
// browser that signs in at the gate as a reviewer. Set before the base config
// is loaded, for this process, its workers and the web container.
process.env.PACKLY_E2E_REVIEW = "1";
const { default: base } = await import("./playwright.prod.config");
const { REVIEWER } = await import("./e2e/review.mjs");

export default defineConfig({
  ...base,
  use: { ...base.use, httpCredentials: REVIEWER },
});

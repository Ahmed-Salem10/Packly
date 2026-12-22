// The review deployment (deploy/caddy/access/review.caddy) in the browser
// tests: throwaway values for the container on localhost, never a real secret.
export const REVIEW = process.env.PACKLY_E2E_REVIEW === "1";
export const REVIEWER = { username: "reviewer", password: "a-throwaway-reviewer-password" };
export const REVIEW_COOKIE = { name: "__Host-packly_review", value: "e2e0".repeat(16) };

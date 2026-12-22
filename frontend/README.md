# Packly frontend

React + TypeScript (Vite), Tailwind CSS, Radix primitives (RTL), React Router,
TanStack Query, react-hook-form + zod. Arabic, right-to-left, self-hosted
Cairo and IBM Plex Mono. Talks only to the real Packly API, same-origin
through the dev server's `/v1` proxy (the refresh cookie is `__Host-`,
`SameSite=Strict`).

```bash
npm ci
npm run dev          # http://localhost:5173, proxies /v1 to http://127.0.0.1:8000
npm run typecheck && npm run lint && npm test && npm run build
npm run api:types    # regenerate src/api/schema.d.ts from ../packly/openapi.json
npm run api:check    # fails if the committed types are out of date
```

For local development the backend needs `AUTH_ALLOWED_ORIGINS=http://localhost:5173`
and `AUTH_COOKIE_SECURE=false` (development only; see `packly/.env.example`).

## Session handling

`src/auth/session.ts` implements the Step 2.1 design, section 8: the access
token only in memory, refresh through the HttpOnly cookie, the Web Lock
`packly-auth-refresh` with a fallback when Web Locks is missing, and
cross-tab signals (`BroadcastChannel`, else `storage` events) that carry only
`{type, at}`.

## Browser tests (BT0–BT12 and app flows)

```bash
npx playwright install chromium firefox webkit   # once
npm run e2e
```

`e2e/prepare.mjs` creates a self-signed certificate in `e2e/.run/` (ignored)
and drops and recreates exactly the `packly_e2e` database, then upgrades it
to the current migration head, so every run starts empty. This goes through
`packly/scripts/e2e_server.py`, which derives its targets from the validated
TEST settings and never touches another database. It refuses, changing
nothing, while any other session is connected to `packly_e2e` (for example a
backend left running from an earlier run). Playwright then starts the
backend (`APP_ENV=test`, outbox email sender), Vite over HTTPS on
`https://localhost:5443`, and two stand-in "other site" pages on
`https://localhost:5444` (same site) and `https://127.0.0.1:5445` (cross site).
Member-management tests (`e2e/members.spec.ts`) add second members with the
test-only `e2e_server.py seed-membership` command (`seedMembership` in
`e2e/helpers.ts`), which refuses any database but `packly_e2e`; invitations
arrive in Step 2.6. The IP rate limiters are off in this backend only; per-address OTP limits
stay on, so some tests wait out the 60 s code cooldown.

`npm run e2e` uses the dev server for all three browsers. WebKit can stall
there while it loads Vite's module files, most often in BT10. CI therefore
runs WebKit against the production build; do the same before trusting a WebKit
failure:

```bash
docker build -f Dockerfile -t packly-web:ci ..
npm run e2e -- -c playwright.prod.config.ts --project=webkit
```

The measurements are in `docs/operations/frontend-serving.md`.

## Code splitting (Step 2.8)

Pages behind sign-in load per route (`lazy` in `src/app/router.tsx`); the first
load carries only sign-in, the home redirect and the not-found page. Page
components are still imported directly by their unit tests.

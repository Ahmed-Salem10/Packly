# Production frontend serving (Phase 7.1B)

**Status: implemented and tested locally and in CI only. Nothing is deployed.**
There is no production host, domain, certificate or DNS record. Every value
that names one is a placeholder the founder supplies.

## What it is

A web image (`frontend/Dockerfile`) that holds the production build of the
React app (`dist/`) and Caddy 2.11.9, rebuilt with Go 1.27.5 and fixed
modules (see
[release-artifacts.md](release-artifacts.md#patched-third-party-binaries)).
It is the only public entry point:

| Request | Handled by |
|---|---|
| `/readyz`, `/metrics`, `/docs`, `/redoc`, `/openapi.json` and anything below them (any case, any `..`/`%2e` form) | Caddy, `404`. Never proxied. |
| `/v1`, `/v1/*`, `/healthz` | Reverse proxy to the API (`api:8000`); body limit 11 MB (`413` at the edge) |
| `/assets/*` | Static, `Cache-Control: public, max-age=31536000, immutable`; a missing asset is `404`, never the app shell |
| any other `GET`/`HEAD` | The app shell (`index.html`, `no-cache`) for client-side routes |
| any other method | `405`, `Allow: GET, HEAD` |
| plain HTTP | `308` to `https://<site>` with the same path and query |

Static responses carry a strict policy: `script-src 'self'`, plus Google Tag Manager (below), with no
`unsafe-inline` and no `unsafe-eval`, `frame-ancestors 'none'`,
`object-src 'none'`, nosniff, `Referrer-Policy: no-referrer`, COOP,
`X-Frame-Options: DENY`, and HSTS with `max-age` from `PACKLY_HSTS_MAX_AGE`
(default 300 s; **no `preload`**). API responses keep their own headers.

Caddy runs as UID/GID 10002 with no file capability (removed in the image),
no Linux capabilities, `no-new-privileges`, a read-only root file system and
the admin API off. It listens on 8080/8443; the host maps 80 → 8080 and
443 → 8443. Only HTTP/1.1 and HTTP/2 are offered (no HTTP/3 advertisement).
A request whose `Host` does not match its TLS SNI is refused (`421`); an
unknown SNI gets no certificate.

Forwarding headers sent by clients (`X-Forwarded-For`, `X-Forwarded-Proto`,
`X-Forwarded-Host`, `X-Real-IP`) are replaced by Caddy. The API trusts
forwarding headers only from the web container's fixed address
(`FORWARDED_ALLOW_IPS=172.30.10.10` in `deploy/compose.prod.yml`).

### Zod and the CSP

The policy forbids eval. Zod 4 probes for eval on its first parse; the
exception is caught, but browsers still report a violation. The app sets
`z.config({ jitless: true })` before anything else runs (`src/zodConfig.ts`),
which skips the probe and the compiled fast path. The CSP check in CI found
this; keep the import first in `src/main.tsx`.

### Inline styles and the nonce

`style-src` is `'self' 'nonce-{http.request.uuid}'`: a nonce that is new on
every app-shell response, never `unsafe-inline`. Caddy's `templates` runs
only on the app shell (`handle @app`, `text/html` only) and writes the same
value into the policy and into `<meta name="packly-style-nonce">` in
`index.html`. `src/cspNonce.ts` (imported first in `src/main.tsx`) copies it
into `__webpack_nonce__`, which `react-style-singleton` reads for the
`<style>` element that Radix dialogs and menus add to lock scrolling. Under
the Vite dev server the meta tag holds the unprocessed template text, the
value fails the UUID check, and nothing is set (no policy applies there).

React `style={...}` props are set through the CSSOM, which the policy does
not restrict; a `style="..."` attribute in HTML or set with `setAttribute`
would be blocked. `packly/tests/test_deploy_config.py` pins the policy, the
template placement and the meta tag; the production-build browser run
proves that no page reports a violation.

The browser run's teardown (`e2e/web-container-teardown.mjs`) counts the
`/csp-report` requests in Caddy's access log and requires them to equal the
deliberate canaries; on a mismatch it lists the page (Referer) and time of
each report. Caddy does not log the report body.

### Google Tag Manager

Container `GTM-WK2VT285`. The official snippet is in `frontend/index.html`, the
one document of the single-page app, so it is on every page and loads once.

- **Policy.** The two inline scripts are allowed by their SHA-256 hashes, not by
  `unsafe-inline`; `test_deploy_config.py` fails when they differ. Only
  Google Tag Manager and Analytics 4 addresses are allowed. Tags of other
  companies (Meta, TikTok), Google Ads, Custom HTML tags and Custom JavaScript
  variables are blocked until the policy is changed on purpose.
- **Events.** `src/lib/analytics.ts` pushes to `dataLayer`: `page_view` on each
  route (`usePageTracking.ts`), one event per finished action of the API, and
  the steps of the forms. `page_path` and `page_location` have ids replaced by
  `:id` and keep only campaign parameters. No personal data is pushed.
- **Page views.** The container holds the Analytics 4 tag itself, which would
  send its own first page view with the full address. The line before the
  snippet, `gtag('set', {send_page_view: false})`, stops it. Keep "Enhanced
  measurement" off in the GA4 stream, or each page is counted twice, and keep
  "Allow user-provided data capabilities" off: it collects emails and phones.
- **Development.** The dev server leaves the snippet out; `PACKLY_GTM=1` keeps it.
- The page's `Cross-Origin-Opener-Policy: same-origin` may stop GTM's Preview
  window from connecting to the live site.

## Files

| File | Purpose |
|---|---|
| `frontend/Dockerfile`, `frontend/Dockerfile.dockerignore` | Web image; build context is the **repository root** |
| `deploy/caddy/Caddyfile` | Edge configuration |
| `deploy/compose.prod.yml` | Reference production topology (web, api, worker, clamav) |
| `deploy/.env.prod.example` | Variable names only |
| `packly/tests/test_deploy_config.py` | Static checks of the three files above (normal suite) |
| `packly/tests/test_edge_caddy.py` | Edge tests EB-1..EB-12 against real containers (`docker` marker) |
| `frontend/playwright.prod.config.ts`, `frontend/e2e/web-container*.mjs`, `frontend/e2e/edge.spec.ts` | Browser suite against the production build behind Caddy, with the CSP violation check |

## Running it locally

From the repository root:

```sh
docker build -t packly:ci packly
docker build -f frontend/Dockerfile -t packly-web:ci .

# Edge tests (throwaway containers and network named packly-t28-edge-*):
cd packly && PACKLY_RUN_DOCKER_TESTS=1 uv run pytest -q tests/test_edge_caddy.py

# Browser suite against the production build (or --project=webkit):
cd frontend && node e2e/prepare.mjs && npx playwright test -c playwright.prod.config.ts --project=chromium
```

`-c playwright.review.config.ts` runs the same specs behind the reviewers' gate
([review-deployment.md](review-deployment.md)).

### Why WebKit is tested on the production build

In CI, Chromium runs against both the dev server and the production build,
Firefox against the dev server, and WebKit against the production build.

BT10 opens four tabs at the same moment. On the Vite dev server WebKit
sometimes never got an answer for one or two of the module files, and the tab
waited until the test timed out. Measured on 2026-12-22 with Playwright's
Linux WebKit 27.2, the same test and the same backend:

| Pages from | Unmodified BT10, failed runs | 40 rounds of four new tabs, stalled rounds |
|---|---|---|
| Vite dev server | 10 of 30 | 2 signed in, 6 with Web Locks, 6 signed out |
| Production build (Caddy) | 0 of 30 | 0, 0 and 0 |
| Vite dev server, Chromium | not run | 0 signed in |

The files that never arrived were always the dev server's own unbundled
modules, before any Packly code ran. It happened signed out and with Web Locks
on or off, so it is not the session refresh that BT10 checks. The production
build has no such files. Which part is at fault, Vite or this WebKit build, is
not known: a trivial Vite application with 78 modules did not stall in 80
rounds. Playwright's Linux WebKit is not Safari, so this
measurement says nothing about Safari with the dev server, which no user has.

The browser run starts `packly-e2e-web` with `tls internal` (Caddy's own CA,
never a public one) and the test-only `PACKLY_CSP_EXTRA="; report-uri
/csp-report"`, so each violation becomes a logged request. `e2e/edge.spec.ts`
provokes one deliberate violation (a canary) to prove the path works; the
teardown fails the run unless the number of reports equals the number of
canaries. **`PACKLY_CSP_EXTRA` must be empty in production.**

Failure traces in this run are recorded **without DOM snapshots**. Playwright's
snapshotter `fetch()`es `blob:` images from inside the page, such as the
gallery's protected images, and `connect-src 'self'` rightly blocks that.
Each blocked fetch counts as an unexpected report, so the teardown would
fail on the test harness rather than the app (found and verified in Phase 7).
Actions, console, network and screenshots are still recorded. The CSP is
unchanged.

## Certificates (founder action)

`PACKLY_TLS_ISSUER` takes the ACME contact email in production (Let's
Encrypt via the HTTP-01/TLS-ALPN-01 challenges on ports 80/443), or
`internal` for local and CI runs only. Certificates are kept in the
`caddy_data` volume; back it up with the host, or accept re-issuance after
a loss (rate limits apply: do not recreate the volume repeatedly).

Before the first start, the founder must:

1. Own the domain and point an `A`/`AAAA` record at the host (**not done**).
2. Open ports 80 and 443 to the host, and nothing else publicly.
3. Fill the env file from `deploy/.env.prod.example`, outside the repository.
4. Use image **digests** (`registry/name@sha256:...`) for `PACKLY_WEB_IMAGE` and
   `PACKLY_API_IMAGE`; images are not published yet (7.1D-2 is inert).

## Staging-only checks

These cannot be proven locally and remain open:

- A real ACME certificate is issued and renewed; HTTP-01 reachable on 80.
- HSTS ramp (FD-B3): 300 s first, then 31536000 after a clean staging week;
  never `preload` without a separate decision.
- The ClamAV service with the reference compose settings (it is the
  documented exception: root start, no read-only root file system verified).
- Real client IPs reach the API logs and rate limits through the edge.
- Response times and the 11 MB upload through the edge on the real host.

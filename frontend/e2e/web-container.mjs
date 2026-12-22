// Phase 7.1B: serves the PRODUCTION build for the browser tests, exactly as
// deployed: the web image (Caddy + dist/) on https://localhost:5443, proxying
// /v1 and /healthz to the end-to-end backend (scripts/e2e_server.py).
//
// Used by playwright.prod.config.ts in place of the Vite dev server. The
// container is throwaway (named packly-e2e-web), hardened like production
// (read-only, no capabilities, no-new-privileges), uses Caddy's internal CA
// (never a public one). It is stopped on exit, which keeps its log for
// e2e/web-container-teardown.mjs; the teardown reads the log, fails the run on
// any unexpected CSP report (PACKLY_CSP_EXTRA makes each violation a logged
// request), and removes the container. A new run also removes it first.
//
// Linux (CI): host networking, so Caddy reaches the backend on 127.0.0.1.
// Elsewhere (Docker Desktop): published ports and host.docker.internal.
import { execFileSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { REVIEW, REVIEWER, REVIEW_COOKIE } from "./review.mjs";

const NAME = "packly-e2e-web";
const image = process.env.PACKLY_WEB_IMAGE ?? "packly-web:ci";
const apiPort = process.env.PACKLY_E2E_API_PORT ?? "8100";
const hostNetwork = process.platform === "linux";

function remove() {
  try {
    execFileSync("docker", ["rm", "-f", NAME], { stdio: "ignore" });
  } catch {
    // nothing to remove
  }
}

/** Review mode: an accounts file with one reviewer, as the runbook makes it. */
function reviewArgs() {
  const file = path.resolve(import.meta.dirname, ".run", "review-accounts");
  const hash = execFileSync(
    "docker",
    ["run", "--rm", "-i", "--network", "none", "--entrypoint", "caddy", image, "hash-password", "--bcrypt-cost", "4"],
    { input: `${REVIEWER.password}\n`, encoding: "utf-8" },
  ).trim();
  fs.writeFileSync(file, `${REVIEWER.username} ${hash}\n`);
  return [
    "-e", "PACKLY_EDGE_ACCESS=review",
    "-e", `PACKLY_REVIEW_COOKIE=${REVIEW_COOKIE.value}`,
    "--mount", `type=bind,source=${file},target=/run/packly-review/accounts,readonly`,
  ];
}

remove();
const args = [
  "run", "--name", NAME,
  "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
  "--tmpfs", "/data:uid=10002,gid=10002,mode=0700",
  "--tmpfs", "/config:uid=10002,gid=10002,mode=0700",
  "-e", "PACKLY_SITE_ADDRESS=localhost",
  "-e", "PACKLY_TLS_ISSUER=internal",
  "-e", "PACKLY_CSP_EXTRA=; report-uri /csp-report",
  ...(REVIEW ? reviewArgs() : []),
  ...(hostNetwork
    ? [
        "--network", "host",
        "-e", "PACKLY_HTTPS_PORT=5443",
        "-e", "PACKLY_HTTP_PORT=5480",
        "-e", `PACKLY_API_UPSTREAM=127.0.0.1:${apiPort}`,
      ]
    : [
        "-p", "127.0.0.1:5443:8443",
        "-p", "127.0.0.1:5480:8080",
        "--add-host", "host.docker.internal:host-gateway",
        "-e", `PACKLY_API_UPSTREAM=host.docker.internal:${apiPort}`,
      ]),
  image,
];
const child = spawn("docker", args, {
  stdio: "inherit",
  env: { ...process.env, MSYS_NO_PATHCONV: "1" },
});
// Stopping keeps the container's log for e2e/web-container-teardown.mjs,
// which reads it and removes the container (a new run also removes it first).
function stop() {
  try {
    execFileSync("docker", ["stop", "-t", "5", NAME], { stdio: "ignore" });
  } catch {
    // not running
  }
}
for (const signal of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(signal, () => {
    stop();
    process.exit(0);
  });
}
process.on("exit", stop);
child.on("exit", (code) => process.exit(code ?? 1));

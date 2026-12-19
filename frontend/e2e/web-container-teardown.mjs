// Phase 7.1B: after the production-build browser run, fail if the browser
// reported any Content-Security-Policy violation other than the deliberate
// canaries of e2e/edge.spec.ts (each report is a request to /csp-report in
// Caddy's JSON access log), then remove the container.
import { execFileSync, spawnSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

// Same name as e2e/web-container.mjs (not imported: importing it would start a container).
const NAME = "packly-e2e-web";
const canaryFile = path.join(path.dirname(fileURLToPath(import.meta.url)), ".run", "csp-canaries");

export default async function teardown() {
  // Caddy logs to stderr; docker logs replays both streams.
  const read = spawnSync("docker", ["logs", NAME], {
    encoding: "utf-8",
    maxBuffer: 256 * 1024 * 1024,
  });
  try {
    execFileSync("docker", ["rm", "-f", NAME], { stdio: "ignore" });
  } catch {
    // already gone
  }
  if (read.status !== 0) {
    throw new Error(`could not read the web container's log (exit ${read.status})`);
  }
  const logs = `${read.stdout}${read.stderr}`;
  const reports = logs.split("\n").filter((line) => line.includes('"uri":"/csp-report'));
  const canaries = fs.existsSync(canaryFile)
    ? fs.readFileSync(canaryFile, "utf-8").split("\n").filter(Boolean).length
    : 0;
  fs.rmSync(canaryFile, { force: true });
  if (reports.length !== canaries) {
    // The page each report came from (its Referer and time), so the
    // offending page can be found; Caddy's access log has no report body.
    const pages = reports.map((line) => {
      try {
        const entry = JSON.parse(line);
        const referer = entry.request?.headers?.Referer?.[0] ?? "(no referer)";
        return `${new Date(entry.ts * 1000).toISOString()} ${referer}`;
      } catch {
        return line.slice(0, 300);
      }
    });
    throw new Error(
      `${reports.length} Content-Security-Policy report(s) but ${canaries} deliberate ` +
        `canary(ies) in the production-build run; reports from:\n  ${pages.join("\n  ")}`,
    );
  }
  console.log(`CSP: ${reports.length} report(s), all deliberate canaries; 0 unexpected violations`);
}

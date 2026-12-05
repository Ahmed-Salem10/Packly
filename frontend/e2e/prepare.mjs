// Prepares one end-to-end run (design 14.7):
// 1. a self-signed certificate for localhost and 127.0.0.1 in e2e/.run/ (ignored);
// 2. a clean packly_e2e: exactly that database is dropped and recreated, then
//    upgraded to head (packly/scripts/e2e_server.py; no other database is
//    touched). It refuses, changing nothing, while any other session is
//    connected to packly_e2e (for example a backend left running). This
//    replaces the downgrade-based reset of design 14.7, which the Phase 1
//    migration and the append-only audit trail refuse once data exists;
// 3. an empty OTP outbox and backend log.
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const run = path.join(here, ".run");
const backend = path.resolve(here, "../../packly");
fs.mkdirSync(run, { recursive: true });

const cert = path.join(run, "cert.pem");
const key = path.join(run, "key.pem");
if (!fs.existsSync(cert) || !fs.existsSync(key)) {
  execFileSync(
    "openssl",
    [
      "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "30",
      "-keyout", key, "-out", cert,
      "-subj", "/CN=localhost",
      "-addext", "subjectAltName=DNS:localhost,IP:127.0.0.1",
    ],
    { stdio: ["ignore", "ignore", "inherit"], env: { ...process.env, MSYS_NO_PATHCONV: "1" } },
  );
  console.log("e2e: self-signed certificate created");
}

try {
  execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "prepare"], { cwd: backend, stdio: "inherit" });
} catch (error) {
  // e2e_server already said why (for example, another session is connected);
  // stop here, before Playwright starts, with its exit status.
  process.exit(typeof error.status === "number" ? error.status : 1);
}

fs.rmSync(path.join(run, "outbox"), { recursive: true, force: true });
fs.mkdirSync(path.join(run, "outbox"));
fs.writeFileSync(path.join(run, "backend.log"), "");
console.log("e2e: packly_e2e recreated at head; outbox and log cleared");

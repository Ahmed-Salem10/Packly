// Prepares one end-to-end run (design 14.7):
// 1. a self-signed certificate for localhost and 127.0.0.1 in e2e/.run/ (ignored);
// 2. packly_e2e migrated down and up (the only reset ever done; no other
//    database is touched: see packly/scripts/e2e_server.py);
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

execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "prepare"], { cwd: backend, stdio: "inherit" });
execFileSync("uv", ["run", "python", "scripts/e2e_server.py", "reset"], { cwd: backend, stdio: ["ignore", "ignore", "inherit"] });

fs.rmSync(path.join(run, "outbox"), { recursive: true, force: true });
fs.mkdirSync(path.join(run, "outbox"));
fs.writeFileSync(path.join(run, "backend.log"), "");
console.log("e2e: packly_e2e reset; outbox and log cleared");

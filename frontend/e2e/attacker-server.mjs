// A blank HTTPS page standing in for an attacker's site (design 12.2):
// port 5444 on https://localhost (same site, different origin) and port
// 5445 on https://127.0.0.1 (a different site). Tests drive it with
// page.evaluate; it serves the same empty document for every path.
import fs from "node:fs";
import https from "node:https";
import path from "node:path";
import { fileURLToPath } from "node:url";

const [port, host] = process.argv.slice(2);
const run = path.join(path.dirname(fileURLToPath(import.meta.url)), ".run");
const page = "<!doctype html><html><head><meta charset=utf-8><title>other site</title></head><body>other site</body></html>";
https
  .createServer(
    { cert: fs.readFileSync(path.join(run, "cert.pem")), key: fs.readFileSync(path.join(run, "key.pem")) },
    (req, res) => {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end(page);
    },
  )
  .listen(Number(port), host);

// Fails when src/api/schema.d.ts differs from types generated from the
// committed backend schema (packly/openapi.json). Run: npm run api:check
import fs from "node:fs";

const committed = fs.readFileSync("src/api/schema.d.ts", "utf8");
const fresh = fs.readFileSync(".api-check.d.ts", "utf8");
fs.rmSync(".api-check.d.ts");
if (committed !== fresh) {
  console.error("src/api/schema.d.ts is out of date: run `npm run api:types`.");
  process.exit(1);
}
console.log("API types match packly/openapi.json.");

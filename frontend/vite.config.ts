/// <reference types="vitest/config" />
import fs from "node:fs";
import path from "node:path";
import { promisify } from "node:util";
import { brotliCompress, gzip } from "node:zlib";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vite";

// The API is reached same-origin through this proxy: the refresh cookie is
// `SameSite=Strict` and `__Host-` (design 6.1), and the API has no CORS.
// PACKLY_API_URL: where the backend listens (default: local uvicorn).
// PACKLY_HTTPS_CERT / PACKLY_HTTPS_KEY: optional certificate for HTTPS
// (the end-to-end launcher generates a self-signed one in e2e/.run/).
const apiTarget = process.env.PACKLY_API_URL ?? "http://127.0.0.1:8000";
const certFile = process.env.PACKLY_HTTPS_CERT;
const keyFile = process.env.PACKLY_HTTPS_KEY;
const https =
  certFile && keyFile
    ? { cert: fs.readFileSync(certFile), key: fs.readFileSync(keyFile) }
    : undefined;
const port = Number(process.env.PACKLY_WEB_PORT ?? 5173);

/** Scripts and styles, compressed next to themselves for Caddy (`precompressed`). */
function precompress(): Plugin {
  return {
    name: "packly-precompress",
    apply: "build",
    async writeBundle({ dir }, bundle) {
      if (!dir) return;
      const files = Object.keys(bundle).filter((name) => /^assets\/.+\.(js|css)$/.test(name));
      await Promise.all(files.map(async (name) => {
        const file = path.join(dir, name);
        const content = await fs.promises.readFile(file);
        const [br, gz] = await Promise.all([promisify(brotliCompress)(content), promisify(gzip)(content, { level: 9 })]);
        await Promise.all([fs.promises.writeFile(`${file}.br`, br), fs.promises.writeFile(`${file}.gz`, gz)]);
      }));
    },
  };
}

export default defineConfig({
  plugins: [react(), tailwindcss(), precompress()],
  server: {
    port,
    strictPort: true,
    host: "localhost",
    ...(https ? { https } : {}),
    proxy: {
      // changeOrigin stays false: the backend must see the browser's Origin
      // and Host unchanged for AuthCsrfMiddleware.
      "/v1": { target: apiTarget, changeOrigin: false, xfwd: true },
    },
  },
  // The licences of every bundled package, served with the app.
  build: { license: { fileName: "licenses.md" } },
  preview: { port, strictPort: true, host: "localhost", ...(https ? { https } : {}) },
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    // Only the design tokens file, read as text by src/test/contrast.test.ts.
    css: { include: [/src\/styles\.css/] },
  },
});

// Phase 7.1B: the production CSP allows inline <style> elements only with
// this response's nonce (style-src 'self' 'nonce-<uuid>'). Caddy writes the
// nonce into index.html (deploy/caddy/Caddyfile, templates) and into the
// policy. Libraries that inject <style> at run time (react-style-singleton,
// used by Radix dialogs and menus to lock scrolling) read the conventional
// global __webpack_nonce__. Under the Vite dev server the meta tag holds the
// unprocessed template text and no policy applies, so nothing is set.
const NONCE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function styleNonce(doc: Document = document): string | null {
  const value = doc.querySelector<HTMLMetaElement>('meta[name="packly-style-nonce"]')?.content;
  return value && NONCE.test(value) ? value : null;
}

const nonce = styleNonce();
if (nonce) {
  (globalThis as { __webpack_nonce__?: string }).__webpack_nonce__ = nonce;
}

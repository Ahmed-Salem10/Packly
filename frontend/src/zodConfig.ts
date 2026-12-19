import { z } from "zod";

// Phase 7.1B: the production CSP forbids eval (script-src 'self'). Zod 4
// otherwise probes for it with `Function("")` on first parse; the probe's
// exception is caught, but the browser still reports a CSP violation. Jitless
// mode skips the probe and the compiled fast path (same results). Imported
// first in main.tsx, before any schema is parsed.
z.config({ jitless: true });

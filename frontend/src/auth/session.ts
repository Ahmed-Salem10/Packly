/**
 * Browser session: access token in memory, refresh coordination and
 * cross-tab signals. Authoritative contract: Step 2.1 design, section 8.
 *
 * - The access token lives only in this module's memory (never web storage,
 *   never a readable cookie). Each tab gets its own from its own refresh.
 * - The refresh token is an HttpOnly cookie this code never reads or writes;
 *   whether a session exists is learned only by calling refresh.
 * - Refreshes are coordinated with the Web Lock `packly-auth-refresh` when
 *   available, otherwise with a best-effort fallback. Correctness never
 *   depends on the lock: the server replays a racing retry (design 7.3) and
 *   answers a late duplicate 409 refresh_superseded (7.5), which is retried
 *   with whatever cookie the browser holds by then, never a sign-out.
 * - Cross-tab signals carry only `{type, at}`.
 */

export type RefreshResult =
  | { kind: "ok" }
  | { kind: "signed_out" }
  | { kind: "transient" }
  | { kind: "bug" };

export type SignalType = "signed_out" | "refresh_started" | "refresh_finished";
export interface Signal {
  type: SignalType;
  at: number;
}

interface LockManagerLike {
  request<T>(
    name: string,
    options: { mode: "exclusive"; signal: AbortSignal },
    callback: () => Promise<T>,
  ): Promise<T>;
}

interface ChannelLike {
  postMessage(message: unknown): void;
  addEventListener(type: "message", listener: (event: MessageEvent) => void): void;
}

export interface SessionDeps {
  fetch: typeof fetch;
  locks: LockManagerLike | undefined;
  channel: ChannelLike | undefined;
  storage: Pick<Storage, "setItem"> | undefined;
  onStorage: ((listener: (key: string | null, value: string | null) => void) => void) | undefined;
  now: () => number;
  sleep: (ms: number) => Promise<void>;
  random: () => number;
}

export const LOCK_NAME = "packly-auth-refresh";
export const CHANNEL_NAME = "packly-auth";
export const STORAGE_SIGNAL_KEY = "packly-auth-signal";
export const CSRF_HEADER = "X-Packly-CSRF";
const LOCK_WAIT_MS = 30_000;
const EXPIRY_MARGIN_MS = 30_000;
const TRANSIENT_RETRY_MS = 2_000;
const FALLBACK_WAIT_MS = 5_000;
const FALLBACK_JITTER_MS = 300;
/** Retries after 409 refresh_superseded (design 7.5); then transient. */
export const SUPERSEDED_RETRIES = 2;
const SUPERSEDED_RETRY_MS = 250;

/** Every API request: explicit CORS mode so the browser always sends Origin (design 6.5). */
export const REQUEST_DEFAULTS: RequestInit = {
  mode: "cors",
  credentials: "same-origin",
  cache: "no-store",
};

export function browserDeps(): SessionDeps {
  const hasWindow = typeof window !== "undefined";
  const channel =
    hasWindow && "BroadcastChannel" in window ? new BroadcastChannel(CHANNEL_NAME) : undefined;
  let storage: Storage | undefined;
  try {
    storage = hasWindow ? window.localStorage : undefined;
  } catch {
    storage = undefined; // storage disabled: signals then go through BroadcastChannel only
  }
  const locks =
    typeof navigator !== "undefined" && "locks" in navigator
      ? (navigator.locks as unknown as LockManagerLike)
      : undefined;
  return {
    fetch: (...args) => window.fetch(...args),
    locks,
    channel,
    storage,
    onStorage: hasWindow
      ? (listener) => {
          window.addEventListener("storage", (event) => {
            listener(event.key, event.newValue);
          });
        }
      : undefined,
    now: () => Date.now(),
    sleep: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
    random: () => Math.random(),
  };
}

export class Session {
  private accessToken: string | null = null;
  private expiresAt = 0;
  private refreshPromise: Promise<RefreshResult> | null = null;
  private otherRefreshStartedAt = 0;
  private otherRefreshFinished: (() => void) | null = null;
  private readonly signedOutListeners = new Set<() => void>();

  constructor(private readonly deps: SessionDeps) {
    deps.channel?.addEventListener("message", (event) => {
      this.receive(event.data);
    });
    // storage events are the fallback when BroadcastChannel is missing.
    if (!deps.channel) {
      deps.onStorage?.((key, value) => {
        if (key !== STORAGE_SIGNAL_KEY || value === null) return;
        try {
          this.receive(JSON.parse(value));
        } catch {
          /* not ours */
        }
      });
    }
  }

  // ───────────── state ─────────────
  get token(): string | null {
    return this.accessToken;
  }

  get hasFreshToken(): boolean {
    return this.accessToken !== null && this.expiresAt - this.deps.now() > EXPIRY_MARGIN_MS;
  }

  /** Called with the body of a successful verify, register or refresh. */
  accept(body: { access_token: string; expires_in: number }): void {
    this.accessToken = body.access_token;
    this.expiresAt = this.deps.now() + body.expires_in * 1000;
  }

  onSignedOut(listener: () => void): () => void {
    this.signedOutListeners.add(listener);
    return () => this.signedOutListeners.delete(listener);
  }

  // ───────────── refresh (design 8.2) ─────────────
  refreshAccessToken(): Promise<RefreshResult> {
    if (this.refreshPromise) return this.refreshPromise; // join this tab's refresh
    this.refreshPromise = this.refreshWithOneRetry().finally(() => {
      this.refreshPromise = null;
    });
    return this.refreshPromise;
  }

  private async refreshWithOneRetry(): Promise<RefreshResult> {
    const first = await this.coordinated(() => this.refreshPastSuperseded());
    if (first.kind !== "transient" || !first.network) return strip(first);
    // A lost response: the server may have rotated. One retry inside the
    // 30 s recovery window is answered with the same successor (7.3).
    await this.deps.sleep(TRANSIENT_RETRY_MS);
    return strip(await this.coordinated(() => this.refreshPastSuperseded()));
  }

  /**
   * One refresh plus at most SUPERSEDED_RETRIES more while the server says
   * this cookie was already rotated past (7.5). Each attempt is a new request,
   * so it carries the cookie the browser holds at that moment (another tab's
   * response may have set a newer one); this code never sees the cookie.
   */
  private async refreshPastSuperseded(): Promise<InternalResult> {
    for (let attempt = 0; ; attempt++) {
      const result = await this.doRefresh();
      if (result.kind !== "superseded") return result;
      if (attempt >= SUPERSEDED_RETRIES) return { kind: "transient", network: false };
      await this.deps.sleep(SUPERSEDED_RETRY_MS);
    }
  }

  private async coordinated(fn: () => Promise<InternalResult>): Promise<InternalResult> {
    try {
      return await this.coordinate(fn);
    } catch {
      return { kind: "transient", network: false }; // lock wait timed out
    }
  }

  private async doRefresh(): Promise<InternalResult> {
    let response: Response;
    try {
      // Never aborted once sent (design 7.3).
      response = await this.deps.fetch("/v1/auth/refresh", {
        ...REQUEST_DEFAULTS,
        method: "POST",
        headers: { [CSRF_HEADER]: "1" },
      });
    } catch {
      return { kind: "transient", network: true };
    }
    if (response.status === 200) {
      try {
        this.accept((await response.json()) as { access_token: string; expires_in: number });
      } catch {
        return { kind: "transient", network: true };
      }
      return { kind: "ok" };
    }
    if (response.status === 401) {
      this.clear();
      this.signal("signed_out");
      this.notifySignedOut();
      return { kind: "signed_out" };
    }
    if (response.status === 403) return { kind: "bug" }; // csrf_rejected
    if (response.status === 409 && (await errorCode(response)) === "refresh_superseded") {
      return { kind: "superseded" };
    }
    return { kind: "transient", network: false }; // 429, 5xx: never a sign-out
  }

  // ───────────── coordination (design 8.4) ─────────────
  private coordinate<T>(fn: () => Promise<T>): Promise<T> {
    const { locks } = this.deps;
    if (locks) {
      return locks.request(
        LOCK_NAME,
        { mode: "exclusive", signal: AbortSignal.timeout(LOCK_WAIT_MS) },
        fn,
      );
    }
    return this.fallback(fn);
  }

  private async fallback<T>(fn: () => Promise<T>): Promise<T> {
    if (this.deps.now() - this.otherRefreshStartedAt < FALLBACK_WAIT_MS) {
      await Promise.race([
        new Promise<void>((resolve) => {
          this.otherRefreshFinished = resolve;
        }),
        this.deps.sleep(FALLBACK_WAIT_MS),
      ]);
      this.otherRefreshFinished = null;
      await this.deps.sleep(Math.floor(this.deps.random() * FALLBACK_JITTER_MS));
    }
    this.signal("refresh_started");
    try {
      return await fn(); // always this tab's own refresh, never another tab's result
    } finally {
      this.signal("refresh_finished");
    }
  }

  // ───────────── requests with a token (design 8.3) ─────────────
  /**
   * Send an authenticated request. Returns the response, or a RefreshResult
   * when no valid token could be obtained.
   */
  async authorized(
    send: (token: string) => Promise<Response>,
  ): Promise<Response | Exclude<RefreshResult, { kind: "ok" }>> {
    if (!this.hasFreshToken) {
      const result = await this.refreshAccessToken();
      if (result.kind !== "ok") return result;
    }
    const used = this.accessToken;
    if (used === null) return { kind: "signed_out" };
    const response = await send(used);
    if (response.status !== 401) return response;
    if (this.accessToken !== null && this.accessToken !== used) {
      return send(this.accessToken); // this tab refreshed meanwhile: one retry
    }
    const result = await this.refreshAccessToken();
    if (result.kind !== "ok") return result;
    if (this.accessToken === null) return { kind: "signed_out" };
    return send(this.accessToken); // exactly one retry
  }

  // ───────────── sign-out ─────────────
  /** Revoke this browser's session. Resolves false if the server was unreachable. */
  async logout(): Promise<boolean> {
    const done = await this.coordinate(async () => {
      try {
        const response = await this.deps.fetch("/v1/auth/logout", {
          ...REQUEST_DEFAULTS,
          method: "POST",
          headers: { [CSRF_HEADER]: "1" },
        });
        return response.status === 204;
      } catch {
        return false;
      }
    });
    if (!done) return false;
    this.clear();
    this.signal("signed_out");
    this.notifySignedOut();
    return true;
  }

  /** Revoke every session of the user (D15). */
  async logoutAll(): Promise<boolean> {
    const response = await this.authorized((token) =>
      this.deps.fetch("/v1/auth/logout-all", {
        ...REQUEST_DEFAULTS,
        method: "POST",
        headers: { [CSRF_HEADER]: "1", Authorization: `Bearer ${token}` },
      }),
    );
    if (!(response instanceof Response) || response.status !== 204) return false;
    this.clear();
    this.signal("signed_out");
    this.notifySignedOut();
    return true;
  }

  // ───────────── signals ─────────────
  private signal(type: SignalType): void {
    const message: Signal = { type, at: this.deps.now() };
    if (this.deps.channel) {
      this.deps.channel.postMessage(message);
      return;
    }
    try {
      // A nonce is not needed: `at` changes, so the storage event fires.
      this.deps.storage?.setItem(STORAGE_SIGNAL_KEY, JSON.stringify(message));
    } catch {
      /* storage unavailable: other tabs learn at their next request */
    }
  }

  private receive(data: unknown): void {
    if (!isSignal(data)) return;
    switch (data.type) {
      case "signed_out":
        this.clear();
        this.notifySignedOut();
        break;
      case "refresh_started":
        this.otherRefreshStartedAt = this.deps.now();
        break;
      case "refresh_finished":
        this.otherRefreshFinished?.();
        break;
    }
  }

  private clear(): void {
    this.accessToken = null;
    this.expiresAt = 0;
  }

  private notifySignedOut(): void {
    for (const listener of this.signedOutListeners) listener();
  }
}

type InternalResult =
  | { kind: "ok" }
  | { kind: "signed_out" }
  | { kind: "bug" }
  | { kind: "transient"; network: boolean }
  | { kind: "superseded" };

function strip(result: InternalResult): RefreshResult {
  return result.kind === "transient" || result.kind === "superseded"
    ? { kind: "transient" }
    : result;
}

async function errorCode(response: Response): Promise<string | null> {
  try {
    const body = (await response.json()) as { code?: unknown };
    return typeof body.code === "string" ? body.code : null;
  } catch {
    return null; // not JSON: an ordinary transient answer
  }
}

function isSignal(value: unknown): value is Signal {
  if (typeof value !== "object" || value === null) return false;
  const { type, at } = value as Record<string, unknown>;
  return (
    (type === "signed_out" || type === "refresh_started" || type === "refresh_finished") &&
    typeof at === "number" &&
    Object.keys(value).length === 2
  );
}

export const session = new Session(browserDeps());

import { describe, expect, it, vi } from "vitest";
import type { SessionDeps, Signal } from "./session";
import { LOCK_NAME, Session, STORAGE_SIGNAL_KEY } from "./session";

function json(status: number, body: unknown = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

const OK = () => json(200, { access_token: "tok-1", token_type: "bearer", expires_in: 900 });

interface Harness {
  session: Session;
  deps: SessionDeps;
  fetch: ReturnType<typeof vi.fn>;
  posted: Signal[];
  stored: string[];
  deliver: (data: unknown) => void;
  sleeps: number[];
}

function harness(
  responses: (() => Response | Promise<Response>)[],
  opts: { locks?: boolean; channel?: boolean } = {},
): Harness {
  const queue = [...responses];
  const fetchMock = vi.fn<typeof fetch>(() => {
    const next = queue.shift();
    if (!next) throw new Error("unexpected fetch");
    return Promise.resolve(next());
  });
  const posted: Signal[] = [];
  const stored: string[] = [];
  const sleeps: number[] = [];
  let listener: ((event: MessageEvent) => void) | null = null;
  let storageListener: ((key: string | null, value: string | null) => void) | null = null;
  let now = 1_000_000;
  const deps: SessionDeps = {
    fetch: fetchMock,
    locks:
      opts.locks === false
        ? undefined
        : {
            request: vi.fn((_name: string, _o: unknown, cb: () => Promise<unknown>) => cb()) as never,
          },
    channel:
      opts.channel === false
        ? undefined
        : {
            postMessage: (m: unknown) => posted.push(m as Signal),
            addEventListener: (_t, l) => {
              listener = l;
            },
          },
    storage: { setItem: (_k: string, v: string) => void stored.push(v) },
    onStorage: (l) => {
      storageListener = l;
    },
    now: () => now,
    sleep: (ms) => {
      sleeps.push(ms);
      now += ms;
      return Promise.resolve();
    },
    random: () => 0.5,
  };
  return {
    session: new Session(deps),
    deps,
    fetch: fetchMock,
    posted,
    stored,
    sleeps,
    deliver: (data) => {
      if (listener) listener(new MessageEvent("message", { data }));
      else storageListener?.(STORAGE_SIGNAL_KEY, JSON.stringify(data));
    },
  };
}

describe("refresh", () => {
  it("sends a cookie-only POST with the CSRF header and explicit cors mode", async () => {
    const h = harness([OK]);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "ok" });
    const [url, init] = h.fetch.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/v1/auth/refresh");
    expect(init).toMatchObject({ method: "POST", mode: "cors", credentials: "same-origin", cache: "no-store" });
    expect(init.headers).toEqual({ "X-Packly-CSRF": "1" });
    expect(init.body).toBeUndefined();
    expect(init.signal).toBeUndefined(); // never aborted once sent
    expect(h.session.token).toBe("tok-1");
  });

  it("joins a refresh already running in this tab (single flight)", async () => {
    let release!: (r: Response) => void;
    const h = harness([() => new Promise<Response>((r) => (release = r))]);
    const a = h.session.refreshAccessToken();
    const b = h.session.refreshAccessToken();
    expect(a).toBe(b);
    release(OK());
    await a;
    expect(h.fetch).toHaveBeenCalledTimes(1);
  });

  it("runs inside the Web Lock packly-auth-refresh when available", async () => {
    const h = harness([OK]);
    await h.session.refreshAccessToken();
    // eslint-disable-next-line @typescript-eslint/unbound-method -- a vi.fn mock, inspected only
    const request = h.deps.locks?.request as unknown as ReturnType<typeof vi.fn>;
    expect(request).toHaveBeenCalledTimes(1);
    const [name, options] = request.mock.calls[0] as [string, { mode: string; signal: AbortSignal }];
    expect(name).toBe(LOCK_NAME);
    expect(options.mode).toBe("exclusive");
    expect(options.signal).toBeInstanceOf(AbortSignal);
  });

  it("401 clears the token and signals signed_out to other tabs", async () => {
    const h = harness([OK, () => json(401, { code: "unauthorized" })]);
    await h.session.refreshAccessToken();
    const seen = vi.fn();
    h.session.onSignedOut(seen);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "signed_out" });
    expect(h.session.token).toBeNull();
    expect(seen).toHaveBeenCalledOnce();
    expect(h.posted).toEqual([{ type: "signed_out", at: expect.any(Number) as number }]);
  });

  it("403 is a bug, not a sign-out", async () => {
    const h = harness([() => json(403, { code: "csrf_rejected" })]);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "bug" });
    expect(h.posted).toEqual([]);
  });

  it.each([429, 500, 503])("%i is transient and never signs out", async (status) => {
    const h = harness([() => json(status)]);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "transient" });
    expect(h.posted).toEqual([]);
    expect(h.fetch).toHaveBeenCalledTimes(1); // no automatic retry for server answers
  });

  it("a lost response is retried exactly once, after 2 s", async () => {
    const h = harness([
      () => Promise.reject(new TypeError("network")),
      OK,
    ]);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "ok" });
    expect(h.sleeps).toEqual([2000]);
    expect(h.fetch).toHaveBeenCalledTimes(2);
  });

  it("a second lost response stays transient (user kept signed in)", async () => {
    const lost = () => Promise.reject(new TypeError("network"));
    const h = harness([lost, lost]);
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "transient" });
    expect(h.fetch).toHaveBeenCalledTimes(2);
    expect(h.posted).toEqual([]);
  });

  it("a lock wait that times out is transient", async () => {
    const h = harness([]);
    (h.deps.locks as unknown as { request: unknown }).request = () => Promise.reject(new DOMException("t", "TimeoutError"));
    expect(await h.session.refreshAccessToken()).toEqual({ kind: "transient" });
    expect(h.fetch).not.toHaveBeenCalled();
  });
});

describe("fallback without Web Locks", () => {
  it("announces refresh_started and refresh_finished around its own refresh", async () => {
    const h = harness([OK], { locks: false });
    await h.session.refreshAccessToken();
    expect(h.posted.map((s) => s.type)).toEqual(["refresh_started", "refresh_finished"]);
  });

  it("waits for another tab's refresh, then still performs its own", async () => {
    const h = harness([OK], { locks: false });
    h.deliver({ type: "refresh_started", at: 1 });
    await h.session.refreshAccessToken();
    // waited (up to 5 s) plus jitter, then refreshed itself
    expect(h.sleeps).toContain(5000);
    expect(h.sleeps).toContain(150);
    expect(h.fetch).toHaveBeenCalledOnce();
  });

  it("uses storage events when BroadcastChannel is missing; values are signals, never tokens", async () => {
    const h = harness([OK, () => json(401)], { locks: false, channel: false });
    await h.session.refreshAccessToken();
    await h.session.refreshAccessToken();
    expect(h.stored.length).toBeGreaterThan(0);
    for (const raw of h.stored) {
      const value = JSON.parse(raw) as Record<string, unknown>;
      expect(Object.keys(value).sort()).toEqual(["at", "type"]);
      expect(raw).not.toContain("tok-1");
    }
  });
});

describe("signals from other tabs", () => {
  it("signed_out clears this tab's token", async () => {
    const h = harness([OK]);
    await h.session.refreshAccessToken();
    const seen = vi.fn();
    h.session.onSignedOut(seen);
    h.deliver({ type: "signed_out", at: 5 });
    expect(h.session.token).toBeNull();
    expect(seen).toHaveBeenCalledOnce();
  });

  it("ignores messages that are not exactly {type, at}", async () => {
    const h = harness([OK]);
    await h.session.refreshAccessToken();
    h.deliver({ type: "signed_out", at: 5, token: "x" });
    h.deliver({ type: "signed_out" });
    h.deliver("signed_out");
    expect(h.session.token).toBe("tok-1");
  });
});

describe("authorized requests (design 8.3)", () => {
  it("refreshes first when there is no token", async () => {
    const h = harness([OK, () => json(200, { ok: true })]);
    const send = vi.fn((token: string) => h.deps.fetch("/v1/me", { headers: { Authorization: token } }));
    const res = await h.session.authorized(send);
    expect(res).toBeInstanceOf(Response);
    expect(send).toHaveBeenCalledWith("tok-1");
  });

  it("on 401 refreshes once and retries exactly once", async () => {
    const h = harness([
      OK,
      () => json(401),
      () => json(200, { access_token: "tok-2", expires_in: 900 }),
      () => json(200, {}),
    ]);
    const tokens: string[] = [];
    const res = await h.session.authorized((t) => {
      tokens.push(t);
      return h.deps.fetch("/v1/me");
    });
    expect((res as Response).status).toBe(200);
    expect(tokens).toEqual(["tok-1", "tok-2"]);
  });

  it("returns signed_out without a retry when the refresh says so", async () => {
    const h = harness([OK, () => json(401), () => json(401)]);
    const send = vi.fn(() => h.deps.fetch("/v1/me"));
    expect(await h.session.authorized(send)).toEqual({ kind: "signed_out" });
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("a 503 from the API is returned as-is, never a sign-out", async () => {
    const h = harness([OK, () => json(503, { code: "service_unavailable" })]);
    const res = await h.session.authorized(() => h.deps.fetch("/v1/me"));
    expect((res as Response).status).toBe(503);
    expect(h.posted).toEqual([]);
  });
});

describe("logout", () => {
  it("posts logout with the CSRF header, clears the token and signals", async () => {
    const h = harness([OK, () => new Response(null, { status: 204 })]);
    await h.session.refreshAccessToken();
    expect(await h.session.logout()).toBe(true);
    const [url, init] = h.fetch.mock.calls[1] as [string, RequestInit];
    expect(url).toBe("/v1/auth/logout");
    expect(init.headers).toEqual({ "X-Packly-CSRF": "1" });
    expect(h.session.token).toBeNull();
    expect(h.posted.at(-1)?.type).toBe("signed_out");
  });

  it("keeps the session when the server is unreachable", async () => {
    const h = harness([OK, () => Promise.reject(new TypeError("network"))]);
    await h.session.refreshAccessToken();
    expect(await h.session.logout()).toBe(false);
    expect(h.session.token).toBe("tok-1");
  });
});

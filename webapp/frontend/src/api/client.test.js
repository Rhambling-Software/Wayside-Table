/**
 * Tests for the shared API client (#103).
 *
 * Covers the four behaviours the client exists to provide: the `{detail}` error
 * contract, session-expiry handling, abort, and dedup/caching.
 */

import {
  ApiError,
  apiRequest,
  clearApiCache,
  onApiWrite,
  request,
  requestList,
  setUnauthorizedHandler,
} from "./client.js";

/** Build a Response-alike good enough for the client's use of it. */
function jsonResponse(body, { status = 200, headers = {} } = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    blob: async () => new Blob([JSON.stringify(body)]),
    headers: { get: (name) => headers[name] ?? null },
  };
}

/** A fetch mock that resolves after `ms`, so we can interleave/abort. Like fetch, it rejects if aborted first. */
function deferredFetch(body, ms) {
  return (url, init) =>
    new Promise((resolve, reject) => {
      setTimeout(() => resolve(jsonResponse(body)), ms);
      init?.signal?.addEventListener("abort", () =>
        reject(Object.assign(new Error("aborted"), { name: "AbortError" })),
      );
    });
}

beforeEach(() => {
  clearApiCache();
  setUnauthorizedHandler(null);
  vi.useRealTimers();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("error contract", () => {
  it("throws the backend's detail message", async () => {
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse({ detail: "Campaign not found" }, { status: 404 }),
    );

    await expect(request("/api/campaigns/x")).rejects.toThrow("Campaign not found");
  });

  it("exposes the status on ApiError", async () => {
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse({ detail: "Nope" }, { status: 403 }),
    );

    const err = await request("/api/x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(403);
  });

  it("falls back to errorMessage when the body has no detail", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}, { status: 500 }));

    await expect(request("/api/x", { errorMessage: "Export failed" })).rejects.toThrow(
      "Export failed",
    );
  });

  it("puts a sentence on a dropped connection and a bare 500, never the raw text", async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError("Failed to fetch"));
    const lost = await request("/api/x").catch((e) => e);
    expect(lost.message).toMatch(/^Wayside Table didn’t answer/);
    expect(lost.status).toBeUndefined();

    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ detail: "Internal server error" }, { status: 500 }));
    await expect(request("/api/y")).rejects.toThrow("Wayside Table couldn’t do that. Try again.");
  });

  it("returns null for 204 rather than trying to parse a body", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse(null, { status: 204 }));

    await expect(request("/api/x", { method: "DELETE" })).resolves.toBeNull();
  });
});

describe("session expiry (401)", () => {
  it("fires the unauthorized handler on an authenticated 401", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse({ detail: "Not authenticated" }, { status: 401 }),
    );

    await expect(request("/api/campaigns")).rejects.toThrow("Not authenticated");
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("does NOT fire for handleUnauthorized:false (the /api/me probe)", async () => {
    // A 401 from /api/me just means nobody is logged in. Firing the handler
    // here would redirect-loop every anonymous visitor.
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}, { status: 401 }));

    await expect(
      request("/api/me", { handleUnauthorized: false, cache: false }),
    ).rejects.toThrow();
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("does NOT fire for unauthenticated public endpoints", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}, { status: 401 }));

    await expect(request("/public/analytics/tok", { auth: false })).rejects.toThrow();
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("omits credentials for auth:false and sends them otherwise", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}));

    await request("/public/analytics/tok", { auth: false });
    expect(global.fetch.mock.calls[0][1].credentials).toBeUndefined();

    await request("/api/campaigns");
    expect(global.fetch.mock.calls[1][1].credentials).toBe("include");
  });

  it("unsubscribes the handler when the registration is disposed", async () => {
    const onUnauthorized = vi.fn();
    const dispose = setUnauthorizedHandler(onUnauthorized);
    dispose();
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}, { status: 401 }));

    await expect(request("/api/campaigns")).rejects.toThrow();
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});

describe("abort", () => {
  it("rejects with AbortError and never resolves stale data", async () => {
    global.fetch = vi.fn(deferredFetch({ name: "stale" }, 50));
    const controller = new AbortController();

    const pending = request("/api/slow", { signal: controller.signal });
    controller.abort();

    const err = await pending.catch((e) => e);
    expect(err.name).toBe("AbortError");
  });

  it("rejects immediately if the signal is already aborted", async () => {
    global.fetch = vi.fn(deferredFetch({}, 50));
    const controller = new AbortController();
    controller.abort();

    const err = await request("/api/x", { signal: controller.signal }).catch((e) => e);
    expect(err.name).toBe("AbortError");
  });

  it("a stale route's abort does not clobber the newer route's data", async () => {
    // The bug this guards: fast navigation lets a slow earlier response resolve
    // after a newer one and overwrite fresh state.
    global.fetch = vi
      .fn()
      .mockImplementationOnce(deferredFetch({ route: "old" }, 50))
      .mockImplementationOnce(deferredFetch({ route: "new" }, 5));

    const oldController = new AbortController();
    const oldReq = request("/api/old", { signal: oldController.signal, cache: false });
    const newReq = request("/api/new", { cache: false });

    oldController.abort(); // navigating away

    expect((await oldReq.catch((e) => e)).name).toBe("AbortError");
    await expect(newReq).resolves.toEqual({ route: "new" });
  });

  it("one subscriber aborting does not break another sharing the request", async () => {
    // Both callers dedup onto one fetch; A leaving must not fail B.
    global.fetch = vi.fn(deferredFetch({ v: 1 }, 20));
    const controller = new AbortController();

    const a = apiRequest("/api/shared", { signal: controller.signal });
    const b = apiRequest("/api/shared");

    controller.abort();

    expect(global.fetch.mock.calls[0][1].signal.aborted).toBe(false);
    expect((await a.catch((e) => e)).name).toBe("AbortError");
    await expect(b).resolves.toEqual({ v: 1 });
    expect(global.fetch).toHaveBeenCalledTimes(1);
  });
});

describe("dedup and caching", () => {
  it("dedups concurrent identical GETs into one request", async () => {
    global.fetch = vi.fn(deferredFetch({ v: 1 }, 10));

    const [a, b, c] = await Promise.all([
      request("/api/campaigns/1/next-session"),
      request("/api/campaigns/1/next-session"),
      request("/api/campaigns/1/next-session"),
    ]);

    expect(global.fetch).toHaveBeenCalledTimes(1);
    expect(a).toEqual({ v: 1 });
    expect(b).toEqual({ v: 1 });
    expect(c).toEqual({ v: 1 });
  });

  it("serves a repeat GET from cache within the TTL", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));

    await request("/api/campaigns");
    await request("/api/campaigns");

    expect(global.fetch).toHaveBeenCalledTimes(1);
  });

  it("does not share cache between different URLs", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));

    await request("/api/campaigns/1/next-session");
    await request("/api/campaigns/2/next-session");

    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("refetches once the TTL has expired", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));

    await request("/api/campaigns", { cacheTtlMs: 1 });
    await new Promise((r) => setTimeout(r, 5));
    await request("/api/campaigns", { cacheTtlMs: 1 });

    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("never caches non-GET requests", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ ok: true }));

    await request("/api/campaigns", { method: "POST", body: "{}" });
    await request("/api/campaigns", { method: "POST", body: "{}" });

    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("a successful mutation invalidates cached GETs", async () => {
    // Otherwise: create a campaign, go back to the dashboard inside the TTL,
    // and the new campaign is missing.
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));

    await request("/api/campaigns");
    expect(global.fetch).toHaveBeenCalledTimes(1);

    await request("/api/campaigns", { method: "POST", body: "{}" });
    await request("/api/campaigns");

    expect(global.fetch).toHaveBeenCalledTimes(3);
  });

  // B11: a reader already on screen (the shell's Contents) does not read again
  // by itself, so it is told — after the cache is empty, so its read is real.
  it("announces a successful write, after the cache is cleared", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));
    await request("/api/campaigns");

    const heard = [];
    const stop = onApiWrite((write) => {
      heard.push(write);
      // Asked from inside the listener: it must go to the network.
      request("/api/campaigns");
    });
    await request("/api/campaigns/c1", { method: "PATCH", body: "{}" });
    stop();

    expect(heard).toEqual([{ method: "PATCH", path: "/api/campaigns/c1" }]);
    expect(global.fetch).toHaveBeenCalledTimes(3);
  });

  it("announces neither a read nor a failed write, and stops when asked", async () => {
    const heard = vi.fn();
    const stop = onApiWrite(heard);

    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));
    await request("/api/campaigns");
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ detail: "No" }, { status: 403 }));
    await request("/api/campaigns/c1", { method: "PATCH", body: "{}" }).catch(() => {});
    expect(heard).not.toHaveBeenCalled();

    stop();
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));
    await request("/api/campaigns/c1", { method: "PATCH", body: "{}" });
    expect(heard).not.toHaveBeenCalled();
  });

  it("does not let a broken listener fail the write", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));
    const stop = onApiWrite(() => {
      throw new Error("listener broke");
    });
    await expect(request("/api/campaigns", { method: "POST", body: "{}" })).resolves.toEqual({ v: 1 });
    stop();
  });

  describe("a read on the wire when something is saved", () => {
    /** A server whose reads wait to be let go, and answer what was true when
     *  they arrived. */
    function server() {
      const state = { name: "Old", waiting: [], reads: 0 };
      vi.stubGlobal(
        "fetch",
        vi.fn((_path, init) => {
          if (init.method !== "GET") {
            state.name = "New";
            return Promise.resolve(jsonResponse({}));
          }
          state.reads += 1;
          const body = { name: state.name };
          return new Promise((resolve, reject) => {
            state.waiting.push(() => resolve(jsonResponse(body)));
            init.signal.addEventListener("abort", () => reject(new Error("aborted")));
          });
        }),
      );
      state.letGo = () => state.waiting.splice(0).forEach((go) => go());
      return state;
    }
    const save = () => request("/api/campaigns/1", { method: "PATCH", body: "{}" });

    it("isn't joined by the read after it", async () => {
      const state = server();
      const before = request("/api/campaigns");
      await save();
      const after = request("/api/campaigns");
      state.letGo();
      expect(await before).toEqual({ name: "Old" });
      expect(await after).toEqual({ name: "New" });
    });

    it("isn't kept for the next one", async () => {
      const state = server();
      const before = request("/api/campaigns");
      await save();
      state.letGo();
      await before;
      const later = request("/api/campaigns");
      state.letGo();
      expect(await later).toEqual({ name: "New" });
    });

    it("leaves the read after it shared when its own caller goes", async () => {
      const state = server();
      const gone = new AbortController();
      const before = request("/api/campaigns", { signal: gone.signal });
      await save();
      const after = request("/api/campaigns");
      gone.abort();
      await expect(before).rejects.toThrow();
      const alongside = request("/api/campaigns");
      state.letGo();
      expect(await Promise.all([after, alongside])).toEqual([
        { name: "New" },
        { name: "New" },
      ]);
      expect(state.reads).toBe(2);
    });
  });

  it("honours cache:false", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ v: 1 }));

    await request("/api/me", { cache: false });
    await request("/api/me", { cache: false });

    expect(global.fetch).toHaveBeenCalledTimes(2);
  });

  it("does not cache a failed GET", async () => {
    global.fetch = vi
      .fn()
      .mockResolvedValueOnce(jsonResponse({ detail: "boom" }, { status: 500 }))
      .mockResolvedValueOnce(jsonResponse({ v: 1 }));

    await expect(request("/api/x")).rejects.toThrow("boom");
    await expect(request("/api/x")).resolves.toEqual({ v: 1 });
    expect(global.fetch).toHaveBeenCalledTimes(2);
  });
});

describe("requestList", () => {
  it("reads the total from X-Total-Count", async () => {
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse([{ id: 1 }], { headers: { "X-Total-Count": "42" } }),
    );

    await expect(requestList("/api/sessions")).resolves.toEqual({
      items: [{ id: 1 }],
      total: 42,
    });
  });

  it("falls back to the item count when the header is absent", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse([{ id: 1 }, { id: 2 }]));

    await expect(requestList("/api/sessions")).resolves.toEqual({
      items: [{ id: 1 }, { id: 2 }],
      total: 2,
    });
  });
});

describe("bodies", () => {
  it("sets JSON Content-Type for a normal body", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}));

    await request("/api/x", { method: "POST", body: JSON.stringify({ a: 1 }) });

    expect(global.fetch.mock.calls[0][1].headers["Content-Type"]).toBe("application/json");
  });

  it("omits Content-Type for FormData so the browser sets the boundary", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}));
    const form = new FormData();
    form.append("file", new Blob(["x"]), "x.zip");

    await request("/api/campaigns/import", { method: "POST", body: form });

    expect(global.fetch.mock.calls[0][1].headers["Content-Type"]).toBeUndefined();
  });
});

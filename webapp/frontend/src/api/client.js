/**
 * Shared API client (#103).
 *
 * Every `src/api/*` module goes through this. It replaces the `request()` /
 * `requestList()` wrappers that were copy-pasted across campaigns.js,
 * sessions.js, users.js and planning.js, and the bespoke inline fetches in
 * auth.js.
 *
 * What it adds over a bare fetch:
 *
 *  - **Session-expiry handling.** A 401 on an authenticated call fires the
 *    handler registered by AuthProvider (clear user + redirect to /login), so a
 *    session that dies mid-use no longer leaves the user on a dead page whose
 *    every request silently fails.
 *  - **Abort.** Callers pass an `AbortSignal`; effect cleanup aborts in-flight
 *    requests so a slow response from a route you already left can't resolve
 *    late and overwrite fresher state.
 *  - **In-flight dedup + a short-TTL GET cache.** N components asking for the
 *    same URL at the same time share one request.
 *
 * Error contract is unchanged: non-OK responses throw with the backend's
 * `detail` string, so callers can surface `err.message` directly. A validation
 * list becomes one sentence, or the fallback (`refusal.js`, #1681).
 */

import { noteRefusalAction } from "../ui/refusalAction.js";
import { refusalText } from "./refusal.js";

/** Default lifetime for a cached GET. Short on purpose — this is a de-duper for
 *  bursts of identical reads (e.g. one card per campaign on the dashboard), not
 *  a data layer. */
const DEFAULT_CACHE_TTL_MS = 15_000;

/** Error carrying the HTTP status alongside the backend's `detail` message. */
export class ApiError extends Error {
  constructor(message, status, body) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    // The full parsed error body (e.g. `{ detail, campaigns }` on a 409
    // sole-GM block — see DELETE /api/users/me, #117) so callers that need
    // more than the message can read it without a second request.
    this.body = body;
    // Seconds until it is worth trying again, when the server said (a 429).
    this.retryAfter = null;
  }
}

// ── Session-expiry plumbing ───────────────────────────────────────────────────
//
// A registered callback rather than an import of useAuth: this module is
// imported *by* the api modules that useAuth itself depends on, so importing
// auth state here would be circular.

let unauthorizedHandler = null;

/**
 * Register the callback fired when an authenticated request returns 401.
 * AuthProvider owns this. Returns an unsubscribe function.
 */
export function setUnauthorizedHandler(handler) {
  unauthorizedHandler = handler;
  return () => {
    if (unauthorizedHandler === handler) unauthorizedHandler = null;
  };
}

// ── Caches ────────────────────────────────────────────────────────────────────

/** key -> { value, expiresAt } — resolved GET bodies. */
const responseCache = new Map();
/** key -> { promise, controller, refs } — requests currently on the wire. */
const inFlight = new Map();

/** Drop all cached GETs. Called after any successful mutation, and exported for
 *  tests. Without this a mutation could be followed by a stale read inside the
 *  TTL window (create a campaign, navigate back, not see it).
 *
 *  Reads still on the wire are let go of too: whoever asked gets their answer,
 *  but it was asked before the change, so nobody joins it and it isn't kept. */
export function clearApiCache() {
  responseCache.clear();
  inFlight.clear();
}

// ── Writes, announced ─────────────────────────────────────────────────────────
//
// Clearing the cache makes the *next* read fresh, but a reader that is already
// on screen does not read again by itself. The shell's Contents is the case
// that matters: it lives across every page, so a campaign renamed in Settings
// or stepped down from on Members stayed wrong in the rail until something
// else made the frame ask (B11). Listeners hear about a write after it
// succeeded and after the cache was cleared, so a read they start is fresh.

/** Listeners for successful writes: `({ method, path }) => void`. */
const writeListeners = new Set();

/**
 * Be told about every successful non-GET request. Returns an unsubscribe.
 * A listener that throws is its own problem: it cannot fail the write.
 */
export function onApiWrite(listener) {
  writeListeners.add(listener);
  return () => {
    writeListeners.delete(listener);
  };
}

/**
 * Say that something a write started has now happened, for a write whose
 * effect comes later than its answer: an import answers 202 and the campaign
 * exists once the worker has read the file (#1054). Empties the cache first,
 * as a write does, so the readers it wakes read afresh.
 */
export function announceApiWrite(method, path) {
  clearApiCache();
  announceWrite(method, path);
}

function announceWrite(method, path) {
  for (const listener of writeListeners) {
    try {
      listener({ method, path });
    } catch {
      // The write has already happened; a broken listener must not undo the
      // caller's success.
    }
  }
}

function cacheKey(method, path, responseType) {
  return `${method} ${path} ${responseType}`;
}

function newAbortError() {
  // Matches what fetch() itself rejects with, so callers can keep using the
  // conventional `err.name === "AbortError"` check.
  const err = new Error("The operation was aborted.");
  err.name = "AbortError";
  return err;
}

/** Detach one caller from a shared in-flight request; abort the underlying
 *  fetch only once nobody is listening any more. */
function release(key, entry) {
  entry.refs -= 1;
  if (entry.refs <= 0) {
    if (inFlight.get(key) === entry) inFlight.delete(key);
    entry.controller.abort();
  }
}

/**
 * Give one caller a view of a shared in-flight request.
 *
 * The caller's own signal rejects *their* promise only — it must not abort the
 * shared fetch out from under other subscribers. The underlying request is
 * aborted just when the last subscriber leaves (see `release`).
 */
function subscribe(key, entry, signal) {
  if (!signal) return entry.promise;
  if (signal.aborted) {
    release(key, entry);
    return Promise.reject(newAbortError());
  }
  return new Promise((resolve, reject) => {
    const onAbort = () => {
      release(key, entry);
      reject(newAbortError());
    };
    signal.addEventListener("abort", onAbort, { once: true });
    const settle = () => signal.removeEventListener("abort", onAbort);
    entry.promise.then(
      (value) => {
        settle();
        resolve(value);
      },
      (error) => {
        settle();
        reject(error);
      },
    );
  });
}

// ── Confirming that it's you (#1148) ─────────────────────────────────────────
//
// Some changes need a code from the last 10 minutes. The server answers 403
// with `confirm: true` and the `ways` they can; whoever draws the question registers here, and a
// request that was refused is sent once more after a yes. So no page has to
// know which changes ask.

let confirmHandler = null;

/** Register what asks, given that answer. It resolves true once the person has confirmed. */
export function setConfirmHandler(handler) {
  confirmHandler = handler;
  return () => {
    if (confirmHandler === handler) confirmHandler = null;
  };
}

/** What a page says about a change whose person closed the question. */
export const NOT_CONFIRMED = "Nothing has changed, because you didn’t confirm it’s you.";

// ── Request/response plumbing ─────────────────────────────────────────────────

function buildInit({ method, body, headers, auth, signal }) {
  const isForm = typeof FormData !== "undefined" && body instanceof FormData;
  const init = { method, signal };
  if (auth) init.credentials = "include";
  init.headers = {
    // FormData sets its own Content-Type (with the multipart boundary), so we
    // must not set one for it.
    ...(isForm ? {} : { "Content-Type": "application/json" }),
    ...headers,
  };
  if (body !== undefined) init.body = body;
  return init;
}

async function parseResponse(response, responseType) {
  if (responseType === "blob") return response.blob();
  if (responseType === "none" || response.status === 204) return null;
  if (responseType === "list") {
    const items = await response.json();
    // See docs/API.md — list endpoints report the unpaginated total in a header.
    const header = response.headers.get("X-Total-Count");
    return { items, total: header == null ? items.length : Number(header) };
  }
  return response.json();
}

/** What a page that shows `error.message` says when the server gave no sentence of its own. */
export const NO_ANSWER = "Wayside Table didn’t answer. Check your connection and try again.";
export const SERVER_FAILED = "Wayside Table couldn’t do that. Try again.";

async function toError(response, fallbackMessage) {
  const body = await response.json().catch(() => ({}));
  let said = refusalText(body?.detail);
  if (said === "Internal server error") said = null;
  const message =
    said ??
    fallbackMessage ??
    (response.status >= 500 ? SERVER_FAILED : `Request failed: ${response.status}`);
  const error = new ApiError(message, response.status, body);
  if (body?.code === "addon.refused") noteRefusalAction(body);
  const wait = Number.parseInt(response.headers?.get?.("Retry-After") ?? "", 10);
  if (wait > 0) error.retryAfter = wait;
  return error;
}

/**
 * Perform an API request.
 *
 * @param {string} path Absolute path, e.g. "/api/campaigns/123".
 * @param {object} [options]
 * @param {string} [options.method="GET"]
 * @param {BodyInit} [options.body] Already-serialised (callers pass
 *   `JSON.stringify(...)`, or a FormData for uploads).
 * @param {object} [options.headers]
 * @param {AbortSignal} [options.signal]
 * @param {boolean} [options.auth=true] Send the session cookie. `false` for
 *   genuinely public endpoints (e.g. share-token analytics).
 * @param {boolean} [options.handleUnauthorized=true] Fire the session-expiry
 *   handler on 401. Set `false` where a 401 is an expected answer rather than
 *   an expired session — notably the `/api/me` probe, which returns 401 simply
 *   because nobody is logged in yet; redirecting on that would loop.
 * @param {"json"|"list"|"blob"|"none"} [options.responseType="json"]
 * @param {boolean} [options.cache] Cache/dedup this GET. Defaults to true for
 *   GETs, ignored otherwise.
 * @param {number} [options.cacheTtlMs]
 * @param {string} [options.errorMessage] Fallback when the body has no `detail`.
 * @returns {Promise<any>}
 */
export async function apiRequest(path, options = {}) {
  const {
    method = "GET",
    body,
    headers,
    signal,
    auth = true,
    handleUnauthorized = true,
    responseType = "json",
    cache,
    cacheTtlMs = DEFAULT_CACHE_TTL_MS,
    errorMessage,
    askedAlready = false,
  } = options;

  const isGet = method === "GET";
  const cacheable = isGet && responseType !== "blob" && (cache ?? true);
  const key = cacheKey(method, path, responseType);

  if (cacheable) {
    const hit = responseCache.get(key);
    if (hit && hit.expiresAt > Date.now()) return hit.value;
    if (hit) responseCache.delete(key);

    const pending = inFlight.get(key);
    if (pending) {
      pending.refs += 1;
      return subscribe(key, pending, signal);
    }
  }

  const controller = new AbortController();
  const run = (async () => {
    let response;
    try {
      response = await fetch(path, buildInit({ method, body, headers, auth, signal: controller.signal }));
    } catch (e) {
      if (e?.name === "AbortError") throw e;
      // No status: callers still tell a lost connection from a refusal.
      throw new Error(NO_ANSWER, { cause: e });
    }
    if (!response.ok) {
      if (response.status === 401 && auth && handleUnauthorized) {
        unauthorizedHandler?.();
      }
      const error = await toError(response, errorMessage);
      if (response.status === 403 && error.body?.confirm && confirmHandler && !askedAlready) {
        if (await confirmHandler(error.body)) return apiRequest(path, { ...options, askedAlready: true });
        error.message = NOT_CONFIRMED;
      }
      throw error;
    }
    return parseResponse(response, responseType);
  })();

  if (!cacheable) {
    // Nothing to share, so the caller's signal is the only subscriber and
    // aborting it aborts the underlying fetch (via `release`).
    const entry = { promise: run, controller, refs: 1 };
    const value = await subscribe(key, entry, signal);
    // A successful write can invalidate any cached read, so drop the lot rather
    // than try to guess which keys a mutation touched.
    if (!isGet) {
      clearApiCache();
      announceWrite(method, path);
    }
    return value;
  }

  const entry = { promise: run, controller, refs: 1 };
  inFlight.set(key, entry);
  run.then(
    (value) => {
      if (inFlight.get(key) === entry) {
        inFlight.delete(key);
        responseCache.set(key, { value, expiresAt: Date.now() + cacheTtlMs });
      }
    },
    () => {
      if (inFlight.get(key) === entry) inFlight.delete(key);
    },
  );
  return subscribe(key, entry, signal);
}

// ── Convenience helpers ───────────────────────────────────────────────────────

/** GET/POST/... returning parsed JSON (or null for 204). */
export const request = (path, options = {}) => apiRequest(path, options);

/** GET a paginated list endpoint -> `{ items, total }` from X-Total-Count. */
export const requestList = (path, options = {}) =>
  apiRequest(path, { ...options, responseType: "list" });

/** POST a FormData upload (no Content-Type — the browser adds the boundary). */
export const requestUpload = (path, form, options = {}) =>
  apiRequest(path, { ...options, method: options.method ?? "POST", body: form });

/**
 * Why you are looking at the sign-in page (SH-032, SH-152).
 *
 * Until now nothing carried one, so a session that ran out landed on exactly
 * the page a first-time visitor lands on, with nothing said, and the last
 * thing somebody saw after deleting their account was a sign-in button. The
 * page can say either — it just has to be told which.
 *
 * **The interface is `/login?reason=…`.** The 401 handler in `useAuth` sets
 * it, which is the whole of SH-032.
 *
 * Deleting an account cannot use the query, and that is worth writing down:
 * the account is gone, so the browser is sent to `/auth/logout` for the
 * server to drop the session and clear the cookie, and the server's own
 * redirect lands on `/login` with nothing on it. So the reason is left in
 * `sessionStorage` first and picked up on the other side. One tab, one use,
 * cleared when it is read — a reason that outlived its moment would tell the
 * next visitor their account had been deleted.
 */

/** A session that ran out (SH-032). */
export const EXPIRED = "expired";
/** The goodbye after deleting your own account (SH-152). */
export const DELETED = "deleted";

const KEY = "qb:sign-in-reason";
const KNOWN = new Set([EXPIRED, DELETED]);

/** Where signing in lands anyway, so not worth carrying. */
const ALREADY_HOME = new Set(["/", "/dashboard", "/login"]);

/**
 * The sign-in page's address, carrying the page to come back to (#1760) and
 * why the visitor is there. `at` is a location: the router's or the window's.
 */
export function signInAddress(at, reason = null) {
  const params = new URLSearchParams();
  if (reason) params.set("reason", reason);
  if (!ALREADY_HOME.has(at.pathname)) params.set("next", `${at.pathname}${at.search}${at.hash}`);
  const query = params.toString();
  return query ? `/login?${query}` : "/login";
}

/** Leave a reason for the sign-in page across a real navigation. */
export function rememberSignInReason(reason) {
  try {
    sessionStorage.setItem(KEY, reason);
  } catch {
    // Private browsing can refuse storage outright. The page then says less
    // than it might, which is the harmless failure.
  }
}

/**
 * The reason to show: the query first, then anything left behind. Reading it
 * does not clear it — `clearSignInReason` does, once the page is mounted —
 * so that a double render cannot swallow it.
 */
export function peekSignInReason(fromQuery) {
  if (KNOWN.has(fromQuery)) return fromQuery;
  try {
    const stored = sessionStorage.getItem(KEY);
    return KNOWN.has(stored) ? stored : null;
  } catch {
    return null;
  }
}

export function clearSignInReason() {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // As above.
  }
}

/**
 * What a failed request may say to a person (SH-7: `CA-003`, `IS-370`).
 *
 * The server's `detail` is a sentence written for people when the *request*
 * was the problem — a 4xx: "Type the campaign's name exactly", "That file is
 * empty". It is shown then, because it is the only thing that says what to
 * change. Anything else — a 500 ("Internal server error"), a 422 whose detail
 * is a validation list, a dropped connection ("Failed to fetch"), a client's
 * own "Request failed: 502" — is never shown as it came; the caller's plain
 * sentence stands in for it.
 *
 * A 401 is not the page's to explain: the client has already sent the person
 * to sign in.
 */
export function plainError(err, fallback) {
  const status = err?.status;
  const message = err?.message;
  if (typeof status !== "number" || status < 400 || status >= 500 || status === 401) return fallback;
  if (typeof message !== "string" || !message.trim() || /^Request failed/.test(message)) return fallback;
  return message;
}

/** The same, without its closing full stop, for use inside a longer sentence. */
export const plainClause = (err, fallback) => plainError(err, fallback).replace(/\.\s*$/, "");

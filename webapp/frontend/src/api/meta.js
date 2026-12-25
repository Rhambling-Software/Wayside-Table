/**
 * What this instance is running.
 *
 *   GET /api/meta → { version }
 *
 * One call, for the footer. People run Wayside Table themselves, and "what are
 * you running?" is the first question any bug report needs answered — which is
 * the whole reason the version is in the footer at all (SH-1, round two).
 *
 * Public in the sense that it says nothing a signed-out visitor could not
 * already learn from the release notes; it is still fetched with the session
 * like everything else. A 404 (the endpoint lands in its own PR) means the
 * footer simply has no version on it.
 */

import { request } from "./client.js";

export const fetchMeta = (options = {}) => request("/api/meta", options);

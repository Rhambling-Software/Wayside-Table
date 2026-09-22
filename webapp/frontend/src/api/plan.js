/**
 * Plan & billing (#642 phase 1, HOME-7, D49).
 *
 *   GET    /api/me/plan                    → { hosted: false }
 *                                          | { hosted: true, provider, slots,
 *                                              credits, payment?, return? }
 *   POST   /api/me/plan/slots              → { checkout_url } | { ok, monthly_total }
 *   DELETE /api/me/plan/slots  { keep }    → { ok, monthly_total }
 *   POST   /api/me/plan/credits/checkout { credits } → { checkout_url }
 *
 * **`{ hosted: false }` is the answer on every instance that exists today**,
 * and the frame asks once and hides the whole surface on it — the account
 * menu's row, the Contents entry and the page. A self-hoster never sees a
 * price, a slot or a credit anywhere.
 *
 * The three actions answer 501 there. A page that reaches one has been opened
 * by hand; it says so rather than pretending.
 *
 * Nothing here ever carries a card. The two calls that cost money answer a URL
 * at the payment provider to navigate to, which is what keeps card data out of
 * this project entirely (IS-372).
 */

import { request } from "./client.js";

const BASE = "/api/me/plan";

/**
 * Whether this instance bills anybody, and if so what this person's plan is.
 *
 * Uncached: it changes the moment a payment lands, and the page polls it back
 * from the provider's redirect.
 */
export const fetchMyPlan = (options = {}) => request(BASE, { ...options, cache: false });

/** Add one campaign slot. A first slot answers `checkout_url` (IS-376). */
export const addSlot = (options = {}) =>
  request(`${BASE}/slots`, { ...options, method: "POST" });

/**
 * Drop a slot, naming the campaigns that stay active (IS-194). What is not
 * kept becomes read-only; nothing is deleted.
 */
export const removeSlot = (keep, options = {}) =>
  request(`${BASE}/slots`, {
    ...options,
    method: "DELETE",
    body: JSON.stringify({ keep }),
  });

/** Start a credit purchase at the provider. Answers a URL, never a charge. */
export const buyCredits = (credits, options = {}) =>
  request(`${BASE}/credits/checkout`, {
    ...options,
    method: "POST",
    body: JSON.stringify({ credits }),
  });

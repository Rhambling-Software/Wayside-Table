/**
 * First-run setup's own progress (#728, PUB-8, D70).
 *
 * Only the wizard's *progress* lives here — which of its steps are done, which
 * were deliberately skipped, and whether "Ready" has been reached. What each
 * step configures is written through the endpoint that already owns it (Bot
 * Settings, Backups, Retention, the AI test buttons), which already validates,
 * audits and encrypts; a second path to the same settings would be a second
 * set of rules to keep in step with the first.
 *
 * Admin-only, all three: the shape of a server's setup — what is configured
 * and what was left — is not a stranger's business.
 */

import { request } from "./client.js";

/** `{ done, skipped, completed_at, steps }`. `completed_at` is null until Ready. */
export const fetchSetupState = (options = {}) => request("/api/setup/state", options);

/**
 * Record one step's outcome — `"done"` or `"skipped"`. Re-recording **replaces**
 * the earlier outcome, which is what lets the skipped list empty again (D70:
 * a list nobody can clear is a nag, not a reminder). Returns the new state.
 */
export const recordSetupStep = (step, outcome) =>
  request(`/api/setup/steps/${encodeURIComponent(step)}`, {
    method: "POST",
    body: JSON.stringify({ outcome }),
  });

/** Mark setup finished. Never refuses because something was skipped (D70). */
export const finishSetup = () => request("/api/setup/finish", { method: "POST" });

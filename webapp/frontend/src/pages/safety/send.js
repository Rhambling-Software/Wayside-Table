/**
 * Sending something to the GMs, anonymously — what a failure may say.
 *
 * The limiter's 429 ("Rate limit exceeded: 30 per 1 hour") is not a sentence
 * for a person, so it gets one; any other 4xx says the server's own words
 * (a blank message, a session from another campaign), and the rest are ours.
 */

import { plainError } from "../../utils/plainError.js";

export function sendFailure(err) {
  if (err?.status === 429) {
    return "Too many have been sent from here in the last hour. Try again later — or say it at the table.";
  }
  return plainError(err, "It was not sent. Nothing was stored — try again.");
}

/** IS-017: what is said once it has gone. */
export const SENT_WORDS =
  "There is no record of who sent it, so there is nothing to take back or follow up. If you want to talk about it, you can always say so at the table — a spoken word counts as much as this does.";

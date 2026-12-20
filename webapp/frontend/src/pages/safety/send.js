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
    return "Too many have been sent from here in the last hour. Try again later, or say it at the table.";
  }
  return plainError(err, "Quest Board couldn’t send it. Nothing was stored. Try again.");
}

/** IS-017: what is said once it has gone. */
export const SENT_WORDS =
  "Quest Board keeps no record of who sent it, so there’s nothing to take back or follow up. If you want to talk about it, say so at the table. A spoken word counts as much as this does.";

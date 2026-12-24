/**
 * Which writes the frame asks Needs you again after (R1-1, #727).
 *
 * Every way of answering a row has to be heard, or the count beside "Needs
 * you" stays where it was until a reload — which is what the owner found. The
 * one thing deliberately not heard is a note's autosave, which fires as
 * somebody types.
 */

import { changesAttention } from "./users.js";

describe("changesAttention", () => {
  it.each([
    // A vote cast, changed or taken back.
    "/api/sessions/s1/timeslots/t1/vote",
    // "Are you in?"
    "/api/sessions/s1/rsvp",
    // "Does this look right?", answered or waved away.
    "/api/sessions/s1/attendance-proposals/apply",
    "/api/sessions/s1/attendance-proposals",
    // The offer of the server itself.
    "/api/admin/server-owner/offers/o1/accept",
    "/api/admin/server-owner/offers/o1/decline",
    "/api/sessions/s1/attendance/u1",
    // A transcript approved, and the session's own lifecycle.
    "/api/sessions/s1/approve",
    "/api/sessions/s1/confirm",
    "/api/sessions/s1/cancel",
    "/api/sessions/s1/complete",
    "/api/sessions/s1",
    "/api/sessions/s1?notify=false",
    // A session made can open a vote.
    "/api/campaigns/c1/sessions",
    // A wiki suggestion taken or dismissed.
    "/api/campaigns/c1/lore/e1/approve",
    "/api/campaigns/c1/lore/e1",
    // A join request settled.
    "/api/campaigns/c1/join-requests/r1/approve",
    "/api/campaigns/c1/join-requests/r1/decline",
  ])("hears %s", (path) => {
    expect(changesAttention(path)).toBe(true);
  });

  it.each([
    // The notes autosave as you type.
    "/api/sessions/s1/notes/gm",
    "/api/sessions/s1/notes/players",
    "/api/campaigns/c1/lore",
    "/api/campaigns/c1/lore/e1/drafts/d1",
    "/api/campaigns/c1/milestones",
    "/api/me/platform-links",
  ])("ignores %s", (path) => {
    expect(changesAttention(path)).toBe(false);
  });
});

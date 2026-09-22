// J2 — a player is notified, votes, RSVPs, and sees the confirmed session (#726).
//
// docs/design/v4.5.0-brief.md §2. Kept green by lanes 1 (the bell), 4 (voting,
// "Are you in?"), 7 (a question) and 10 (Discord and email).
//
// A stub for the same reason J1 is: the surfaces it walks are lane 1 and lane
// 4's to build. See j1-first-campaign.spec.js for how to fill one of these in.
//
// The fiction: Priya Raghunathan plays Ossian Vale in The Amberwake Accord,
// which Dana runs. Session 14 is already seeded and confirmed, so this journey
// creates its **own** session to vote on — a spec that mutated the seeded one
// would make J0 and J6 depend on the order they ran in.

import { test } from "./fixtures.js";

test.describe("J2 a player is notified, votes, RSVPs", () => {
  test.skip("Priya is told about a session, votes on it, and says she is in", async () => {
    // TODO (lanes 1 and 4 — #727, #730):
    //
    //  1. As Dana, propose a session in vote mode with candidate times, under a
    //     name unique to this run.
    //  2. Assert the notification actually left the building. The seeded
    //     campaign has a guild, so the event takes the durable path:
    //     `botRequests("stream:qb:bot:events")` should carry one naming that
    //     session. This is the half of "notified" that no amount of UI testing
    //     can see. Note that with a guild set the email is *not* also sent —
    //     `send_session_confirmed` falls back to the mail/webhook backends only
    //     when the bot publish did not happen — so the email assertion belongs
    //     to the no-Discord variant at the bottom of this list.
    //  3. As Priya, the bell in the app bar shows the new session, and opening
    //     it lands on the session rather than on a list.
    //  4. Priya votes on the times — the grid on desktop, one thumb on the
    //     phone, Tab/arrows/Space on keyboard — and the page shows her vote
    //     recorded, not just accepted.
    //  5. Dana confirms a time. Priya is told (bell, and the bot again), and
    //     the session reads as confirmed with the time in *her* time zone.
    //  6. Priya answers "Are you in?" — Yes — and the roster shows her as in.
    //     A pencilled-in session asks softly (D50); a confirmed one does not.
    //  7. Priya asks a question on the session and Dana sees it.
    //  8. `axe()` on: Home with the bell open, the session while voting, the
    //     confirmed session, and the roster.
    //
    // Worth asserting explicitly once here: nothing in this journey requires
    // Discord. Constraint 3 in the brief is that a group without it must be
    // able to schedule by email, so the same steps should pass against a
    // campaign this journey creates *without* a guild — with `mail()` carrying
    // what `botRequests()` carried before. Create it rather than un-setting the
    // seeded campaign's guild, which J0 and every other journey rely on.
  });
});

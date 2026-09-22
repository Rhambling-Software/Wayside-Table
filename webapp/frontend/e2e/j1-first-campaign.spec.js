// J1 — a GM's first campaign (#726).
//
// "create, timezone, invite, Discord, first session" — docs/design/v4.5.0-brief.md §2.
// Kept green by lanes 2 (setup, sign in), 1 (Home), 3 (create, time zone,
// invite, Discord) and 9 (Admin's part); see the build plan's table.
//
// A stub on purpose. The harness lands before the lanes that build the surfaces
// this journey walks, and a spec written against pages that are about to be
// replaced would be rewritten before it ever ran green. What is written down
// here instead is the *steps*, so the lane that owns them fills in a list
// rather than inventing one.
//
// Filling this in: delete the `test.skip`, turn each bullet into assertions
// against roles and visible names, and call `axe()` on every page the journey
// reaches. Create everything under a name unique to the run — `The ${suffix}
// Accord` and so on — because the suite shares one seeded database with J0 and
// J2. Wren (`newcomer` in identities.json) is the identity nobody has signed in
// as yet, which is the one J1's "a person arrives on an invite" step wants.

import { test } from "./fixtures.js";

test.describe("J1 a GM's first campaign", () => {
  test.skip("Dana creates a campaign, sets it up and schedules its first session", async () => {
    // TODO (lane 3 — #729):
    //
    //  1. Sign in as a GM with no campaigns yet, and land on the empty Home.
    //     The empty state is the first thing a new GM reads; assert it names
    //     the next action rather than the feature.
    //  2. Create a campaign: name, game system (from the registry when the
    //     instance has a content pack loaded, free text when it has not), and
    //     description.
    //  3. Set the campaign's **time zone**, and check that every time shown
    //     afterwards is in it — this is the step the brief calls out by name,
    //     and the one that is silently wrong when it is missed.
    //  4. Set the reminder offsets. Never assert hardcoded timings: read them
    //     from the campaign (repo CLAUDE.md).
    //  5. Invite a player: create an invite link, then, as `newcomer`, open it
    //     signed out, sign in through the fake issuer, and be admitted to the
    //     campaign rather than dropped on the dashboard.
    //  6. Connect Discord: set the guild and notification channel, press the
    //     GM's "Send test message" button, and assert against the fake bot's
    //     log (`botRequests("/test-channel")`) that the bot was actually asked
    //     — and that the page reports what the bot answered, not what it
    //     hoped. Then queue a failure on the fake (`POST /__e2e/next-response`)
    //     and assert the campaign shows the delivery banner (#369).
    //  7. Schedule the first session, in vote mode, with candidate times.
    //     Assert the vote notification reached the bot.
    //  8. `axe()` on: Home, the create form, campaign settings, the invite
    //     page as the invited player, the Discord panel, and the new session.
    //
    // Three projects for free, but two of them need thought: on `phone` the
    // create flow is one thumb in the dark, and on `keyboard` every step above
    // has to be reachable by Tab/Enter/Space/arrows — `page.click` throws
    // there (see fixtures.js), which is the point.
  });
});

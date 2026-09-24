// J2 — a player is notified, votes, RSVPs, and sees the confirmed session (#726).
//
// docs/design/v4.5.0-brief.md §2. Kept green by lanes 1 (the bell), 4 (voting,
// "Are you in?"), 7 (a question) and 10 (Discord and email).
//
// **As far as Home carries it.** Lane 1 built the two surfaces this journey
// starts from — Needs you on Home, and the bell — so the first moment is
// written here and asserts for real: Priya arrives and is told, in both of the
// two places the product tells her, that Session 3 wants an answer from her.
// Voting and answering are lane 4's and are still the list of steps below.
//
// Deliberately read-only. The seeded Session 3 is confirmed a week out and
// Priya has not answered it, which is exactly the state this moment needs; a
// spec that answered it would take that state away from the next project, and
// the three of them share one database. Lane 4's steps create their own
// session to vote on, as the notes below say.

import { test, expect, campaign, people } from "./fixtures.js";

test.describe("J2 a player is notified, votes, RSVPs", () => {
  test("Priya is asked whether she is in, on Home and in the bell", async ({
    page,
    signInAs,
    axe,
  }) => {
    const priya = await signInAs("priya");
    expect(priya.name).toBe(people.priya.name);
    await expect(page).toHaveURL(/\/dashboard\b/);

    const main = page.getByRole("main").first();

    // ── Needs you ────────────────────────────────────────────────────────────
    // The section is there because something is waiting; it is absent entirely
    // when nothing is (SH-040), which J1's first test asserts from the other
    // side.
    await expect(
      main.getByRole("heading", { name: "Needs you", level: 1 }),
    ).toBeVisible();

    const ask = main.getByRole("listitem").filter({ hasText: "Are you in?" });
    await expect(ask).toHaveCount(1);
    // The row says what it is in words beside its icon, then which session in
    // which campaign and when (SH-043, SH-046) — the session by its number,
    // which is what the drawing puts there (#760, D86) — and ends in the one
    // thing to do about it (SH-047).
    await expect(ask).toContainText(
      `Session ${campaign.next_session_number} · ${campaign.name}`,
    );
    await expect(ask.getByRole("link", { name: "Answer" })).toBeVisible();

    // Nothing a GM does is on a player's Home: the transcript to review and
    // the wiki suggestions are Dana's alone.
    await expect(main.getByText("A transcript to review")).toHaveCount(0);

    // ── And the same fact on the campaign's card ─────────────────────────────
    // `has:` is resolved relative to each article, so the inner locator is
    // built from `page`: one that started at `main` would ask each card to
    // contain a `main` of its own.
    const card = main
      .getByRole("article")
      .filter({ has: page.getByRole("heading", { name: new RegExp(`^${campaign.name}\\b`) }) })
      .first();
    await expect(card.getByText("This week")).toBeVisible();
    await expect(card).toContainText(`Session ${campaign.next_session_number} · `);
    // Priya plays in it; she does not run it. (The prototype's review caught
    // this exact line saying "you run it" on her Home.)
    await expect(card).toContainText("you play");
    // Session 2 was played, so the card carries Last time as well as This
    // week — two evenings on one card, which is the shape HOME-3 draws. What
    // is written beside it is J6's: the seed recapped that session so the
    // recap surfaces have something to be about, and this line is about the
    // row being there at all rather than about what is in it.
    await expect(card.getByText("Last time")).toBeVisible();

    await axe();

    // ── The bell ─────────────────────────────────────────────────────────────
    // "The player was notified" is only half a fact if the only witness is the
    // page: the count comes from `/api/me/notifications` and the row is a
    // record the server wrote when Dana confirmed the session.
    const bell = page.getByRole("button", { name: /^Notifications, \d+ unread$/ });
    await expect(bell).toBeVisible();
    await bell.press("Enter");

    // A dialog, not a menu: it has controls above and below its list, and Tab
    // has to walk them (SH-5).
    const panel = page.getByRole("dialog", { name: "Notifications" });
    await expect(panel).toBeVisible();
    // A bell row names the session by its number (#760, D86).
    await expect(
      panel.getByText(new RegExp(`^Session ${campaign.next_session_number} is on`)),
    ).toBeVisible();
    // Unread is carried in words as well as by the dot (IS-295).
    await expect(panel.getByText("unread").first()).toBeAttached();

    // The overlay is a surface this journey visits, so it is scanned too.
    await axe();

    // Closed with Escape, from the keyboard, on every project — and nothing is
    // marked read, because the next project needs this state as it is.
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();
    await expect(bell).toBeFocused();
  });

  test.skip("Priya votes on a time, is told it is confirmed, and says she is in", async () => {
    // TODO (lane 4 — #730), carrying on from the test above:
    //
    //  1. As Dana, propose a session in vote mode with candidate times, under a
    //     name unique to this run. (Not the seeded Session 3: a spec that
    //     mutated it would make J0, J2 and J6 depend on the order they ran in.)
    //  2. Assert the notification actually left the building. The seeded
    //     campaign has a guild, so the event takes the durable path:
    //     `botRequests("stream:qb:bot:events")` should carry one naming that
    //     session. This is the half of "notified" that no amount of UI testing
    //     can see. Note that with a guild set the email is *not* also sent —
    //     `send_session_confirmed` falls back to the mail/webhook backends only
    //     when the bot publish did not happen — so the email assertion belongs
    //     to the no-Discord variant at the bottom of this list.
    //  3. As Priya, the bell carries the new session too, and opening the row
    //     lands on the session rather than on a list.
    //  4. Priya votes on the times — the grid on desktop, one thumb on the
    //     phone, Tab/arrows/Space on keyboard — and the page shows her vote
    //     recorded, not just accepted.
    //  5. Dana confirms a time. Priya is told (bell, and the bot again), and
    //     the session reads as confirmed with the time in *her* time zone.
    //  6. Priya answers "Are you in?" — Yes — and the roster shows her as in.
    //     A pencilled-in session asks softly (D50); a confirmed one does not.
    //     Her Home's Needs you then loses the row, which is the other half of
    //     what the section promises.
    //  7. Priya asks a question on the session and Dana sees it.
    //  8. `axe()` on: the session while voting, the confirmed session, and the
    //     roster.
    //
    // Worth asserting explicitly once here: nothing in this journey requires
    // Discord. Constraint 3 in the brief is that a group without it must be
    // able to schedule by email, so the same steps should pass against a
    // campaign this journey creates *without* a guild — with `mail()` carrying
    // what `botRequests()` carried before. Create it rather than un-setting the
    // seeded campaign's guild, which J0 and every other journey rely on.
  });
});

// J2 — a player is notified, votes, RSVPs, and sees the confirmed session (#726).
//
// docs/design/v4.5.0-brief.md §2. Kept green by lanes 1 (the bell), 4 (voting,
// "Are you in?"), 7 (a question) and 10 (Discord and email).
//
// Two halves, in the order they were built:
//
// **Home and the bell (lane 1).** Priya arrives and is told, in both of the
// places the product tells her, that Session 3 wants an answer from her. That
// test is deliberately read-only: the seeded Session 3 is confirmed a week out
// and Priya has not answered it, which is exactly the state it needs, and the
// three projects share one database — a spec that answered it would take that
// state away from the next project.
//
// **The session page (lane 4, #730).** Everything after that creates its own
// sessions, under names unique to the run, and answers only those: Dana puts
// times up, Priya is told and votes, Dana confirms, Priya is told again and
// says she is in. Then the same conversation for a session pencilled in (D50),
// and once more for a group that does not use Discord at all — the brief's
// constraint 3, "a group that does not use Discord must be able to schedule by
// email".
//
// **Talking (lane 7, #733).** The first conversation ends with Priya asking a
// question about the session she has just said yes to, on its Talk tab (T1(a)):
// Dana is told in the bell, answers, and Priya marks the answer. Then Table
// rules & safety (#121): Priya suggests a veil with no name on it, Dana sees a
// quiet count and adds it in her own words, and the table reads it.
//
// Two people take turns, so each has a browser of their own (`openAs`), signed
// in once for the whole half: every sign-in costs one of the limiter's ten a
// minute, three times over (see fixtures.js).

import { test, expect, campaign, people, openAs, openContents, axe as scan } from "./fixtures.js";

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

    // The row says what it is in words beside its icon, then which session in
    // which campaign and when (SH-043, SH-046) — the session by its number,
    // which is what the drawing puts there (#760, D86) — and ends in the one
    // thing to do about it (SH-047). Found by that session rather than counted
    // across Needs you: the lane 4 half below makes sessions of its own in the
    // same database, and a failure there must not surface here, in another
    // project, as a count that is off by one.
    const ask = main
      .getByRole("listitem")
      .filter({ hasText: "Are you in?" })
      .filter({ hasText: `Session ${campaign.next_session_number} · ${campaign.name}` });
    await expect(ask).toHaveCount(1);
    await expect(ask.getByRole("link", { name: "Answer" })).toBeVisible();

    // Nothing a GM does is on a player's Home: the transcript to review and
    // the wiki suggestions are Dana's alone — and the seed has left Dana a
    // transcript to review (J5's recording), so this is not vacuous.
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

  /* ── The session page (lane 4) ─────────────────────────────────────────── */

  test.describe("on the session page", () => {
    // One conversation in four acts, sharing two signed-in people: a later
    // act has nothing to say if an earlier one failed, and signing the two of
    // them in again for each act would cost six sign-ins where two will do.
    // The timeout covers two sign-ins that may wait out the limiter, and the
    // Celery round trips each notice takes.
    test.describe.configure({ mode: "serial", timeout: 180_000 });

    /** @type {{context: any, page: any, person: any}} */
    let dana;
    /** @type {{context: any, page: any, person: any}} */
    let priya;
    let priyaId;
    let campaignId;

    test.beforeAll(async ({ browser }, testInfo) => {
      dana = await openAs(browser, testInfo, "dana");
      priya = await openAs(browser, testInfo, "priya");
      priyaId = (await api(priya.page, "GET", "/api/me")).id;
      const mine = await api(dana.page, "GET", "/api/campaigns");
      campaignId = mine.find((c) => c.name === campaign.name)?.id;
      expect(campaignId, "the seeded campaign is Dana's").toBeTruthy();
    });

    test.afterEach(async () => {
      // The two pages are not the fixture's `page`, so Playwright's own
      // failure screenshot does not see them. A red run says what each person
      // was looking at.
      const testInfo = test.info();
      if (testInfo.status === testInfo.expectedStatus) return;
      for (const [who, held] of [["dana", dana], ["priya", priya]]) {
        if (!held) continue;
        await testInfo.attach(`${who}.png`, {
          body: await held.page.screenshot({ fullPage: true }).catch(() => Buffer.alloc(0)),
          contentType: "image/png",
        });
      }
    });

    test.afterAll(async () => {
      await dana?.context.close();
      await priya?.context.close();
    });

    test("Priya votes on a time, is told it is confirmed, and says she is in", async ({
      botRequests,
      mail,
      mailMessage,
    }, testInfo) => {
      const project = testInfo.project.name;

      // ── 1. Dana puts three times up ────────────────────────────────────────
      // Through the API: the session form is lane 3's and J1 walks it, down to
      // a vote with two times. What this act is about starts once the vote
      // exists. The times are after the seeded Session 3, so it stays This
      // week for every other journey, and inside the fortnight Needs you
      // looks ahead (`attention_service.RSVP_HORIZON`).
      const title = unique("Vote", project);
      const session = await api(dana.page, "POST", `/api/campaigns/${campaignId}/sessions`, {
        title,
        scheduling_mode: "vote",
        proposed_times: [daysOut(9), daysOut(10), daysOut(11)],
      });
      const label = `Session ${session.number}`;

      // The notice left the building. A vote goes to the bot on its HTTP fast
      // path (`send_session_proposed` posts `/notify` and falls back to the
      // stream only when that fails), so this asks the whole log for it.
      await expect
        .poll(async () => eventsFor(await botRequests(), session.id), {
          message: "the bot should be told a vote opened",
          timeout: 30_000,
        })
        .toContain("session_proposed");

      // ── 2. Priya is told, twice, and the bell lands on the session ───────
      await priya.page.goto("/dashboard");
      const home = priya.page.getByRole("main").first();
      await expect(
        needsYou(home, "Vote on a time", `${label} · ${campaign.name}`),
      ).toHaveCount(1);

      const clashes = priya.page.waitForResponse((r) =>
        r.url().includes(`/api/campaigns/${campaignId}/availability`),
      );
      await followBellRow(priya.page, project, `A time vote opened for ${label} — 3 options`, campaign.name);
      await priya.page.waitForURL(new RegExp(`/sessions/${session.id}(#.*)?$`));
      await expect(
        priya.page.getByRole("heading", { level: 2, name: "Times to vote on" }),
      ).toBeVisible();

      // ── 3. She votes: the grid, the phone's list (D29), or the keyboard ──
      const shape = await vote(priya.page, project, ["yes", "maybe", "no"]);
      // The drawing's rule, asserted where it is decided: the width, not the
      // project, picks the shape — and the projects sit either side of it.
      expect(shape).toBe(project === "phone" ? "list" : "grid");

      // Recorded, not just accepted: a reload reads her answers back from the
      // server, and the page is scanned once its slowest request is in.
      const again = priya.page.waitForResponse((r) =>
        r.url().includes(`/api/campaigns/${campaignId}/availability`),
      );
      await clashes;
      await priya.page.reload();
      await again;
      await expectVoted(priya.page, ["yes", "maybe", "no"]);
      await settled(priya.page);
      await scan(priya.page);

      // ── 4. Dana confirms the time that is ahead ──────────────────────────
      await dana.page.goto(`/sessions/${session.id}`);
      // "Confirm Thursday": named once the answers are in, and only then —
      // before they load there is no leader and the button says so.
      const confirm = dana.page.getByRole("button", { name: /^Confirm (?!a time$)/ });
      await expect(confirm).toBeVisible();
      await settled(dana.page);
      // The GM's view of the same vote, with her own controls on it.
      await scan(dana.page);
      await activate(project, confirm);
      await expect(
        dana.page.getByRole("heading", { level: 2, name: "Are you in?" }),
      ).toBeVisible();

      // The seeded campaign has a guild, so the confirmation takes the durable
      // stream. Nobody is emailed about it: a campaign with a Discord channel
      // emails session news only to people who turned Sessions email on
      // (D153), and nobody in the seed has. Each email is its notification's
      // own delivery task: the vote's ran minutes ago, so its absence is
      // settled; the confirmation's may still be queued, so for that one the
      // absence says "not yet" — the group without Discord below is where the
      // same path is shown to send.
      await expect
        .poll(
          async () =>
            eventsFor(await botRequests("stream:qb:bot:events"), session.id),
          { message: "the bot should be told the session is on", timeout: 30_000 },
        )
        .toContain("session_confirmed");
      expect(
        await mailAbout(mail, mailMessage, session.id),
        "a Discord group is told on Discord, not also by email",
      ).toEqual([]);

      // ── 5. Priya is told, answers Yes, and Needs you lets go ─────────────
      await priya.page.goto("/dashboard");
      const asked = needsYou(home, "Are you in?", `${label} · ${campaign.name}`);
      await expect(asked).toHaveCount(1);

      const cold = priya.page.waitForResponse((r) => r.url().endsWith(`/sessions/${session.id}/shelf/cold-open`));
      await followBellRow(priya.page, project, new RegExp(`^${label} is on`), campaign.name);
      await priya.page.waitForURL(new RegExp(`/sessions/${session.id}(#.*)?$`));
      await cold;
      await confirmedSettled(priya.page, { vote: true, previously: true });
      // The confirmed page, before she has said anything.
      await scan(priya.page);

      await answer(priya.page, project, "Are you in?", "yes");
      await expect(priya.page.getByText("Saved — you are in.")).toBeVisible();
      // The roster says it too — her row, in words (IS-295) — once the
      // answers have been read back, which is the request this scan waits on.
      await expect(rosterRow(priya.page, people.priya.name)).toContainText("In");
      await settled(priya.page);
      await scan(priya.page);

      await priya.page.goto("/dashboard");
      await expect(home.getByRole("heading", { name: "Your campaigns" })).toBeVisible();
      await expect(asked).toHaveCount(0);
      // Session 3 is still asking: answering one session answers one session.
      await expect(
        needsYou(home, "Are you in?", `Session ${campaign.next_session_number} · ${campaign.name}`),
      ).toHaveCount(1);

      // ── 6. Priya asks a question about it, and Dana answers (lane 7) ─────
      // T1(a): a session that has not been played has Talk too, so a question
      // about next week has somewhere to go. Before it is played the bar is
      // "The session" and Talk; a player gets no Review.
      await priya.page.goto(`/sessions/${session.id}`);
      const tabs = priya.page.getByRole("navigation", { name: "This session" });
      await expect(tabs.getByRole("link", { name: "The session" })).toBeVisible();
      await expect(tabs.getByRole("link", { name: /^Review\b/ })).toHaveCount(0);
      await activate(project, tabs.getByRole("link", { name: /^Talk\b/ }));
      await priya.page.waitForURL(new RegExp(`/sessions/${session.id}/talk$`));
      await expect(
        priya.page.getByText("Nothing has been said about this session yet."),
      ).toBeVisible();
      await settled(priya.page);
      await scan(priya.page);

      await activate(project, priya.page.getByRole("link", { name: "Start a thread about this" }));
      await priya.page.waitForURL(/\/discussions\/new\?session=/);
      await expect(priya.page.getByRole("heading", { level: 1, name: "Start a thread" })).toBeVisible();
      // A question, about this session (the Talk tab said so)…
      await expect(priya.page.getByRole("radio", { name: "A question" })).toHaveAttribute(
        "aria-checked",
        "true",
      );
      await expect(priya.page.getByRole("button", { name: "Not about this" })).toBeVisible();
      // …and seen by just Priya and the GM (T10(b), D174: never a GM's name).
      // A player starts at the narrowest, which is the default CAMP-19 warns
      // is the easy one to invert.
      const pill = priya.page.getByRole("button", {
        name: "Who can see this: Just you and the GM",
      });
      await expect(pill).toBeVisible();

      // The picker is a dialog; its choices are a radio group, the current one
      // focused on opening, and Escape hands focus back to the pill.
      await activate(project, pill);
      const picker = priya.page.getByRole("dialog", { name: "Who can see this" });
      await expect(picker).toBeVisible();
      const justUs = picker.getByRole("radio", { name: /^Just you and the GM/ });
      await expect(justUs).toBeChecked();
      await expect(justUs).toBeFocused();
      await scan(priya.page);
      await priya.page.keyboard.press("Escape");
      await expect(picker).toBeHidden();
      await expect(pill).toBeFocused();

      const question = unique("Can I bring a guest?", project);
      await priya.page.getByRole("textbox", { name: "The question" }).fill(question);
      await priya.page
        .getByRole("textbox", { name: "Message" })
        .fill("My cousin is visiting that week and has never played. She would only watch.");
      await activate(project, priya.page.getByRole("button", { name: "Ask", exact: true }));
      await priya.page.waitForURL(/\/discussions\/[0-9a-f-]{36}$/);
      const threadPath = new URL(priya.page.url()).pathname;
      await expect(priya.page.getByRole("heading", { level: 1, name: question })).toBeVisible();
      await expect(
        priya.page.getByText("Just you and the GM", { exact: true }),
      ).toBeVisible();
      await settled(priya.page);
      await scan(priya.page);

      // Dana is told it is for her, in the bell — a kind the bell draws
      // (`NOTE_KIND`), not one it drops — and lands on it.
      await dana.page.goto("/dashboard");
      await followBellRow(dana.page, project, `asked you something: ${question}`, campaign.name, {
        scanned: true,
      });
      await dana.page.waitForURL(new RegExp(`${threadPath}$`));
      await expect(dana.page.getByRole("heading", { level: 1, name: question })).toBeVisible();
      // Her view of who can see it, which is hers to change.
      await expect(
        dana.page.getByRole("button", { name: `Who can see this: ${people.priya.name} and you` }),
      ).toBeVisible();
      await expect(dana.page.getByRole("button", { name: /^Follow(ing)?$/ })).toBeVisible();

      const reply = "Of course. Tell her to bring a chair; she can sit beside Ossian.";
      await dana.page.getByRole("textbox", { name: "Reply" }).fill(reply);
      // The reply box says who will read it: exactly the thread's audience.
      await expect(
        dana.page.getByText(
          `Seen by everyone who can read this thread: ${people.priya.name} and you`,
        ),
      ).toBeVisible();
      await activate(project, dana.page.getByRole("button", { name: "Reply", exact: true }));
      const danasReply = dana.page.getByRole("article").filter({ hasText: reply });
      await expect(danasReply).toHaveCount(1);
      await settled(dana.page);
      await scan(dana.page);

      // Priya is told Dana replied, and marks the reply as the answer.
      await priya.page.goto("/dashboard");
      await followBellRow(priya.page, project, `replied to ${question}`, campaign.name);
      await priya.page.waitForURL(new RegExp(`${threadPath}(#post-[0-9a-f-]+)?$`));
      const theirs = priya.page.getByRole("article").filter({ hasText: reply });
      const mark = theirs.getByRole("button", { name: "Mark as the answer" });
      await expect(mark).toBeVisible();
      await activate(project, mark);
      await expect(priya.page.getByText("Answered", { exact: true })).toBeVisible();
      await expect(theirs.getByText("The answer", { exact: true })).toBeVisible();
      await expect(mark).toHaveCount(0);
      await settled(priya.page);
      await scan(priya.page);
    });

    test("pencilled in: Priya says maybe, Dana confirms, and the maybe carries over (D50)", async () => {
      const project = test.info().project.name;

      const title = unique("Pencilled", project);
      const session = await api(dana.page, "POST", `/api/campaigns/${campaignId}/sessions`, {
        title,
        scheduling_mode: "tentative",
        proposed_times: [daysOut(12)],
      });

      // ── Priya's soft answer ──────────────────────────────────────────────
      await priya.page.goto(`/sessions/${session.id}`);
      await expect(
        priya.page.getByRole("heading", { level: 2, name: "Could you make it?" }),
      ).toBeVisible();
      await expect(priya.page.getByText(/ of \d+ have said$/)).toBeVisible();
      await settled(priya.page);
      await scan(priya.page);

      await answer(priya.page, project, "Could you make it?", "maybe");
      // "Noted. Dana sees it before deciding." — the GM by her first name.
      await expect(
        priya.page.getByText(`Noted. ${people.dana.name.split(" ")[0]} sees it before deciding.`),
      ).toBeVisible();

      // ── Dana is not asked; she decides ───────────────────────────────────
      await dana.page.goto(`/sessions/${session.id}`);
      await expect(dana.page.getByRole("group", { name: "Could you make it?" })).toHaveCount(0);
      const confirmIt = dana.page.getByRole("button", { name: "Confirm it", exact: true });
      await expect(confirmIt).toBeVisible();
      await settled(dana.page);
      await scan(dana.page);
      await activate(project, confirmIt);

      // "Just confirmed", which is the GM's: the answer given while it was
      // pencilled in carried over, and everyone else is asked now.
      await expect(
        dana.page.getByText(
          "The one answer you had while it was pencilled in carries over. Everyone else is asked now.",
        ),
      ).toBeVisible();

      // ── Priya's maybe is still hers ──────────────────────────────────────
      const cold = priya.page.waitForResponse((r) => r.url().endsWith(`/sessions/${session.id}/shelf/cold-open`));
      await priya.page.reload();
      await cold;
      const areYouIn = priya.page.getByRole("group", { name: "Are you in?" });
      await expect(areYouIn.getByRole("button", { name: "Maybe", exact: true })).toHaveAttribute(
        "aria-pressed",
        "true",
      );
      await expect(priya.page.getByText("Saved — a maybe.")).toBeVisible();
      await confirmedSettled(priya.page, { previously: true });
      await scan(priya.page);

      // Nobody is asked twice: her answer carried over, so Needs you has
      // nothing to ask her about this one.
      await priya.page.goto("/dashboard");
      const home = priya.page.getByRole("main").first();
      await expect(home.getByRole("heading", { name: "Your campaigns" })).toBeVisible();
      await expect(
        needsYou(home, "Are you in?", `Session ${session.number} · ${campaign.name}`),
      ).toHaveCount(0);
    });

    test("a group without Discord schedules the same way, by email", async ({
      botRequests,
      mail,
      mailMessage,
    }, testInfo) => {
      const project = testInfo.project.name;

      // A campaign of the spec's own, with no guild: un-setting the seeded
      // campaign's would change it under every other journey.
      // `POST /api/campaigns` would drop a guild anyway (README, "Things that
      // will bite"), so a plain create is a campaign with none.
      const name = unique("By email", project);
      const table = await api(dana.page, "POST", "/api/campaigns", {
        name,
        game_system: campaign.game_system,
        timezone: campaign.timezone,
      });
      expect(table.guild_id ?? null).toBeNull();
      await api(dana.page, "POST", `/api/campaigns/${table.id}/members`, { user_id: priyaId });

      const title = unique("Vote by email", project);
      const session = await api(dana.page, "POST", `/api/campaigns/${table.id}/sessions`, {
        title,
        scheduling_mode: "vote",
        proposed_times: [daysOut(9), daysOut(10)],
      });
      const label = `Session ${session.number}`;

      // ── Priya is told in Quest Board, and votes ──────────────────────────
      await priya.page.goto("/dashboard");
      await followBellRow(priya.page, project, `A time vote opened for ${label} — 2 options`, name);
      await priya.page.waitForURL(new RegExp(`/sessions/${session.id}(#.*)?$`));
      await vote(priya.page, project, ["no", "yes"]);

      // ── Dana confirms ────────────────────────────────────────────────────
      await dana.page.goto(`/sessions/${session.id}`);
      const confirm = dana.page.getByRole("button", { name: /^Confirm (?!a time$)/ });
      await expect(confirm).toBeVisible();
      await activate(project, confirm);
      await expect(
        dana.page.getByRole("heading", { level: 2, name: "Are you in?" }),
      ).toBeVisible();

      // ── The notice goes by email, to Priya, and nothing goes to a bot ────
      // A campaign with no Discord channel emails its members their session
      // news unless they have turned Sessions email off (D153): the time vote
      // and the confirmation, each to her own address, with the bell's line as
      // the subject (#736). What `botRequests()` carried for the Discord group,
      // `mail()` carries here. It used to be one "Session Confirmed — <title>"
      // sent to the server's own from-address, which no player reads.
      await expect
        .poll(() => mailAbout(mail, mailMessage, session.id, people.priya.email), {
          message: "the vote and the confirmation should reach Priya by email",
          timeout: 30_000,
        })
        .toEqual(
          expect.arrayContaining([
            `[Quest Board] A time vote opened for ${label} — 2 options`,
            expect.stringMatching(new RegExp(`^\\[Quest Board\\] ${label} is on: `)),
          ]),
        );
      expect(
        eventsFor(await botRequests(), session.id),
        "a campaign with no guild has nothing to tell a bot",
      ).toEqual([]);

      // ── Priya is told, answers, and is done ──────────────────────────────
      const cold = priya.page.waitForResponse((r) => r.url().endsWith(`/sessions/${session.id}/shelf/cold-open`));
      await priya.page.goto("/dashboard");
      await followBellRow(priya.page, project, new RegExp(`^${label} is on`), name);
      await priya.page.waitForURL(new RegExp(`/sessions/${session.id}(#.*)?$`));
      await cold;
      // A first session: there is nothing to recap, so no Previously on.
      await confirmedSettled(priya.page, { vote: true, previously: false });
      await scan(priya.page);

      await answer(priya.page, project, "Are you in?", "yes");
      await expect(priya.page.getByText("Saved — you are in.")).toBeVisible();

      await priya.page.goto("/dashboard");
      const home = priya.page.getByRole("main").first();
      await expect(home.getByRole("heading", { name: "Your campaigns" })).toBeVisible();
      await expect(needsYou(home, "Are you in?", `${label} · ${name}`)).toHaveCount(0);
    });

    // #121's "end to end", sharing the two people signed in above: a
    // suggestion with no name on it reaches the GM as a count and a queue, and
    // comes back to the table as a veil. That no author is stored is the
    // backend's schema test, not a journey's.
    test("Table rules & safety: Priya suggests a veil with no name on it, and Dana adds it", async () => {
      const project = test.info().project.name;

      // A campaign of the spec's own. The count is per campaign, and three
      // projects sending into the seeded one would each count the others'.
      const name = unique("Safety", project);
      const table = await api(dana.page, "POST", "/api/campaigns", {
        name,
        game_system: campaign.game_system,
        timezone: campaign.timezone,
      });
      await api(dana.page, "POST", `/api/campaigns/${table.id}/members`, { user_id: priyaId });

      // ── Priya suggests a veil, and is told nothing says who ──────────────
      await priya.page.goto(`/campaigns/${table.id}/safety`);
      await expect(
        priya.page.getByRole("heading", { level: 1, name: "Table rules & safety" }),
      ).toBeVisible();
      await expect(priya.page.getByText("Nothing agreed yet.")).toHaveCount(2);
      // A player sees neither the queue nor its size.
      await expect(priya.page.getByRole("heading", { name: /Waiting for you/ })).toHaveCount(0);
      await expect(
        priya.page.getByRole("radiogroup", { name: "What it is" }).getByRole("radio", { name: "A veil" }),
      ).toHaveAttribute("aria-checked", "true");
      await expect(priya.page.getByText("Not even the GM can see who sent it.", { exact: false })).toBeVisible();
      const suggestion = "Being trapped underwater, played out in detail";
      await priya.page.getByRole("textbox", { name: /Suggest something, anonymously/ }).fill(suggestion);
      await settled(priya.page);
      await scan(priya.page);
      await activate(project, priya.page.getByRole("button", { name: "Send it", exact: true }));
      await expect(priya.page.getByText("Sent", { exact: true })).toBeVisible();
      await expect(priya.page.getByText(/a spoken word counts as much as this does/)).toBeVisible();
      await scan(priya.page);

      // ── Dana sees a quiet count, and the bell's generic row ──────────────
      await dana.page.goto(`/campaigns/${table.id}`);
      // The frame first: `openContents` asks once whether the rail is there,
      // and on a page still arriving the answer is no on every shape.
      await expect(
        dana.page
          .getByRole("navigation", { name: "Contents" })
          .or(dana.page.getByRole("button", { name: "Contents" })),
      ).toBeVisible();
      const toc = await openContents(dana.page);
      await expect(toc.getByRole("link", { name: /^Table rules & safety\s*1$/ })).toBeVisible();
      await dana.page.goto("/dashboard");
      // Nothing from what was sent: not its words, its kind or who.
      await followBellRow(dana.page, project, "Something is waiting in Table rules & safety", name);
      await dana.page.waitForURL(new RegExp(`/campaigns/${table.id}/safety$`));

      const row = dana.page.getByRole("listitem").filter({ hasText: suggestion });
      await expect(row).toContainText("A veil, suggested");
      await expect(
        dana.page.getByText("Nobody’s name is on these. There is no way to find out who sent them."),
      ).toBeVisible();
      await settled(dana.page);
      await scan(dana.page);

      // ── She adds it as a veil, in her own words ──────────────────────────
      await activate(project, row.getByRole("button", { name: "Add as a veil" }));
      const adding = dana.page.getByRole("dialog", { name: "Add it as a veil" });
      const wording = adding.getByRole("textbox", { name: "As it will read" });
      await expect(wording).toHaveValue(suggestion);
      await scan(dana.page);
      const veil = "Being trapped underwater — it happens off-screen";
      await wording.fill(veil);
      await activate(project, adding.getByRole("button", { name: "Add it", exact: true }));
      await expect(adding).toBeHidden();
      const veils = dana.page.getByRole("heading", { level: 2, name: /^Veils/ }).locator("..");
      await expect(veils).toContainText(veil);
      await expect(dana.page.getByRole("listitem").filter({ hasText: suggestion })).toHaveCount(0);

      // ── And the table reads it ───────────────────────────────────────────
      await priya.page.reload();
      await expect(
        priya.page.getByRole("heading", { level: 2, name: /^Veils/ }).locator(".."),
      ).toContainText(veil);
    });
  });
});

/* ── Helpers ─────────────────────────────────────────────────────────────── */

const DAY = 24 * 60 * 60 * 1000;

/** A title nobody else's run has: the act, the project, and the moment. */
function unique(what, project) {
  return `J2 ${what} ${project} ${Date.now().toString(36)}`;
}

/** `n` days from now at 19:00 UTC, as the API takes a time. */
function daysOut(n) {
  const at = new Date(Date.now() + n * DAY);
  at.setUTCHours(19, 0, 0, 0);
  return at.toISOString();
}

/** A call to the API as whoever `page` is signed in as. */
async function api(page, method, url, data) {
  const response = await page.request.fetch(url, { method, data });
  expect(
    response.ok(),
    `${method} ${url} answered ${response.status()}: ${await response.text()}`,
  ).toBe(true);
  return response.json();
}

/** The event types the bot has been sent about one session, by either path. */
function eventsFor(requests, sessionId) {
  return requests
    .filter((entry) => entry.body?.session_id === sessionId)
    .map((entry) => entry.body?.event_type);
}

/**
 * The subjects of the mail about one session, to `address` or to anybody.
 *
 * By the link in the body rather than by the subject: a notification email's
 * subject is the bell's line (#736), and each project's own campaign without
 * Discord has a "Session 1" of its own.
 */
async function mailAbout(mail, mailMessage, sessionId, address = null) {
  const subjects = [];
  for (const summary of await mail()) {
    if (address && !(summary.To ?? []).some((to) => to.Address === address)) continue;
    const message = await mailMessage(summary.ID);
    if ((message.HTML ?? "").includes(`/sessions/${sessionId}`)) {
      subjects.push(message.Subject);
    }
  }
  return subjects;
}

/**
 * Press something the way this project's person would: a pointer on the
 * desktop, a thumb on the phone, Enter on the keyboard.
 */
async function activate(project, target) {
  if (project === "keyboard") await target.press("Enter");
  else if (project === "phone") await target.tap();
  else await target.click();
}

/** A Needs you row, by what it asks and which session in which campaign. */
function needsYou(home, asks, where) {
  return home.getByRole("listitem").filter({ hasText: asks }).filter({ hasText: where });
}

/**
 * Open the bell and follow the row about `what` in `campaignName` — the way
 * the brief's "Priya is told" is walked, rather than by an address.
 */
async function followBellRow(page, project, what, campaignName, { scanned = false } = {}) {
  const bell = page.getByRole("button", { name: /^Notifications\b/ });
  await activate(project, bell);
  const panel = page.getByRole("dialog", { name: "Notifications" });
  await expect(panel).toBeVisible();
  const row = panel.getByRole("link").filter({ hasText: what }).filter({ hasText: campaignName });
  await expect(row).toHaveCount(1);
  // The panel with a row of a newer kind in it, scanned before it is left.
  if (scanned) await scan(page);
  await activate(project, row);
}

const WORD = { yes: "Yes", maybe: "Maybe", no: "No" };
/** A grid cell's cycle from unanswered: — → Yes → Maybe → No (SE-122). */
const CYCLE = ["yes", "maybe", "no"];

/**
 * Answer every time on the vote, in order, and say which shape the page drew.
 *
 * The page draws the grid and the list both and a container query shows one
 * (D29), so the shape is read off what is *visible* — the way `openAccount`
 * finds the account — rather than assumed from the project. Each project then
 * uses its own hands: a pointer on the grid, a thumb on the list, and on the
 * keyboard Space on a cell and Tab to the next, with focus asserted at every
 * step.
 */
async function vote(page, project, answers) {
  const cells = page.getByRole("table").getByRole("button");
  const rows = page.getByRole("group", { name: /^Your answer for / });
  await expect(cells.first().or(rows.first())).toBeVisible();

  if (await rows.first().isVisible()) {
    await expect(rows).toHaveCount(answers.length);
    for (const [i, said] of answers.entries()) {
      const button = rows.nth(i).getByRole("button", { name: new RegExp(`^${WORD[said]} for `) });
      await activate(project, button);
      await expect(button).toHaveAttribute("aria-pressed", "true");
    }
    return "list";
  }

  await expect(cells).toHaveCount(answers.length);
  for (const [i, said] of answers.entries()) {
    const cell = cells.nth(i);
    if (project === "keyboard") {
      if (i === 0) await cell.focus();
      else await page.keyboard.press("Tab");
      await expect(cell).toBeFocused();
    }
    for (let step = 0; step <= CYCLE.indexOf(said); step += 1) {
      if (project === "keyboard") await page.keyboard.press("Space");
      else await activate(project, cell);
      // Each press is saved before the next: only the cell being saved waits
      // (CA-208), and it ignores a press while it does.
      await expect(cell).toHaveAccessibleName(new RegExp(`^${WORD[CYCLE[step]]} for `));
    }
  }
  return "grid";
}

/** The answers the page read back from the server, in either shape. */
async function expectVoted(page, answers) {
  const cells = page.getByRole("table").getByRole("button");
  const rows = page.getByRole("group", { name: /^Your answer for / });
  await expect(cells.first().or(rows.first())).toBeVisible();
  if (await rows.first().isVisible()) {
    for (const [i, said] of answers.entries()) {
      await expect(
        rows.nth(i).getByRole("button", { name: new RegExp(`^${WORD[said]} for `) }),
      ).toHaveAttribute("aria-pressed", "true");
    }
    return;
  }
  for (const [i, said] of answers.entries()) {
    await expect(cells.nth(i)).toHaveAccessibleName(new RegExp(`^${WORD[said]} for `));
  }
}

/** Answer Yes, Maybe or No in the group named `question`. */
async function answer(page, project, question, said) {
  const group = page.getByRole("group", { name: question });
  const button = group.getByRole("button", { name: WORD[said], exact: true });
  await activate(project, button);
  await expect(button).toHaveAttribute("aria-pressed", "true");
}

/** A roster row, by the name it prints. */
function rosterRow(page, name) {
  return page.getByRole("listitem").filter({ hasText: name });
}

/**
 * Nothing on the page is still loading. Every section that waits on a request
 * of its own says so in a `Busy` — a `role="status"` beginning "Loading" — so
 * none left is every one of those requests in.
 */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
}

/**
 * A confirmed session's page, all of it: the answers and the notes (`Busy`
 * while they load), and the two sections that draw nothing until their
 * request is in — Previously on, and How the time was picked for a session
 * that came from a vote. The README's rule: wait for the slowest thing on the
 * page, not the first, before scanning it.
 */
async function confirmedSettled(page, { vote: fromVote = false, previously = false } = {}) {
  await expect(page.getByRole("group", { name: "Are you in?" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "The note" })).toBeVisible();
  if (fromVote) await expect(page.getByText(/won with \d+ points?$/)).toBeVisible();
  if (previously) {
    await expect(page.getByRole("heading", { level: 2, name: "Previously on" })).toBeVisible();
  }
  await settled(page);
}

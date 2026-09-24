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
// Two people take turns, so each has a browser of their own (`openAs`), signed
// in once for the whole half: every sign-in costs one of the limiter's ten a
// minute, three times over (see fixtures.js).

import { test, expect, campaign, people, openAs, axe as scan } from "./fixtures.js";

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
    // One conversation in three acts, sharing two signed-in people: a later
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
      // stream — and because the bot took it, the email fallback does not
      // fire. Asserted in that order on purpose: `send_session_confirmed`
      // decides on email only after the publish, so once the event is here
      // the decision is made and the absence below is not a race.
      await expect
        .poll(
          async () =>
            eventsFor(await botRequests("stream:qb:bot:events"), session.id),
          { message: "the bot should be told the session is on", timeout: 30_000 },
        )
        .toContain("session_confirmed");
      expect(
        (await mail()).map((m) => m.Subject),
        "a Discord group is told on Discord, not also by email",
      ).not.toContainEqual(expect.stringContaining(`Session Confirmed — ${title}`));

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

      // ── 6. Priya asks a question on the session and Dana sees it ─────────
      // TODO (lane 7 — #733): the Talk tab. Not built yet, so not walked.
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

      // ── The notice goes by email, and nothing goes to a bot ──────────────
      // With no guild, `send_session_confirmed` has no bot to publish to and
      // falls back to the mail backend: what `botRequests()` carried for the
      // Discord group, `mail()` carries here.
      await expect
        .poll(async () => (await mail()).map((m) => m.Subject), {
          message: "the confirmation should arrive by email",
          timeout: 30_000,
        })
        .toContainEqual(`[Quest Board] Session Confirmed — ${title}`);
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
async function followBellRow(page, project, what, campaignName) {
  const bell = page.getByRole("button", { name: /^Notifications\b/ });
  await activate(project, bell);
  const panel = page.getByRole("dialog", { name: "Notifications" });
  await expect(panel).toBeVisible();
  const row = panel.getByRole("link").filter({ hasText: what }).filter({ hasText: campaignName });
  await expect(row).toHaveCount(1);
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

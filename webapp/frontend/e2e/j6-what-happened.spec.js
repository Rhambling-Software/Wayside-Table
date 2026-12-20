// J6 — a player finds out what happened: recap, wiki, highlights (#726).
//
// docs/design/v4.5.0-brief.md §2, and lane 3's (#729) acceptance gate: "J1 and
// J6 pass on desktop, on a phone and keyboard-only, with the axe scan clean".
//
// It is a **player's** journey and it is deliberately read-only. Priya plays
// Ossian Vale in The Amberwake Accord; Dana runs it. Everything this walks is
// something the campaign has already kept, so it is seeded as scenery (`canon`
// in identities.json) rather than made here: the three projects share one
// database and run one after another, and a spec that approved a recap or
// filed a quote would take that state away from the two that follow it.
//
// Three acts in the order a player meets them, and a seam:
//
//   1. **The recap.** This week (`/campaigns/:id`, CAMP-1) carries "Previously
//      on" (SE-006) — what happened last session, on the page the campaign is
//      opened on, with no URL to know.
//   2. **Highlights** (CAMP-5) — the lines people remember, under the session
//      they were said in, dated from *that* session and filterable by who said
//      them.
//   3. **Storyline** (CAMP-6, D47) — two things and not four: the story, and
//      the timeline. The timeline is where a player must not be handed a GM's
//      wiki event, which is a leak rather than a nicety.
//   4. **What was said about it** (lane 7) — the board, the thread Priya asked
//      about Session 2 and its Talk tab, and what the table has agreed in
//      Table rules & safety; with a GMs-only thread and a GM's note that must
//      not reach her.
//   5. **The wiki** (lane 8): search, an article rendered for her, a group,
//      the quest log, the party and Handouts. See act 5.
//
// **Nothing here reads the wall clock.** The recap, a highlight's session date
// and the timeline's order are all dates, and all three come from the seed:
// what is asserted is that they *differ from each other and from today* in the
// ways the pages promise, never a literal date. The one place "today" is used
// is as the value a date must **not** be — the day a quote was kept, which is
// exactly the bug the Highlights page exists not to have.

import { test, expect, campaign, canon, people, recording } from "./fixtures.js";

/**
 * Every session that has been played, and so is a chapter of the story and a
 * row of the timeline: the two J6 is about, and J5's recorded ones between
 * them (one per project, played ten to twelve days ago and numbered 4 to 6 —
 * see `recording.sessions` in identities.json). Whether J5 has reviewed them
 * yet is J5's business; the story is written from every summarised session,
 * reviewed or not, so each is a chapter here all the same.
 */
const PLAYED = [
  campaign.earlier_session_title,
  ...recording.sessions.map((evening) => evening.title),
  campaign.past_session_title,
];

/**
 * Who said the lines J5's recording keeps — the transcript's own speaker
 * labels, since the fake lifts each quote from the line that holds it.
 * Published by J5's approval, so on the Highlights page only once an evening
 * of J5's has been approved (see `publishedSpeakers`).
 */
const RECORDED_SPEAKERS = [
  ...new Set(
    recording.highlights.quotes.map((quote) => {
      const line = recording.lines.find((l) => l.text.includes(quote));
      const track = recording.tracks.find((t) => t.key === line.who);
      // A player with a character is heard as the character (the speaker
      // legend's rule): Priya's lines are Ossian Vale's.
      return people[track.key]?.character ?? track.speaker_name;
    }),
  ),
];

/**
 * The recap as a reader should see it: the seed writes it with a wiki link in
 * it (`[[Evening tide|the evening tide]]`), and nothing outside the wiki
 * draws that markup (#1135), so the page carries the words, not the brackets.
 */
const PAST = canon.recaps.past.replace(/\[\[(?:[^\]|]*\|)?([^\]]*)\]\]/g, "$1");

/**
 * The first sentence, as `home_service.first_sentence` cuts it — the line a
 * card shows where the whole recap will not fit. Written out rather than
 * imported because the server's copy is Python, and kept this naive on
 * purpose: the fiction in `canon` is written so that the server's rule and an
 * honest reading of it cannot come apart.
 */
const firstLine = (recap) => `${recap.split(". ")[0]}.`;

/** The last sentence of a recap — visible only where the *whole* one is. */
const lastLine = (recap) => recap.split(". ").at(-1);

/**
 * The section a heading belongs to.
 *
 * `Doc`'s `Section` is a `<section>` with its title as the `<h2>` directly
 * inside it, and a `<section>` with no accessible name of its own has no role
 * to ask for — so the heading is found by role and name, as every other
 * locator in this suite is, and the block it titles is its parent. The
 * alternative is a class selector, which is the thing the suite does not do.
 */
const sectionOf = (page, name) =>
  page.getByRole("heading", { level: 2, name }).locator("..");

/**
 * The speakers J5's approvals have published by now: `RECORDED_SPEAKERS` if
 * any of its evenings is approved, none otherwise.
 *
 * The one count J6 cannot read off the fixture alone. J5 runs before J6 in
 * every project, and each project's J5 approves its own evening, so how many
 * are approved when this runs depends on which project it is and on whether
 * J5 got that far — and a J5 failure must not surface here as a count that is
 * off by two. So the server is asked whether they are approved, and the
 * fixture says what that publishes: who said the lines is still the fixture's.
 */
async function publishedSpeakers(page, campaignId) {
  const list = await page.request.get(`/api/campaigns/${campaignId}/sessions`);
  expect(list.ok()).toBe(true);
  const titles = new Set(recording.sessions.map((evening) => evening.title));
  for (const session of await list.json()) {
    if (!titles.has(session.title)) continue;
    const read = await page.request.get(`/api/sessions/${session.id}`);
    expect(read.ok()).toBe(true);
    if ((await read.json()).content_approved_at) return RECORDED_SPEAKERS;
  }
  return [];
}

test.describe("J6 a player finds out what happened", () => {
  test("Priya reads the recap, the highlights and the storyline", async ({
    page,
    signInAs,
    goVia,
    axe,
  }) => {
    // Five acts and a dozen axe scans in one test, which is most of a minute on
    // a phone even when the runner is idle (26–50 s across recent runs) and
    // over it when the runner is busy — twice in a row on #866, with every
    // step still moving. The config's minute is for a page; this is a journey,
    // and J1 and J2 have budgets of their own for the same reason.
    test.setTimeout(240_000);

    // One sign-in for the whole journey, and that is not tidiness: sign-in is
    // rate limited to 10/minute per client IP and every worker in the
    // container shares one, so a journey costs three sign-ins — one per
    // project — and a four-test journey would cost twelve (see fixtures.js).
    const priya = await signInAs("priya");
    expect(priya.name).toBe(people.priya.name);
    await expect(page).toHaveURL(/\/dashboard\b/);

    const main = page.getByRole("main").first();

    /* ── 1. The recap ────────────────────────────────────────────────────── */

    // Home already says what happened, in one line, before she has opened
    // anything: the card's Last time carries the session and the first
    // sentence of its recap. That is the promise this act follows through.
    const card = main
      .getByRole("article")
      .filter({
        has: page.getByRole("heading", { name: new RegExp(`^${campaign.name}\\b`) }),
      })
      .first();
    await expect(card.getByText("Last time")).toBeVisible();
    // By its number and its title both (#760, D86).
    await expect(card).toContainText(
      `Session ${campaign.past_session_number}, “${campaign.past_session_title}”`,
    );
    await expect(card).toContainText(firstLine(PAST));

    // Scanned here as well as in J2, which also starts on Home: the rule is a
    // scan on every page a journey *reaches*, not on every page somebody has
    // scanned once, and a journey that leant on another one's coverage would
    // go quiet the day that journey stopped looking.
    await axe();

    // And into the campaign by the card's own door, not by an address. The
    // whole point of the act is that a player who was not at the table last
    // week can find out what happened without being told where to look.
    await card.getByRole("link", { name: "Open campaign", exact: true }).press("Enter");
    await page.waitForURL(/\/campaigns\/[^/]+$/);
    const campaignId = new URL(page.url()).pathname.split("/")[2];

    // This week is the session that is coming, and under it the one that has
    // been. The heading is the session's title, and its number is the label
    // above it (#760, D86).
    await expect(
      page.getByRole("heading", { level: 1, name: campaign.next_session_title }),
    ).toBeVisible();
    await expect(
      page.getByText(`This week · Session ${campaign.next_session_number}`, { exact: true }),
    ).toBeVisible();

    const previously = sectionOf(page, "Previously on");
    await expect(previously).toBeVisible();
    // The *whole* recap, not the card's line: its last sentence is here too,
    // which is the difference between the section and the summary above it.
    await expect(previously).toContainText(PAST);
    await expect(previously).toContainText(lastLine(PAST));
    // No wiki markup anywhere on This week (#1135): not in the recap, not in
    // the "Last time" line beside it. The recap's [[Sister Quill]] is a real
    // link here, to the seeded table-visible page (D296); its
    // [[Evening tide|the evening tide]] names no page, so it is bare words.
    expect(await page.locator("body").innerText()).not.toContain("[[");
    await expect(previously.getByRole("link", { name: "Sister Quill", exact: true })).toHaveAttribute(
      "href",
      /\/campaigns\/[^/]+\/wiki\/[0-9a-f-]{36}$/,
    );
    await expect(previously.getByRole("link", { name: "the evening tide" })).toHaveCount(0);

    // …and the way to the rest of it. The aside's Last time is the same
    // session by a second door; a page that offered two doors to two different
    // evenings would be worse than one that offered none. Both lead to the
    // session's Read tab, which the journey follows below, once the recap's
    // failure state has been walked.
    const full = previously.getByRole("link", { name: "Read the full recap" });
    const recapHref = await full.getAttribute("href");
    expect(recapHref).toMatch(/^\/sessions\/[0-9a-f-]{36}$/);
    await expect(page.getByText("Last time")).toBeVisible();
    await expect(page.getByRole("link", { name: "Read the recap" })).toHaveAttribute(
      "href",
      recapHref,
    );
    // The campaign card at the foot is a *second* request (`GET
    // /api/campaigns/{id}`), so it is awaited before the scan rather than
    // after: see the note on the wiki front below — a scan that runs before
    // the slowest thing on the page has arrived certifies a page nobody will
    // ever see.
    await expect(page.getByText("About the campaign")).toBeVisible();

    await axe();

    // The recap is its own request and therefore its own failure (SE-006's
    // second state). Failing it for real is the only way to see in a browser
    // what a section boundary is *for*: the recap says so and offers a retry,
    // and every other thing on the page is still there. (The third state —
    // absent, because there is nothing to recap — renders nothing at all, so
    // there is no surface to walk: it is held by ThisWeek.test.jsx, which can
    // put a campaign with no played session on the page. Reaching it here
    // would mean a second campaign that exists only to have no history.)
    await page.route("**/api/sessions/*/shelf/cold-open", (route) => route.abort("failed"));
    await page.reload();
    await expect(page.getByText(/recap wouldn’t load/)).toBeVisible();
    await expect(page.getByText("The rest of this page is fine.")).toBeVisible();
    await expect(page.getByRole("button", { name: "Try again" })).toBeVisible();
    // Hiding an error is not hiding the recap, so Hide is not offered here.
    await expect(page.getByRole("button", { name: "Hide the recap" })).toHaveCount(0);
    // And the page carried on: the session, and the campaign at the foot of it.
    await expect(
      page.getByRole("heading", { level: 1, name: campaign.next_session_title }),
    ).toBeVisible();
    await expect(page.getByText("About the campaign")).toBeVisible();
    await axe();
    await page.unroute("**/api/sessions/*/shelf/cold-open");
    await page.reload();
    await expect(previously).toContainText(PAST);

    // ── Through the door: the Read tab (SESS-3) ──────────────────────────
    //
    // J6 used to stop here, because the page behind this link was the old
    // `SessionDetail.jsx`, which failed the scan on thirteen nodes — all of
    // them in a second wave of requests that landed inside axe's own
    // injection window, so whether a scan saw them was decided by how fast
    // the machine was. Lane 4 rebuilt it (#730), so Priya follows the link and
    // reads the whole of what happened, where it is kept.
    await previously.getByRole("link", { name: "Read the full recap" }).press("Enter");
    await page.waitForURL(new RegExp(`${recapHref}$`));
    await expect(
      page.getByRole("heading", { level: 1, name: campaign.past_session_title }),
    ).toBeVisible();
    // A player reads it and may talk about it: Read and Talk, and nothing of
    // the GM's — no Review (D27, IS-202).
    const sessionTabs = page.getByRole("navigation", { name: "This session" });
    await expect(sessionTabs.getByRole("link", { name: "Read" })).toBeVisible();
    await expect(sessionTabs.getByRole("link", { name: /^Talk\b/ })).toBeVisible();
    await expect(sessionTabs.getByRole("link", { name: /^Review\b/ })).toHaveCount(0);

    const happened = sectionOf(page, "What happened");
    await expect(happened).toContainText(PAST);
    // …and on the Read tab, in words rather than in brackets (#1135), with
    // the same link to the page this reader may open and none for the name
    // that has no page (D296).
    expect(await page.locator("body").innerText()).not.toContain("[[");
    await expect(happened.getByRole("link", { name: "Sister Quill", exact: true })).toHaveAttribute(
      "href",
      /\/campaigns\/[^/]+\/wiki\/[0-9a-f-]{36}$/,
    );
    await expect(happened.getByRole("link", { name: "the evening tide" })).toHaveCount(0);
    // Approved, by whom, and so final: the table is not asked about it (D96).
    await expect(happened).toContainText(
      new RegExp(`Approved by ${people.dana.name.split(" ")[0]} on `),
    );
    await expect(page.getByRole("group", { name: "Does this look right?" })).toHaveCount(0);

    // **Wait for the slowest thing before the scan.** The highlights are the
    // page's second wave — their own request, and a section that exists only
    // once it has answered (SE-113) — so their lines are what is waited for,
    // and then every `Busy` still loading (who was there, the notes).
    const readHighlights = sectionOf(page, "Highlights");
    for (const line of canon.highlights.filter((l) => l.session === "past")) {
      await expect(readHighlights).toContainText(line.text);
    }
    await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
    await axe();

    // Back the way she came, to the campaign.
    await page.goBack();
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}$`));
    await expect(previously).toContainText(PAST);

    /* ── 2. Highlights ───────────────────────────────────────────────────── */

    await goVia("Highlights", /\/highlights$/);
    await expect(page.getByRole("heading", { level: 1, name: "Highlights" })).toBeVisible();

    // A group per session, each headed by the session's own title.
    const earlier = sectionOf(page, campaign.earlier_session_title);
    const past = sectionOf(page, campaign.past_session_title);
    await expect(earlier).toBeVisible();
    await expect(past).toBeVisible();

    // Each line under the evening it was said in, and nowhere else.
    for (const line of canon.highlights) {
      const group = line.session === "earlier" ? earlier : past;
      const other = line.session === "earlier" ? past : earlier;
      await expect(group.getByText(line.text)).toBeVisible();
      await expect(other.getByText(line.text)).toHaveCount(0);
      await expect(group.getByText(line.speaker).first()).toBeVisible();
    }

    // **The date is the session's, not the day the line was kept.** The quotes
    // were filed by the seed minutes ago and the sessions were played one and
    // two weeks back, so printing `created_at` — the mistake the page exists
    // not to make — would say today under both headings, and say the same
    // thing under both. Asked of the browser, because this is the reader's own
    // locale rendering the reader's own zone and Node's need not agree. (A run
    // that straddles midnight would weaken this one comparison rather than
    // break it; the two headings differing from *each other* does not care.)
    const today = await page.evaluate(() =>
      new Date().toLocaleDateString(undefined, {
        weekday: "short",
        day: "numeric",
        month: "short",
      }),
    );
    const dateUnder = async (title) => {
      const heading = page.getByRole("heading", { level: 2, name: title });
      const whole = ((await heading.textContent()) ?? "").replace(/\s+/g, " ").trim();
      return whole.replace(title, "").trim();
    };
    const pastDay = await dateUnder(campaign.past_session_title);
    const earlierDay = await dateUnder(campaign.earlier_session_title);
    expect(pastDay, "the session's date is drawn under its heading").not.toBe("");
    expect(pastDay, "a group is dated from its session, not from when the line was kept").not.toBe(today);
    expect(earlierDay).not.toBe(today);
    expect(earlierDay, "two sessions a week apart are two different days").not.toBe(pastDay);

    // The filter's choices come from the *unfiltered* answer (CA-228) — Anyone
    // and everybody who has ever said anything here: the canon's speakers, and
    // J5's once one of its evenings is approved, which publishes their lines.
    const saidBy = page.getByRole("combobox", { name: "Said by" });
    const speakers = [
      ...new Set([
        ...canon.highlights.map((line) => line.speaker),
        ...(await publishedSpeakers(page, campaignId)),
      ]),
    ];
    await expect(saidBy.getByRole("option")).toHaveCount(speakers.length + 1);
    for (const speaker of speakers) {
      await expect(saidBy.getByRole("option", { name: speaker, exact: true })).toHaveCount(1);
    }

    // Ossian spoke in both evenings, so filtering by him must leave **both**
    // groups standing: the grouping is the page and a filter that flattened it
    // into a list would have lost the thing it is for.
    await saidBy.selectOption("Ossian Vale");
    await expect(sectionOf(page, campaign.earlier_session_title)).toBeVisible();
    await expect(sectionOf(page, campaign.past_session_title)).toBeVisible();
    for (const line of canon.highlights) {
      const shown = line.speaker === "Ossian Vale";
      await expect(page.getByText(line.text)).toHaveCount(shown ? 1 : 0);
    }
    // …and the choices did not shrink to the answer in hand. Filtering by the
    // thing you are filtering with is the classic way to lose it: Sister Quill
    // said nothing in the evening Ossian is still in, and she must still be
    // there to be picked.
    await expect(saidBy.getByRole("option")).toHaveCount(speakers.length + 1);

    // One speaker, one evening: the group that has nothing of hers goes rather
    // than standing empty.
    await saidBy.selectOption("Sister Quill");
    await expect(sectionOf(page, campaign.earlier_session_title)).toBeVisible();
    await expect(
      page.getByRole("heading", { level: 2, name: campaign.past_session_title }),
    ).toHaveCount(0);

    await saidBy.selectOption("");
    await expect(sectionOf(page, campaign.past_session_title)).toBeVisible();

    await axe();

    /* ── 3. Storyline ────────────────────────────────────────────────────── */

    await goVia("Storyline", /\/storyline$/);
    await expect(page.getByRole("heading", { level: 1, name: "Storyline" })).toBeVisible();

    // D47 in one assertion: **two** things, not four. The generated story and
    // the milestone rail used to share this page with a journal of everyone's
    // notes and a Wiki tab; the journal has gone to the sessions and the wiki
    // pieces went back to the wiki.
    await expect(page.getByRole("heading", { level: 2 })).toHaveCount(2);
    const story = sectionOf(page, "The story");
    const timeline = sectionOf(page, "The timeline");

    // The story is written from the recaps, a chapter to a session, and it
    // says so at the foot rather than claiming to be anybody's prose.
    await expect(story.getByRole("heading", { level: 3 })).toHaveCount(PLAYED.length);
    await expect(story).toContainText(campaign.earlier_session_title);
    await expect(story).toContainText(campaign.past_session_title);
    await expect(story).toContainText(canon.recaps.earlier);
    await expect(story).toContainText(PAST);
    await expect(story).toContainText("Written from the recaps");

    // The way round it (D110): every chapter, and the jump to the timeline,
    // which the owner asked for at every width. Followed from the keyboard,
    // so the keyboard project walks it too, and it lands on the timeline.
    const chapterList = page.getByRole("navigation", { name: "Chapters" });
    await expect(chapterList.getByRole("link", { name: /^Chapter \d+: / })).toHaveCount(
      PLAYED.length,
    );
    const jump = chapterList.getByRole("link", { name: "Jump to the timeline" });
    await jump.focus();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("heading", { level: 2, name: "The timeline" })).toBeInViewport();

    // Nothing on this page is a player's to write, and D36 says a target is
    // drawn only where it would work — so none of the GM's three is drawn.
    for (const gmOnly of ["Edit", "Add a chapter", "Rewrite it all…", "Add a milestone"]) {
      await expect(page.getByRole("button", { name: gmOnly })).toHaveCount(0);
    }

    // The timeline is one read of three kinds of thing: the evenings, the
    // GM's milestone, and the wiki's own dates.
    const rows = timeline.getByRole("listitem");
    const publicEvents = canon.wiki.events.filter((e) => e.visibility === "public");
    const hidden = canon.wiki.events.filter((e) => e.visibility !== "public");
    await expect(rows).toHaveCount(PLAYED.length + 1 + publicEvents.length);

    // Newest first, and the ordering is the seed's rather than the clock's:
    // Session 2 was played a week after Session 1, so it is above it — and
    // above J5's Session 4 too, which was played between them.
    await expect(rows.first()).toContainText(campaign.past_session_title);
    await expect(rows.filter({ hasText: campaign.earlier_session_title })).toHaveCount(1);
    // The same date the Highlights page printed under the same session — two
    // surfaces agreeing about one evening. They would disagree if either had
    // reached for the row's own `created_at` instead.
    await expect(rows.first()).toContainText(pastDay);

    await expect(rows.filter({ hasText: canon.milestone.title })).toHaveCount(1);
    for (const event of publicEvents) {
      const row = rows.filter({ hasText: event.title });
      await expect(row).toHaveCount(1);
      // A wiki line says which page it came from and which chapter that page
      // is in — "From Sister Quill's page, People" (the apostrophe is the
      // typographic one the product prints, hence the pattern).
      await expect(row).toContainText(
        new RegExp(`From ${canon.wiki.title}.s page, People`),
      );
    }

    // **The leak.** A timeline event carries a visibility and the server
    // filters it by the reader. Priya is a player and owns nothing here, so
    // neither the GM's event nor the entry's private one may reach her — and
    // "may not reach her" is a statement about the answer, not about the page,
    // so it is asserted against both.
    for (const event of hidden) {
      await expect(
        page.getByText(event.title),
        `a ${event.visibility} timeline event was drawn to a player`,
      ).toHaveCount(0);
      await expect(page.getByText(event.details)).toHaveCount(0);
    }
    const answer = await page.request.get(
      `/api/campaigns/${campaignId}/timeline?kinds=session,milestone,wiki`,
    );
    expect(answer.ok(), "a member may read her campaign's timeline").toBe(true);
    const served = await answer.text();
    for (const event of hidden) {
      expect(
        served,
        `a ${event.visibility} timeline event was served to a player — this is the leak, ` +
          "not the page drawing it",
      ).not.toContain(event.title);
    }
    for (const event of publicEvents) {
      expect(served).toContain(event.title);
    }

    // Four buttons, four views of one answer: the whole list is fetched once
    // and narrowed in the browser, so pressing one cannot fail and cannot
    // lose the rest.
    const show = page.getByRole("group", { name: "Show" });
    await expect(show.getByRole("button", { name: "Everything", pressed: true })).toBeVisible();

    await show.getByRole("button", { name: "Milestones" }).press("Enter");
    await expect(rows).toHaveCount(1);
    await expect(rows.first()).toContainText(canon.milestone.title);

    await show.getByRole("button", { name: "From the wiki" }).press("Enter");
    await expect(rows).toHaveCount(publicEvents.length);

    await show.getByRole("button", { name: "Sessions" }).press("Enter");
    await expect(rows).toHaveCount(PLAYED.length);
    await expect(rows.first()).toContainText(campaign.past_session_title);

    await show.getByRole("button", { name: "Everything" }).press("Enter");
    await expect(rows).toHaveCount(PLAYED.length + 1 + publicEvents.length);

    // A player's timeline is read-only all the way down: `editable` is the
    // server's answer and every row here is false, so no row grew a control.
    await expect(timeline.getByRole("button", { name: "Remove" })).toHaveCount(0);
    await expect(timeline.getByRole("button", { name: "Edit" })).toHaveCount(0);

    await axe();

    /* ── 4. What was said about it afterwards (lane 7, #733) ─────────────── */
    //
    // The board, the thread and the session's Talk tab, all seeded
    // (`canon.talk`) and only read. What Priya must **not** be handed is the
    // GMs-only thread about the same session and Dana's note for GMs inside
    // the thread Priya asked: the journey's leak check, on the page and in the
    // answers behind it. The backend's crawl test is the thorough one.
    const talk = canon.talk;
    const loading = page.getByRole("status").filter({ hasText: /^Loading/ });

    // By a pattern: the entry carries a count when something is new for her.
    await goVia(/^Discussions\b/, /\/discussions$/);
    await expect(page.getByRole("heading", { level: 1, name: "Discussions" })).toBeVisible();
    const asked = page.getByRole("listitem").filter({ hasText: talk.question.title });
    await expect(asked).toHaveCount(1);
    // Answered, and about Session 2 — said on the row.
    await expect(asked).toContainText("Answered");
    await expect(asked).toContainText(`Session ${campaign.past_session_number}`);
    await expect(page.getByText(talk.gm_thread.title)).toHaveCount(0);
    await expect(loading).toHaveCount(0);
    await axe();

    const board = await page.request.get(`/api/campaigns/${campaignId}/discussions`);
    expect(board.ok(), "a member may read her campaign's board").toBe(true);
    expect(
      await board.text(),
      "a GMs-only thread was served to a player — this is the leak, not the page drawing it",
    ).not.toContain(talk.gm_thread.title);

    await asked.getByRole("link", { name: talk.question.title }).press("Enter");
    await page.waitForURL(/\/discussions\/[0-9a-f-]{36}$/);
    const threadId = new URL(page.url()).pathname.split("/").at(-1);
    await expect(page.getByRole("heading", { level: 1, name: talk.question.title })).toBeVisible();
    // Oldest first: her question, then Dana's reply, which is the answer.
    const posts = page.getByRole("article");
    await expect(posts).toHaveCount(2);
    await expect(posts.nth(0)).toContainText(talk.question.body);
    await expect(posts.nth(1)).toContainText(talk.question.answer);
    await expect(posts.nth(1).getByText("The answer", { exact: true })).toBeVisible();
    await expect(page.getByText(talk.gm_note)).toHaveCount(0);
    const thread = await page.request.get(`/api/discussions/${threadId}`);
    expect(thread.ok()).toBe(true);
    expect(
      await thread.text(),
      "a note for GMs was served to a player inside the thread she asked",
    ).not.toContain(talk.gm_note);
    await expect(loading).toHaveCount(0);
    await axe();

    // By the thread's own "on Session 2" to the session, and its Talk tab.
    await page
      .getByRole("main")
      .getByRole("link", { name: `Session ${campaign.past_session_number}`, exact: true })
      .press("Enter");
    await page.waitForURL(new RegExp(`${recapHref}$`));
    await page
      .getByRole("navigation", { name: "This session" })
      .getByRole("link", { name: /^Talk\b/ })
      .press("Enter");
    await page.waitForURL(new RegExp(`${recapHref}/talk$`));
    const onTalk = page.getByRole("region", { name: "Talk" });
    await expect(onTalk.getByRole("link", { name: talk.question.title })).toBeVisible();
    await expect(page.getByText(talk.gm_thread.title)).toHaveCount(0);
    await expect(loading).toHaveCount(0);
    await axe();

    // What the table has agreed, which every member reads: a line and a veil,
    // and for a player no queue — only the way to add to it.
    await goVia("Table rules & safety", /\/safety$/);
    await expect(
      page.getByRole("heading", { level: 1, name: "Table rules & safety" }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: /^Lines/ }).locator("..")).toContainText(
      talk.line,
    );
    await expect(page.getByRole("heading", { level: 2, name: /^Veils/ }).locator("..")).toContainText(
      talk.veil,
    );
    await expect(page.getByRole("heading", { name: /Waiting for you/ })).toHaveCount(0);
    await expect(page.getByText("Suggest something, anonymously")).toBeVisible();
    await expect(loading).toHaveCount(0);
    await axe();

    /* ── 5. The wiki (lane 8, #734) ─────────────────────────────────────────── */
    //
    // The brief's J6 is "recap, wiki, highlights", on lane 8's pages now: the
    // front page and its search (WIKI-1), an article (WIKI-3), a group
    // (WIKI-2), the quest log (WIKI-13), the party (WIKI-12) and Handouts
    // (WIKI-14). Every page is rendered for Priya by the server; what this act
    // proves is what arrives. Scenery: `canon.wiki` and `canon.wiki_scenery`.
    const scenery = canon.wiki_scenery;

    await goVia("Front page & search", /\/wiki$/);

    // The wiki's own search box, scoped to the wiki and the rules
    // (`useWikiSearch.js`) — never the app bar's wider one.
    const search = page.getByRole("searchbox", { name: "Search the wiki and the rules" });
    await expect(search).toBeVisible();
    // The front page waits on one fetch before it draws anything, so "Browse
    // by group" on screen means it has settled.
    await expect(page.getByRole("heading", { name: "Browse by group" })).toBeVisible();
    await axe();

    // A result is a button whose name is its title and its one-line summary.
    // The GM-only page that mentions her is never among them.
    await search.fill(canon.wiki.title);
    // The page *called* that, not one whose line quotes the name: its button
    // starts with the title. It is also the first result (#1020: the page a
    // search names comes before the pages that mention it); the order itself
    // is tested in the backend (`tests/test_search_ranking.py`).
    const hit = page.getByRole("button", {
      name: new RegExp(`^${canon.wiki.title.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`),
    });
    await expect(hit.first()).toBeVisible();
    await expect(page.getByRole("button", { name: scenery.gm_page.title })).toHaveCount(0);
    await hit.first().press("Enter");
    await page.waitForURL(/\/wiki\/[0-9a-f-]{36}$/);

    // The page as a player reads it: the table's text and her block for
    // Ossian are there; the GM's block never reached her.
    await expect(page.getByRole("heading", { level: 1, name: canon.wiki.title })).toBeVisible();
    await expect(page.getByText(canon.wiki.body)).toBeVisible();
    await expect(page.getByText(canon.wiki.for_block)).toBeVisible();
    await expect(
      page.getByText(canon.wiki.gm_block),
      "a GM's block was sent to a player",
    ).toHaveCount(0);
    // The same rule for the page's own timeline as for the Storyline's (act 3).
    for (const event of publicEvents) {
      await expect(page.getByText(event.title)).toBeVisible();
    }
    for (const event of hidden) {
      await expect(
        page.getByText(event.title),
        `a ${event.visibility} event was drawn on the article a player is reading`,
      ).toHaveCount(0);
    }
    // Mentioned in: the page that links to hers.
    await expect(page.getByRole("link", { name: scenery.linking_page.title }).first()).toBeVisible();
    await axe();

    // From inside an article, the Contents still reaches a group (#734's
    // first comment: on a phone it could not).
    await goVia("People", /\/wiki\/g\/People$/);
    await expect(page.getByRole("link", { name: canon.wiki.title }).first()).toBeVisible();
    await axe();

    // The quest log, and a quest's page: the objective the table knows, and
    // not the GM's.
    await goVia("Quests", /\/wiki\/quests$/);
    const quest = page.getByRole("link", { name: scenery.quest.title });
    await expect(quest).toBeVisible();
    await axe();
    await quest.press("Enter");
    await page.waitForURL(/\/wiki\/[0-9a-f-]{36}$/);
    await expect(page.getByText(scenery.quest.visible)).toBeVisible();
    await expect(page.getByText(scenery.quest.hidden), "a GM-only objective reached a player").toHaveCount(0);

    // The party: what Ossian carries.
    await goVia("The party", /\/wiki\/party$/);
    await expect(page.getByText(scenery.carry.name).first()).toBeVisible();
    await axe();

    // Handouts: the one shown to her alone, marked so, and not the one the GM
    // has not shown anyone.
    const [shown, unshown] = scenery.handouts;
    await goVia("Handouts", /\/wiki\/handouts$/);
    const mine = page.getByRole("listitem").filter({ hasText: shown.title }).first();
    await expect(mine).toBeVisible();
    await expect(mine.getByText("Only you")).toBeVisible();
    await expect(page.getByText(unshown.title)).toHaveCount(0);
    await axe();
  });
});

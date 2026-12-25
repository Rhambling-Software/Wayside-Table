// J5 — after the session: the checklist, the transcript and summary review,
// approval (#730, lane 4; docs/design/v4.5.0-build-plan.md §4).
//
// The brief's "after the session" in two people's hands. Dana (GM) is told on
// Home that a transcript is waiting, opens the Review tab, reads what is still
// to do and what the table said, corrects the events the summary was written
// from, rewrites it, changes her mind and puts the first version back, and
// approves it — one question naming every consequence (D95), and the first
// time the summary reaches Discord (D96). Priya (player) reads the summary
// before that, answers "Does this look right?", and reads it again once it is
// approved and its highlights are published.
//
// **Every project reviews an evening of its own.** Approving, striking,
// rewording and rewriting all change the session, and the three projects share
// one database and run one after another — so the seed records three evenings
// (`recording.sessions` in identities.json, keyed by project: Sessions 4, 5
// and 6) and each project takes its own. That is the only arrangement in which
// a failure half way through one project cannot leave the next one reviewing
// something already approved.
//
// Two people take turns, so each has a browser of their own (`openAs`), signed
// in once for the whole journey — as J2's lane 4 half does, and for the same
// reason: every sign-in costs one of the limiter's ten a minute, three times
// over. One conversation in serial steps: a later step has nothing to say if
// an earlier one failed.
//
// **Then the wiki run.** Approving starts the search for suggested wiki
// updates (#610). The fake finds one new page and one update to a page the
// seed has (`recording.wiki_suggestion`, `wiki_update`); the journey follows
// the checklist's row to lane 8's Suggested wiki updates (#734), adds the new
// page, reads the update merged into its page as a draft (WIKI-9), and
// approves it — scanning each page on the way, as J5 could not while the old
// suggestions page failed the contrast check.

import { test, expect, campaign, people, recording, openAs, axe as scan } from "./fixtures.js";

const DANA = people.dana.name.split(" ")[0];

/** The events the fake extracts, by what they are to this journey. */
const BEATS = {
  // Struck: the beat whose paragraph must leave the rewritten summary.
  struck: recording.beats.find((b) => b.cite === "tin box sealed with the harbour master's wax"),
  // Reworded: the new words become that paragraph instead.
  reworded: recording.beats.find((b) => b.cite === "leave by the water gate"),
  // The one that cites a second no line starts on (IS-240).
  invented: recording.beats.find((b) => b.cite === null),
  // SE-070's: the table's own business, folded away from the story.
  tableNote: recording.beats.find((b) => b.type === "table_admin"),
};
/** Every paragraph the first version is written from: each event that verifies. */
const FIRST_RECAP = recording.beats.filter((b) => b.cite && b.recap).map((b) => b.recap);
const REWORDING =
  "Ossian pocketed the four pages, and the party slipped out through the water gate as the tide began to turn.";
/** Highlights the fake picks out: each a draft until the summary is approved. */
const HIGHLIGHT_COUNT = recording.highlights.quotes.length + recording.highlights.moments.length;

test.describe("J5 after the session", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  /** @type {{context: any, page: any, person: any}} */
  let dana;
  /** @type {{context: any, page: any, person: any}} */
  let priya;
  /** This project's evening: `{ project, title, number, days_ago }`. */
  let evening;
  let session;
  let label;
  let campaignId;

  test.beforeAll(async ({ browser }, testInfo) => {
    evening = recording.sessions.find((s) => s.project === testInfo.project.name);
    expect(evening, `identities.json has no recorded evening for ${testInfo.project.name}`).toBeTruthy();
    label = `Session ${evening.number}`;

    dana = await openAs(browser, testInfo, "dana");
    priya = await openAs(browser, testInfo, "priya");

    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === campaign.name)?.id;
    expect(campaignId, "the seeded campaign is Dana's").toBeTruthy();
    const sessions = await api(dana.page, "GET", `/api/campaigns/${campaignId}/sessions`);
    session = sessions.find((s) => s.title === evening.title);
    expect(session, `the seed recorded ${evening.title}`).toBeTruthy();
    expect(session.number).toBe(evening.number);
  });

  test.afterEach(async () => {
    // The two pages are not the fixture's `page`, so Playwright's own failure
    // screenshot does not see them. A red run says what each person saw.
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

  /* ── Priya, before it is approved ──────────────────────────────────────── */

  test("Priya reads the summary before Dana has approved it, and says it looks right", async () => {
    const project = test.info().project.name;
    const page = priya.page;

    // She was told: the recap's bell row is hers, and goes to the session.
    // Asked of the answer behind the bell rather than by paging the panel —
    // the other journeys have filled it by now, and which page of twenty a
    // row lands on is their business, not this one's.
    const bell = await api(page, "GET", "/api/me/notifications?limit=50");
    const told = (bell.items ?? []).find((n) => new RegExp(`^${label}.s recap is ready$`).test(n.what));
    expect(told, `Priya was told ${label}'s recap is ready`).toBeTruthy();
    expect(told.href).toBe(`/sessions/${session.id}`);

    const reads = readReads(page, session.id);
    await page.goto(told.href);
    await reads;

    await expect(page.getByRole("heading", { level: 1, name: evening.title })).toBeVisible();
    // A player has Read and Talk, and never the GM's Review (D27, IS-202).
    await expectPlayersTabs(page);

    const happened = sectionOf(page, "What happened");
    for (const paragraph of FIRST_RECAP) await expect(happened).toContainText(paragraph);
    await expect(happened).toContainText(recording.whats_next);
    // It says it is not approved yet, without pretending it is final (D96).
    await expect(happened).toContainText(`${DANA} hasn’t approved it yet.`);
    // Highlights are drafts until then, and a player is handed none (SE-113).
    await expect(page.getByRole("heading", { level: 2, name: "Highlights" })).toHaveCount(0);

    // Does this look right? — hers to answer while it waits for Dana.
    const looks = page.getByRole("group", { name: "Does this look right?" });
    await expect(looks).toBeVisible();
    await settled(page);
    await scan(page);

    const accurate = looks.getByRole("button", { name: "Accurate" });
    await activate(project, accurate);
    await expect(accurate).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByText(`Answer saved. ${DANA} sees it before approving.`)).toBeVisible();

    // Review is the GM's: the address sends her back to Read.
    await page.goto(`/sessions/${session.id}/review`);
    await page.waitForURL(new RegExp(`/sessions/${session.id}$`));
    await expect(page.getByRole("heading", { level: 1, name: evening.title })).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "Still to do" })).toHaveCount(0);
    // And her answer was kept, not just drawn.
    await expect(
      page.getByRole("group", { name: "Does this look right?" }).getByRole("button", { name: "Accurate" }),
    ).toHaveAttribute("aria-pressed", "true");
  });

  /* ── Dana: Home, then Review ───────────────────────────────────────────── */

  test("Dana is told on Home, and Review says what is still to do and what the table said", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    await page.goto("/dashboard");
    const home = page.getByRole("main").first();
    const row = needsYou(home, "A transcript to review", `${label} · ${campaign.name}`);
    await expect(row).toHaveCount(1);

    const reads = reviewReads(page, session.id);
    await activate(project, row.getByRole("link", { name: "Review" }));
    await page.waitForURL(new RegExp(`/sessions/${session.id}/review$`));
    await reads;

    // Read | Review, and this is Review (D27).
    const tabs = page.getByRole("navigation", { name: "This session" });
    await expect(tabs.getByRole("link", { name: /^Review/ })).toHaveAttribute("aria-current", "page");
    await expect(tabs.getByRole("link", { name: /^Read/ })).toBeVisible();

    // ── Still to do: five rows, as the seed left them ─────────────────────
    const todo = sectionOf(page, "Still to do");
    const rows = todo.getByRole("listitem");
    await expect(rows).toHaveCount(5);
    await expectRow(rows, "Transcript & summary", "Waiting for you", "Ready for you to look over");
    await expectRow(rows, "Suggested wiki updates", "No record", "Not looked for yet");
    await expectRow(rows, "Campaign storyline", "Done");
    await expectRow(rows, "Next-session titles", "Done");
    await expectRow(rows, "Recap email", "Skipped");

    // ── The recording: its state, and what the table said (D96) ─────────
    const rec = sectionOf(page, "The recording");
    await expect(rec).toContainText("Ready for you to look over");
    // Priya's "Accurate", counted.
    await expect(rec.getByText("From the table:")).toBeVisible();
    await expect(rec).toContainText("1 says it looks right");
    // D95: approving will bin the audio, so the one Approve sits here.
    await expect(rec.getByRole("button", { name: "Approve session…" })).toBeVisible();
    await expect(sectionOf(page, "The summary").getByRole("button", { name: "Approve…" })).toHaveCount(0);

    await reviewSettled(page);
    await scan(page);

    // ── The full transcript ──────────────────────────────────────────────
    const fold = page.locator("summary").filter({ hasText: "The full transcript" });
    await fold.press("Enter");
    const transcript = page.getByRole("list").filter({ hasText: recording.lines[0].text });
    for (const line of recording.lines) {
      await expect(transcript.getByText(line.text)).toBeVisible();
    }
    // Priya's voice is a member's, so her pronouns ride beside it.
    const hers = transcript.getByRole("listitem").filter({ hasText: recording.lines[1].text });
    await expect(hers).toContainText(people.priya.pronouns);
    await scan(page);
  });

  test("Dana strikes one event and rewords another, and a reload keeps both (D31)", async () => {
    const project = test.info().project.name;
    const page = dana.page;
    const events = sectionOf(page, "The events it was built from");

    const extracted = recording.beats.length;
    await expect(events).toContainText(
      `${extracted} events checked against the transcript · 1 didn’t match the transcript`,
    );

    // The one that did not check out is listed where it falls, with why.
    const invented = eventRow(events, BEATS.invented.summary);
    await expect(invented).toContainText("Didn’t pass the check:");

    // The table's own business is folded away from the story (SE-070).
    await expect(eventRow(events, BEATS.tableNote.summary)).toBeHidden();
    await events.locator("summary").filter({ hasText: "1 table note" }).press("Enter");
    await expect(eventRow(events, BEATS.tableNote.summary)).toBeVisible();

    // ── Strike ───────────────────────────────────────────────────────────
    const struck = eventRow(events, BEATS.struck.summary);
    await activate(project, struck.getByRole("button", { name: /^Strike the event at / }));
    await expect(struck).toContainText("Struck");
    await expect(struck.getByRole("button", { name: /^Undo the strike, at / })).toBeVisible();

    // ── Reword ───────────────────────────────────────────────────────────
    const reworded = eventRow(events, BEATS.reworded.summary);
    await activate(project, reworded.getByRole("button", { name: /^Reword the event at / }));
    const box = page.getByRole("textbox", { name: /^The event at .*, reworded$/ });
    await expect(box).toBeFocused();
    await box.fill(REWORDING);
    await expect(page.getByText(`${REWORDING.length} of 500`)).toBeVisible();
    // Someone is added to the event from the keyboard, as a name (#1190).
    const people = page.getByRole("combobox", { name: /^Add someone to the event at / });
    await people.focus();
    await page.keyboard.type("Hob");
    await expect(page.getByRole("option", { name: /Hob/ }).first()).toBeVisible();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("button", { name: /^Remove Hob/ })).toBeVisible();
    // The editor, open, is scanned as it is.
    await scan(page);
    await activate(project, page.getByRole("button", { name: "Save the correction" }));
    const rewordedNow = eventRow(events, REWORDING);
    await expect(rewordedNow).toContainText("Reworded");
    await expect(rewordedNow).toContainText("Hob");

    // ── Saved as they were made ──────────────────────────────────────────
    const banner = page.getByText("2 changes waiting to be applied");
    await expect(banner).toBeVisible();
    await expect(
      page.getByText(/^Saved as you made them\. They.ll still be here if you close this\./),
    ).toBeVisible();

    const reads = reviewReads(page, session.id);
    await page.reload();
    await reads;
    await expect(banner).toBeVisible();
    // Found on arrival now, so it says when rather than "as you made them".
    await expect(page.getByText(/^Made (this morning|this afternoon|this evening|yesterday)\./)).toBeVisible();
    await expect(eventRow(events, BEATS.struck.summary)).toContainText("Struck");
    await expect(eventRow(events, REWORDING)).toContainText("Reworded");
    await reviewSettled(page);
    await scan(page);
  });

  test("Dana rewrites the summary from the events, then puts the first version back (D51)", async () => {
    const project = test.info().project.name;
    const page = dana.page;
    const summary = sectionOf(page, "The summary");

    // ── Rewrite, from the banner ─────────────────────────────────────────
    await activate(project, page.getByRole("button", { name: "Rewrite the summary" }));
    const ask = page.getByRole("dialog", { name: "Rewrite the summary from the corrected events?" });
    await expect(ask).toBeVisible();
    await expect(ask).toContainText("Your 2 changes are applied.");
    await scan(page);
    await activate(project, ask.getByRole("button", { name: "Rewrite it" }));
    await expect(ask).toBeHidden();

    // Done once the worker has written it and the page has seen it.
    await expect(page.getByText("2 changes applied")).toBeVisible({ timeout: 60_000 });
    await expect(summary.getByText("Rewritten from the corrected events")).toBeVisible();
    // The struck event's paragraph is gone, and the reworded one says the new
    // words — the fake writes the recap from the events it is handed.
    await expect(summary).not.toContainText(BEATS.struck.recap);
    await expect(summary).toContainText(REWORDING);
    await expect(summary).not.toContainText(BEATS.reworded.recap);

    // ── Versions: two ────────────────────────────────────────────────────
    const versionsFold = summary.locator("summary").filter({ hasText: "Versions" });
    await expect(versionsFold).toContainText("2 · any can be put back");
    await versionsFold.press("Enter");
    const versions = summary.getByRole("listitem").filter({ has: page.getByText(/^(Rewritten|From the recording)/) });
    await expect(versions).toHaveCount(2);
    const rewrite = versions.filter({ hasText: "Rewritten after 2 corrections" });
    const first = versions.filter({ hasText: "From the recording" });
    await expect(rewrite).toContainText("Showing");
    await reviewSettled(page);
    await scan(page);

    // ── Put the first one back ───────────────────────────────────────────
    await activate(project, first.getByRole("button", { name: "Put this one back" }));
    const putBack = page.getByRole("dialog", { name: /^Put back the version from the recording from / });
    await expect(putBack).toBeVisible();
    await expect(putBack).toContainText("It replaces the summary you have now, which stays in Versions.");
    await scan(page);
    await activate(project, putBack.getByRole("button", { name: "Put it back" }));
    await expect(putBack).toBeHidden();

    // The first version's text, all of it, and none of the rewrite's.
    for (const paragraph of FIRST_RECAP) await expect(summary).toContainText(paragraph);
    await expect(summary).toContainText(recording.whats_next);
    await expect(summary).not.toContainText(REWORDING);
    // And the rewrite is still there to go back to.
    await expect(summary.locator("summary").filter({ hasText: "Versions" })).toContainText(
      "any can be put back",
    );
    await expect(versions.filter({ hasText: "Rewritten after 2 corrections" })).toHaveCount(1);
  });

  /* ── Approval (D95, D96) ───────────────────────────────────────────────── */

  test("Dana approves it: one question, the first Discord post, and Needs you lets go", async ({
    botRequests,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const rec = sectionOf(page, "The recording");

    await activate(project, rec.getByRole("button", { name: "Approve session…" }));
    const ask = page.getByRole("dialog", { name: "Approve this session?" });
    await expect(ask).toBeVisible();
    // Every consequence, in its real numbers: the bin, the post, the
    // highlights, the wiki run — and the question the table stops being asked.
    await expect(ask.getByText(/^The audio moves to the trash\. You can restore it for \d+ days?, then Wayside Table deletes it permanently\. The transcript and the summary stay\.$/)).toBeVisible();
    await expect(
      ask.getByText(
        `The summary is posted to Discord and its ${HIGHLIGHT_COUNT} highlights are published to the players.`,
      ),
    ).toBeVisible();
    await expect(ask.getByText("Wayside Table starts looking for suggested wiki updates from it.")).toBeVisible();
    await expect(ask.getByText("Players are no longer asked whether it looks right.")).toBeVisible();
    await scan(page);

    await activate(project, ask.getByRole("button", { name: "Approve and post" }));
    await expect(ask).toBeHidden();

    // The recording is in the trash now, and the checklist's first row is done.
    await expect(rec).toContainText("Approved. The recording is in the trash", { timeout: 15_000 });
    const rows = sectionOf(page, "Still to do").getByRole("listitem");
    await expectRow(rows, "Transcript & summary", "Done", "Approved ");
    await expect(sectionOf(page, "The summary").getByRole("button", { name: "Withdraw approval" })).toBeVisible();

    // The invisible half: the first time this summary reaches Discord (D96) —
    // exactly once, because processing posted nothing.
    await expect
      .poll(async () => approvals(await botRequests("stream:qb:bot:events"), session.id), {
        message: "the bot should be asked to post the approved summary",
        timeout: 30_000,
      })
      .toBe(1);

    // ── Suggested wiki updates: started by the approval (#610) ───────────
    // Queued or running now. It takes a minute at least — the run waits a
    // fixed sixty seconds for its match tasks before it consolidates — so it
    // is followed at the end of the journey rather than waited for here.
    const lore = rows.filter({ hasText: "Suggested wiki updates" });
    await expect(lore).not.toContainText("Not looked for yet");
    await expect(lore).toContainText(/Queued|Running…|Done/);
    await reviewSettled(page);
    await scan(page);

    // Needs you lets go of it.
    await page.goto("/dashboard");
    const home = page.getByRole("main").first();
    await expect(home.getByRole("heading", { name: "Your campaigns" })).toBeVisible();
    await expect(needsYou(home, "A transcript to review", `${label} · ${campaign.name}`)).toHaveCount(0);
  });

  test("Dana withdraws the approval and approves again", async ({ botRequests }) => {
    const project = test.info().project.name;
    const page = dana.page;

    const reads = reviewReads(page, session.id);
    await page.goto(`/sessions/${session.id}/review`);
    await reads;
    const summary = sectionOf(page, "The summary");

    await activate(project, summary.getByRole("button", { name: "Withdraw approval" }));
    const ask = page.getByRole("dialog", { name: "Withdraw approval?" });
    await expect(ask).toBeVisible();
    await activate(project, ask.getByRole("button", { name: "Withdraw approval" }));
    await expect(ask).toBeHidden();
    await expect(sectionOf(page, "The recording")).toContainText("Ready for you to look over");

    // Waiting for her again, on Home — with the audio already in the bin.
    await page.goto("/dashboard");
    const home = page.getByRole("main").first();
    await expect(needsYou(home, "A transcript to review", `${label} · ${campaign.name}`)).toHaveCount(1);

    const again = reviewReads(page, session.id);
    await page.goto(`/sessions/${session.id}/review`);
    await again;
    // The audio has gone to the bin already, so the one Approve is under the
    // summary now, and the question has no bin to name — nor a wiki run to
    // start, since one has been.
    await expect(sectionOf(page, "The recording").getByRole("button", { name: "Approve session…" })).toHaveCount(0);
    await activate(project, summary.getByRole("button", { name: "Approve…" }));
    const second = page.getByRole("dialog", { name: "Approve this session?" });
    await expect(second).toBeVisible();
    await expect(second.getByText(/The audio moves to the bin/)).toHaveCount(0);
    await expect(second.getByText(/suggested wiki updates/)).toHaveCount(0);
    await expect(second.getByText(/^The summary is posted to Discord/)).toBeVisible();

    await activate(project, second.getByRole("button", { name: "Approve and post" }));
    await expect(second).toBeHidden();
    await expect(sectionOf(page, "The recording")).toContainText("Approved. The recording is in the trash");
    // Approving again posts again — that is the whole point of withdrawing.
    // Counted over the whole log, not a time window: the evening is this
    // project's alone, so the count is exact, where a window with slack for
    // clock skew caught the first approval a few seconds earlier.
    await expect
      .poll(async () => approvals(await botRequests("stream:qb:bot:events"), session.id), {
        message: "approving again should post again",
        timeout: 30_000,
      })
      .toBe(2);
  });

  /* ── Priya, after ──────────────────────────────────────────────────────── */

  test("Priya reads it approved: no question, and the highlights are published", async () => {
    const page = priya.page;

    const reads = readReads(page, session.id);
    await page.goto(`/sessions/${session.id}`);
    await reads;

    const happened = sectionOf(page, "What happened");
    await expect(happened).toContainText("Approved. The recording is in the trash");
    await expect(happened).toContainText(new RegExp(`Approved by ${DANA} on `));
    for (const paragraph of FIRST_RECAP) await expect(happened).toContainText(paragraph);
    // The table has been answered for.
    await expect(page.getByRole("group", { name: "Does this look right?" })).toHaveCount(0);

    // Published: every quote and moment the fake picked out, none a draft.
    const highlights = sectionOf(page, "Highlights");
    await expect(highlights).toBeVisible();
    for (const quote of recording.highlights.quotes) await expect(highlights).toContainText(quote);
    for (const moment of recording.highlights.moments) await expect(highlights).toContainText(moment);
    await expect(highlights.getByText(/^Draft/)).toHaveCount(0);

    // Still no Review: approval changes what she reads, not what she is.
    await expectPlayersTabs(page);
    await settled(page);
    await scan(page);
  });

  /* ── The wiki run, through the door (lane 8, #734) ─────────────────────── */

  // **One evening acts on what the recording heard; the next finds nothing
  // new.** All three projects' evenings are the same recording in one
  // database. The first to reach the wiki run (desktop, in a full run) adds
  // the new page and merges the update; after that, a later evening's run
  // matches both to pages that already say it and suggests nothing
  // (`lore_service._prepare_lore_proposals`), which its row says. That later
  // evening still opens Suggested wiki updates on its own layout and scans it.
  let suggested = false;

  test("Dana follows the wiki run's row to Suggested wiki updates", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    const reads = reviewReads(page, session.id);
    await page.goto(`/sessions/${session.id}/review`);
    await reads;

    // The page reads the session again every fifteen seconds while the run
    // is going, so the row moves on its own — no reload.
    const lore = sectionOf(page, "Still to do")
      .getByRole("listitem")
      .filter({ hasText: "Suggested wiki updates" });
    const review = lore.getByRole("link", { name: /^Review the updates/ });
    const nothingNew = lore.getByText("None left to review");
    await expect(review.or(nothingNew)).toBeVisible({ timeout: 120_000 });
    await expect(lore).toContainText("Done");
    await reviewSettled(page);
    await scan(page);

    suggested = await review.isVisible();
    if (!suggested) {
      // An earlier evening already put what this one heard into the wiki. Say so
      // for certain: a run that suggests nothing at all looks the same (#1763).
      const { entry_type, title } = recording.wiki_suggestion;
      const pages = await api(page, "GET", `/api/campaigns/${campaignId}/lore?entry_type=${entry_type}`);
      expect(pages.some((e) => e.title === title && !e.proposed_by_bot)).toBe(true);
      await page.goto(`/campaigns/${campaignId}/wiki/proposals`);
      await expect(page.getByRole("heading", { level: 1, name: /^Suggested wiki updates/ })).toBeVisible();
      await expect(proposalRow(page, recording.wiki_update.title)).toHaveCount(0);
      await scan(page);
      return;
    }
    await expect(lore).toContainText("2 suggested wiki updates ready");

    // Lane 8's page (WIKI-10), where J5 once stopped at the door: scanned now.
    await activate(project, review);
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/wiki/proposals$`));
    await expect(page.getByRole("heading", { level: 1, name: /^Suggested wiki updates/ })).toBeVisible();
    // Where each session's suggestions stand (IS-002).
    await expect(page.getByRole("list", { name: "Where each session’s suggestions stand" })).toBeVisible();
    await expect(proposalRow(page, recording.wiki_suggestion.title)).toBeVisible();
    await expect(proposalRow(page, recording.wiki_update.title)).toBeVisible();
    await scan(page);
  });

  test("Dana adds the new page the session found", async () => {
    test.skip(!suggested, "An earlier evening in this run already added it.");
    const project = test.info().project.name;
    const page = dana.page;

    const row = proposalRow(page, recording.wiki_suggestion.title);
    await expect(row.getByText("New page")).toBeVisible();
    await activate(project, row.getByRole("button", { name: "Add it" }));
    await expect(row).toHaveCount(0);

    // It is a page now, in its group, the campaign's rather than a suggestion.
    const pages = await api(page, "GET", `/api/campaigns/${campaignId}/lore?entry_type=${recording.wiki_suggestion.entry_type}`);
    expect(pages.some((e) => e.title === recording.wiki_suggestion.title && !e.proposed_by_bot)).toBe(true);
  });

  test("Dana reads the update merged into its page, and approves it", async () => {
    test.skip(!suggested, "An earlier evening in this run already merged it.");
    const project = test.info().project.name;
    const page = dana.page;

    const row = proposalRow(page, recording.wiki_update.title);
    await expect(row.getByText("Update", { exact: true })).toBeVisible();
    await activate(project, row.getByRole("button", { name: "Review the merge…" }));

    // WIKI-9: the draft, beside the page as it is. The merge runs on the
    // worker; the page watches it and says when it is ready.
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/wiki/[0-9a-f-]+/draft$`));
    await expect(page.getByRole("heading", { level: 1, name: new RegExp(`^${recording.wiki_update.title}, with .*update$`) })).toBeVisible();
    const approve = page.getByRole("button", { name: "Replace the page with the merged one" });
    await expect(approve).toBeEnabled({ timeout: 120_000 });
    await expect(page.getByLabel("The text")).toHaveValue(new RegExp(escapeRe(recording.wiki_update.description)));
    await scan(page);

    await activate(project, approve);
    // The page reads the merged text.
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/wiki/[0-9a-f-]+$`));
    await expect(page.getByText(recording.wiki_update.description).first()).toBeVisible();
    await scan(page);
  });
});

/** A suggestion on Suggested wiki updates, by its title. Each project's run
 * makes its own pair; an earlier project has already added or merged its
 * own, so what is left is this evening's. */
function proposalRow(page, title) {
  return page.locator("li.sugg-prop").filter({ has: page.getByText(title, { exact: true }) }).first();
}

function escapeRe(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/* ── Helpers ─────────────────────────────────────────────────────────────── */

/** A call to the API as whoever `page` is signed in as. */
async function api(page, method, url, data) {
  const response = await page.request.fetch(url, { method, data });
  expect(
    response.ok(),
    `${method} ${url} answered ${response.status()}: ${await response.text()}`,
  ).toBe(true);
  return response.json();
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

/** The section a heading titles (`Doc`'s `Section`: the `<h2>` is its child). */
function sectionOf(page, name) {
  return page.getByRole("heading", { level: 2, name }).locator("..");
}

/**
 * A player's bar on a played session: Read, and Talk (lane 7, IS-202), which
 * everybody gets — and never the GM's Review (D27).
 */
async function expectPlayersTabs(page) {
  const tabs = page.getByRole("navigation", { name: "This session" });
  await expect(tabs.getByRole("link", { name: /^Read\b/ })).toHaveAttribute("aria-current", "page");
  await expect(tabs.getByRole("link", { name: /^Talk\b/ })).toBeVisible();
  await expect(tabs.getByRole("link", { name: /^Review\b/ })).toHaveCount(0);
}

/** A Needs you row, by what it asks and which session in which campaign. */
function needsYou(home, asks, where) {
  return home.getByRole("listitem").filter({ hasText: asks }).filter({ hasText: where });
}

/** An event's row, by what it says. */
function eventRow(section, what) {
  return section.getByRole("listitem").filter({ hasText: what });
}

/** A checklist row: its label, its word, and the line under it. */
async function expectRow(rows, what, word, note) {
  const row = rows.filter({ hasText: what });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText(word);
  if (note) await expect(row).toContainText(note);
}

/** How many times the bot was asked to post this session's approved summary. */
function approvals(requests, sessionId) {
  return requests.filter(
    (entry) =>
      entry.body?.event_type === "session_summary_approved" && entry.body?.session_id === sessionId,
  ).length;
}

/**
 * Nothing on the page is still loading. Every section that waits on a request
 * of its own says so in a `Busy` — a `role="status"` beginning "Loading".
 */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
}

/**
 * The Read tab's reads that draw nothing while they load — the event log, the
 * highlights — so the scan waits for them rather than for the first paint.
 * Registered before the navigation, awaited after it.
 */
function readReads(page, id) {
  return Promise.all(
    ["event-log", "highlights", "attendance"].map((path) =>
      page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${id}/${path}`)),
    ),
  );
}

/**
 * The Review tab's reads, several of which draw nothing until they land: the
 * saved corrections (a banner, or nothing), the versions (a fold, or
 * nothing), where a rewrite is, and who the recording proposes as there.
 */
function reviewReads(page, id) {
  return Promise.all(
    ["pending-corrections", "summary-versions", "summary-recompose", "attendance-proposals"].map(
      (path) => page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${id}/${path}`)),
    ),
  );
}

/**
 * The Review tab, all of it: no section still loading, and the late arrivals
 * drawn — the run's rejected event (a second read), the versions fold, who the
 * recording heard, and who it proposes as there. The README's rule: wait for
 * the slowest thing on the page, not the first, before scanning it.
 */
async function reviewSettled(page) {
  await settled(page);
  await expect(page.getByText("Didn’t pass the check:")).toBeVisible();
  // The summary's fold, not "Transcript versions" (#1491), which starts with
  // another word.
  await expect(page.locator("summary").filter({ hasText: /^\W*Versions/ })).toBeVisible();
  await expect(page.locator("summary").filter({ hasText: "Who the recording heard" })).toBeVisible();
  await expect(page.getByText("Worked out from the recording")).toBeVisible();
}

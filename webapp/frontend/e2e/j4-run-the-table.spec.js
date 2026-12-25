// J4 — a live session: start recording, run the table, reveal, take notes,
// stop (#731, lane 5; docs/design/v4.5.0-build-plan.md §4).
//
// The brief's evening at the table, in two people's hands. Dana (GM) opens the
// table from This week, starts the recording — which starts the session (D116)
// — and reads "1 of 1 here" off the bar (D120). She runs the table: a scene,
// the stage, Find with its preview (D53), Add to the shelf, and Show the
// table, to the players' screens and Discord. Joaquín (player) sees it on the
// players' face. Dana keeps a quick note stamped with the recording's clock
// (IS-381, D112), stops, and sweeps the shelf (TABLE-5); the note is in the
// GMs' notes afterwards, and the evening is marked played.
//
// **Three faces of one evening.** On the desktop and the keyboard projects it
// is the GM's board; on the phone it is the GM's phone face (D34) — the stage,
// the list, Start and Stop, the sweep — with no board, no Find and no scenes,
// and so no quick note: the phone's note is taken on the session page's Notes
// panel instead (D122). The keyboard project also moves and resizes a card
// from its menu, which is WCAG 2.5.7's alternative to dragging (D117).
//
// **Its own campaign, and its own evening per project.** Running an evening
// moves the calendar, so it happens in The Lanterns of Cortal rather than the
// campaign every other journey reads (identities.json's `table` block says
// why), and each project makes the session it runs, confirmed ten minutes
// ahead: inside the start window (D123), and still This week's. Its player is
// Joaquín rather than Priya, because every evening made tells its players in
// the bell, and J2 reads Priya's.
//
// **The fake bot records.** `/record/start` publishes the status the real bot
// publishes, on the same Redis keys, and a reset stops anything a failed
// project left running — see fakes/fake_bot.py. Nothing here waits on a
// timer: every assertion after Start waits on the status, the stream event or
// the request that makes it true.

import { test, expect, fiction, people, openAs, axe as scan, FAKEBOT_ORIGIN } from "./fixtures.js";

const TABLE = fiction.table;
const WIKI = TABLE.wiki;
const RULE = TABLE.rules.records[0];
const SCENE = TABLE.scenes.filled;
const EMPTY_SCENE = TABLE.scenes.empty;

/** The night's cards, made through the API before the table opens. */
const NPC = {
  name: "Brother Anselm Hale",
  pronouns: "he/him",
  occupation: "Bell-ringer of the sea wall",
  want: "To be let off the curfew for one night",
  secret: "He cut the bell-rope himself",
  voice_cue: "Speaks in a hush, as if the bells might hear",
};
const NOTE = { title: "The cut bell-rope", text: "Frayed on one side and sliced clean on the other." };

/** What each face shows the table, and the notes it keeps. */
const SHOWN = {
  wide: "A tall woman in a salt-stained coat, with the gate key on a cord at her wrist.",
  phone: "A bell-ringer with rope-burned hands, who will not meet anyone's eye.",
};
const QUICK = "Anselm swore the rope was cut before the second bell.";
const PHONE_NOTE = `${people[TABLE.player].character} asked Anselm about the rope, and he changed the subject.`;

test.describe("J4 a live session", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  /** @type {{context: any, page: any, person: any}} */
  let dana;
  /** @type {{context: any, page: any, person: any}} */
  let player;
  let campaignId;
  let session;
  let label;
  /** This project's face: "wide" for desktop and keyboard, "phone" for the phone. */
  let face;

  test.beforeAll(async ({ browser }, testInfo) => {
    face = testInfo.project.name === "phone" ? "phone" : "wide";
    dana = await openAs(browser, testInfo, "dana");
    player = await openAs(browser, testInfo, TABLE.player);

    // Whatever an earlier project left recording, stopped — or this one's
    // Start would be refused as "already in progress".
    const reset = await dana.page.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`);
    expect(reset.ok(), "the fake bot should reset").toBe(true);

    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === TABLE.campaign.name)?.id;
    expect(campaignId, "the seed made J4's campaign, and it is Dana's").toBeTruthy();

    // An evening an earlier project left unfinished — it failed before its
    // last step — is marked played, as that step would have. Left as it was
    // it would be This week's instead of this project's, or live.
    await finishLeftovers(dana.page, campaignId);

    // ── The evening: confirmed ten minutes ahead ─────────────────────────
    session = await api(dana.page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: unique("The lamplight muster", testInfo.project.name),
      scheduling_mode: "direct",
      proposed_times: [minutesOut(10)],
    });
    expect(session.status).toBe("confirmed");
    label = `Session ${session.number}`;

    // ── What is on the shelf before the table opens ──────────────────────
    const scenes = await api(dana.page, "GET", `/api/campaigns/${campaignId}/scenes`);
    const filed = scenes.find((s) => s.name === SCENE)?.id;
    expect(filed, `the seed made the scene ${SCENE}`).toBeTruthy();
    const found = await api(
      dana.page,
      "GET",
      `/api/campaigns/${campaignId}/search-all?q=${encodeURIComponent(RULE.name)}&kinds=rule`,
    );
    const rule = found.items.find((item) => item.title === RULE.name);
    expect(rule, `the rules pack has ${RULE.name}`).toBeTruthy();

    const shelf = `/api/sessions/${session.id}/shelf`;
    await api(dana.page, "POST", shelf, {
      card_kind: "generation",
      generation_tool_id: "instant_npc",
      generation_output: NPC,
      scene_id: filed,
    });
    await api(dana.page, "POST", shelf, { card_kind: "note", ...NOTE, scene_id: filed });
    await api(dana.page, "POST", shelf, { card_kind: "rule", reference_entry_id: rule.id });
  });

  test.afterEach(async () => {
    // The two pages are not the fixture's `page`, so Playwright's own failure
    // screenshot does not see them. A red run says what each person saw.
    const testInfo = test.info();
    if (testInfo.status === testInfo.expectedStatus) return;
    for (const [who, held] of [["dana", dana], [TABLE.player, player]]) {
      if (!held) continue;
      await testInfo.attach(`${who}.png`, {
        body: await held.page.screenshot({ fullPage: true }).catch(() => Buffer.alloc(0)),
        contentType: "image/png",
      });
    }
  });

  test.afterAll(async () => {
    // A failure half way through must not leave the next project a recording
    // it cannot start over.
    await dana?.page.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`).catch(() => {});
    // …nor an evening still on the calendar, or still being played.
    if (dana && campaignId) await finishLeftovers(dana.page, campaignId).catch(() => {});
    await dana?.context.close();
    await player?.context.close();
  });

  /* ── Opening the table, and Start ──────────────────────────────────────── */

  test("Dana opens the table from This week, and Start puts the session in progress (D116)", async ({
    botRequests,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;

    // This week is where the product sends a GM on the night (D111): its
    // table card, "Open the table".
    await page.goto(`/campaigns/${campaignId}`);
    await expect(page.getByText(`This week · ${label}`, { exact: true })).toBeVisible();
    const reads = tableReads(page, session.id, face);
    await activate(project, page.getByRole("main").first().getByRole("link", { name: "Open the table" }));
    await page.waitForURL(new RegExp(`/sessions/${session.id}/table$`));
    await reads;

    // The GM's face: Table mode's own bar, naming the session by number.
    const bar = page.getByRole("banner");
    await expect(bar.getByRole("heading", { level: 1, name: label })).toBeVisible();
    await expect(bar.getByText("Not recording", { exact: true })).toBeVisible();
    await tableSettled(page, face, 3);
    await scan(page);

    if (face === "wide") {
      // The keys, which say what the board and the stage hear (D117).
      await activate(project, bar.getByRole("button", { name: "Keys" }));
      const keys = page.getByRole("dialog", { name: "Keys" });
      await expect(keys).toBeVisible();
      await scan(page);
      await page.keyboard.press("Escape");
      await expect(keys).toBeHidden();
    }

    // ── Start ────────────────────────────────────────────────────────────
    // In the bar where the GM is (TB-008), or at the foot of the phone face.
    const since = await fakebotNow(page);
    const answered = page.waitForResponse(
      (r) => r.url().endsWith(`/api/sessions/${session.id}/record/start`) && r.request().method() === "POST",
    );
    await activate(project, page.getByRole("button", { name: "Start recording" }));

    // The invisible half first: the bot was asked, for this session.
    await expect
      .poll(async () => starts(await botRequests("/record/start", since), session.id), {
        message: "the bot should be asked to record this session",
        timeout: 15_000,
      })
      .toBe(1);
    // …to announce it in the campaign's own channel, by its real id — never
    // the "0" it used to send for none (#839) — and the bot says that is
    // where the announcement went (lane 10).
    const asked = (await botRequests("/record/start", since)).find(
      (entry) => entry.body?.session_id === session.id,
    );
    expect(asked.body.channel_id).toBe(TABLE.campaign.notification_channel_id);
    const reply = await (await answered).json();
    expect(reply.announced_in).toBe("channel");

    // The bar hears the bot's own status: the word, a running clock, and who
    // is in the voice channel out of the campaign's players (D120).
    await expect(bar.getByText("Recording", { exact: true })).toBeVisible();
    await expect(bar.getByText(/^\d+(:\d{2}){1,2}$/)).toBeVisible();
    await expect(bar.getByText("1 of 1 here", { exact: true })).toBeVisible();
    // Two ways to stop at the table (TB1, D351): end the evening, or a break.
    await expect(page.getByRole("button", { name: "Stop and end the session" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Pause for a break" })).toBeVisible();

    // D116: the session is being played now, stamped when it started.
    const now = await api(page, "GET", `/api/sessions/${session.id}`);
    expect(now.status).toBe("in_progress");
    expect(now.started_at, "starting the recording stamps started_at").toBeTruthy();
    await scan(page);
  });

  /* ── Running the table ─────────────────────────────────────────────────── */

  test("Dana runs the table: a scene, the stage, and Find with its preview (D53)", async () => {
    test.skip(face === "phone", "The phone face has no board, no scenes and no Find (D34) — the next test is the phone's.");
    const project = test.info().project.name;
    const page = dana.page;
    const board = page.getByRole("region", { name: "The board" });
    const stage = page.getByRole("region", { name: "The stage" });

    // ── A scene: the board filters, and an empty one says so (D126) ──────
    const scenes = page.getByRole("group", { name: "Scenes" });
    await activate(project, scenes.getByRole("button", { name: new RegExp(`^${SCENE}`) }));
    await expect(scenes.getByRole("button", { name: new RegExp(`^${SCENE}`) })).toHaveAttribute("aria-pressed", "true");
    await expect(board.getByRole("article")).toHaveCount(2);
    await expect(board.getByRole("article", { name: RULE.name })).toHaveCount(0);

    await activate(project, scenes.getByRole("button", { name: new RegExp(`^${EMPTY_SCENE}`) }));
    await expect(page.getByText(`Nothing in ${EMPTY_SCENE} yet.`, { exact: true })).toBeVisible();

    // The campaign's scenes, where they are made and kept.
    await activate(project, page.getByRole("button", { name: "Scenes…" }));
    const panel = page.getByRole("dialog", { name: "Scenes in this campaign" });
    await expect(panel).toBeVisible();
    await expect(panel.getByRole("textbox", { name: `Scene name: ${SCENE}` })).toBeVisible();
    await scan(page);
    await page.keyboard.press("Escape");
    await expect(panel).toBeHidden();

    await activate(project, scenes.getByRole("button", { name: /^Everything/ }));
    await expect(board.getByRole("article")).toHaveCount(3);

    // ── The stage: a number, the arrows, Escape (D117) ───────────────────
    if (project === "keyboard") {
      // The single keys are heard on the board, not the window (2.1.4).
      await board.focus();
      await page.keyboard.press("1");
    } else {
      await board
        .getByRole("article", { name: new RegExp(`^${NPC.name}`) })
        .getByRole("button", { name: "Spotlight (or press 1)" })
        .click();
    }
    await expect(stage.getByRole("heading", { level: 2, name: new RegExp(`^${NPC.name}`) })).toBeVisible();
    await expect(stage).toContainText("1 of 3");

    if (project === "keyboard") {
      await board.focus();
      await page.keyboard.press("ArrowRight");
    } else {
      // The arrow in the stage's corner; the big "Next card" below does the same.
      await stage.getByRole("button", { name: "Next card" }).first().click();
    }
    await expect(stage.getByRole("heading", { level: 2, name: NOTE.title })).toBeVisible();
    await expect(stage).toContainText(NOTE.text);

    if (project === "keyboard") {
      await board.focus();
      await page.keyboard.press("Escape");
    } else {
      await stage.getByRole("button", { name: "Clear the stage" }).click();
    }
    await expect(stage).toContainText("Nothing on stage.");

    // ── Find: the shelf, the wiki and the rules, in one box (TB-071) ─────
    if (project === "keyboard") await page.keyboard.press("Control+k");
    else await page.getByRole("banner").getByRole("button", { name: /^Find/ }).click();
    const find = page.getByRole("dialog", { name: "Find" });
    await expect(find).toBeVisible();
    const box = find.getByRole("combobox", { name: "Find" });
    await expect(box).toBeFocused();
    await box.fill("curfew");

    // The rules card already on the shelf, the wiki entry that mentions the
    // curfew, and the rule itself, each under its own heading.
    const wikiHit = find.getByRole("option", { name: new RegExp(`^${WIKI.title}`) });
    await expect(wikiHit).toBeVisible();
    await expect(find.getByText("On the shelf", { exact: true })).toBeVisible();
    await expect(find.getByText("In the wiki", { exact: true })).toBeVisible();
    await expect(find.getByText("In the rules", { exact: true })).toBeVisible();
    await expect(find.getByRole("option", { name: new RegExp(`^${RULE.name}`) })).toHaveCount(2);
    await scan(page);

    if (project === "keyboard") {
      // The shelf's card is first; the wiki's is the next row down.
      await box.press("ArrowDown");
      await expect(wikiHit).toHaveAttribute("aria-selected", "true");
      await box.press("Enter");
    } else {
      await wikiHit.click();
    }
    await expect(find).toBeHidden();

    // ── The preview, beside the table, with focus on it (TB-078) ─────────
    const preview = page.getByRole("region", { name: "From the wiki" });
    await expect(preview).toBeFocused();
    await expect(preview).toContainText(WIKI.title);
    // Its face, read from the entry (its summary is whatever the wiki wrote).
    await expect(preview).toContainText(`${WIKI.title} NPC`);
    await scan(page);

    await activate(project, preview.getByRole("button", { name: "Add to the shelf" }));
    await expect(preview.getByText("On the shelf", { exact: true })).toBeVisible();
    await expect(board.getByRole("article", { name: new RegExp(`^${WIKI.title}`) })).toBeVisible();
    await expect(page.getByText("4 cards · 0 shown", { exact: true })).toBeVisible();
  });

  test("Dana shows a card to the table — the players' screens and Discord", async ({ botRequests }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const stage = page.getByRole("region", { name: "The stage" });
    const row = page
      .getByRole("region", { name: /^Tonight.s cards/ })
      .getByRole("button", { name: new RegExp(NPC.name) });
    let title;

    if (face === "wide") {
      // From the preview, where the wiki entry is open (D53).
      title = WIKI.title;
      await activate(
        project,
        page.getByRole("region", { name: "From the wiki" }).getByRole("button", { name: "Show to the table" }),
      );
    } else {
      // The phone's list: a tap puts a card on stage (IS-009), and the stage
      // shows it (D34).
      title = NPC.name;
      await activate(project, row);
      await expect(row).toHaveAttribute("aria-pressed", "true");
      await expect(stage.getByRole("heading", { level: 2, name: new RegExp(`^${NPC.name}`) })).toBeVisible();
      await scan(page);
      await activate(project, stage.getByRole("button", { name: "Show to the table" }));
    }

    const reveal = page.getByRole("dialog", { name: `Show ${title} to the table` });
    await expect(reveal).toBeVisible();
    await rowsKeepTheirHeight(reveal);
    // Both targets, because the campaign has a Discord channel (D36, D125).
    await expect(reveal.getByRole("checkbox", { name: /^Players’ screens/ })).toBeChecked();
    await expect(reveal.getByRole("checkbox", { name: /^Discord/ })).toBeChecked();
    await reveal.getByRole("textbox", { name: "What they see" }).fill(SHOWN[face]);
    await scan(page);

    const since = await fakebotNow(page);
    await activate(project, reveal.getByRole("button", { name: "Show to the table", exact: true }));
    await expect(reveal).toBeHidden();

    if (face === "wide") {
      const strip = page.getByRole("region", { name: "Shown to the table" });
      await expect(strip).toContainText(title);
      await expect(strip).toContainText("Players · Discord");
    } else {
      // The list says so in a word, beside the card (IS-295).
      await expect(row).toContainText("Shown");

      // The card on stage is up on the table, so the stage offers Take it back
      // beside Show the table (D271). Not pressed: the players' test below
      // reads what is shown.
      await expect(stage.getByRole("button", { name: "Take it back" })).toBeVisible();

      // Held sideways (D272): short and touch, so still the phone face, with
      // the same card on stage — not the board in 390px of height.
      const upright = page.viewportSize();
      await page.setViewportSize({ width: 844, height: 390 });
      await expect(page.getByRole("region", { name: "The board" })).toHaveCount(0);
      await expect(stage.getByRole("heading", { level: 2, name: new RegExp(`^${NPC.name}`) })).toBeVisible();
      await expect(stage.getByRole("button", { name: "Take it back" })).toBeVisible();
      await page.setViewportSize(upright);
      await expect(stage.getByRole("button", { name: "Take it back" })).toBeVisible();
    }

    // The invisible half: the bot was asked to post it, with only what the
    // players may see.
    await expect
      .poll(async () => reveals(await botRequests("stream:qb:bot:events", since), session.id), {
        message: "the bot should be asked to post the reveal to Discord",
        timeout: 30_000,
      })
      .toEqual([{ title, player_text: SHOWN[face] }]);
  });

  test("Joaquín sees it on the players' face, while the session is being recorded", async () => {
    const project = test.info().project.name;
    const page = player.page;
    const title = face === "wide" ? WIKI.title : NPC.name;

    // This week's door, which says the session is in progress now (D121).
    await page.goto(`/campaigns/${campaignId}`);
    const live = page.getByRole("main").first().getByRole("link", { name: "Back to the table" });
    await expect(live).toBeVisible();
    const shown = page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${session.id}/revealed`));
    await activate(project, live);
    await page.waitForURL(new RegExp(`/sessions/${session.id}/table$`));
    await shown;

    const bar = page.getByRole("banner");
    await expect(bar.getByRole("heading", { level: 1, name: label })).toBeVisible();
    await expect(bar.getByText("The bot is recording", { exact: true })).toBeVisible();
    // A player has none of the GM's controls.
    await expect(page.getByRole("button", { name: /recording$/ })).toHaveCount(0);

    const onTable = page.getByRole("region", { name: "Shown to the table" });
    const card = onTable.getByRole("article", { name: title });
    await expect(card).toBeVisible();
    await expect(card).toContainText(SHOWN[face]);
    await expect(onTable).toContainText("1 shown");
    await settled(page);
    await scan(page);
  });

  /* ── Notes ──────────────────────────────────────────────────────────────── */

  test("Dana keeps a note while it records: the quick note, stamped (IS-381), or the phone's Notes panel (D122)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    if (face === "wide") {
      const quick = page.getByRole("region", { name: "Quick note" });
      const box = quick.getByRole("textbox", { name: "Quick note" });
      await expect(box).toHaveAttribute("placeholder", "Stamped with the recording time");
      await box.fill(QUICK);
      await box.press("Enter");
      // The server stamps it with the recording's own clock, not this screen's.
      const line = quick.getByRole("listitem").filter({ hasText: QUICK });
      await expect(line).toBeVisible();
      await expect(line).toHaveText(new RegExp(`^\\d+:\\d{2}:\\d{2}\\s*${escapeRegExp(QUICK)}$`));
      await expect(box).toHaveValue("");
      await expect(quick).toContainText("Kept in the GMs’ notes");
      await scan(page);
      return;
    }

    // The phone face has no quick note (D34); the session page has the notes
    // (D122), and the recording's full panel beside them (D35).
    const sessionPage = sessionReads(page, session.id);
    await activate(project, page.getByRole("banner").getByRole("link", { name: "Leave" }));
    await page.waitForURL(new RegExp(`/sessions/${session.id}$`));
    await sessionPage;
    const recording = page.getByRole("list", { name: "Who is being recorded" });
    for (const track of TABLE.voices) {
      await expect(recording.getByRole("listitem").filter({ hasText: track.speaker_name })).toBeVisible();
    }
    const note = page.getByRole("textbox", { name: "The note" });
    await note.fill(PHONE_NOTE);
    await activate(project, page.getByRole("button", { name: "Save", exact: true }));
    await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
    await settled(page);
    await scan(page);

    // And back to the table, the way the live view offers.
    const back = tableReads(page, session.id, face);
    await activate(project, page.getByRole("link", { name: "Open the table" }).first());
    await page.waitForURL(new RegExp(`/sessions/${session.id}/table$`));
    await back;
    await tableSettled(page, face, 3);
  });

  /* ── Moving a card without a pointer ───────────────────────────────────── */

  test("Dana moves and resizes a card from its menu, with the keyboard (D117, WCAG 2.5.7)", async () => {
    test.skip(
      test.info().project.name !== "keyboard",
      "Move and Resize are dragging's keyboard alternative, walked where there is no pointer.",
    );
    const page = dana.page;
    const card = page.getByRole("region", { name: "The board" }).getByRole("article", { name: NOTE.title });
    const said = page.getByRole("status").filter({ hasText: NOTE.title });

    // ── Move: the arrows, 8px a press, and Enter drops it ────────────────
    const moved = await place(page, card, "Move card", ["ArrowRight", "ArrowRight", "ArrowDown"]);
    const at = /: (\d+) across, (\d+) down\.$/.exec(moved);
    expect(at, `the board said where it is: ${moved}`).toBeTruthy();
    await expect(said).toHaveText(`${NOTE.title} dropped.`);
    await expect
      .poll(async () => positionOf(page, session.id, NOTE.title), { message: "the move should be saved" })
      .toMatchObject({ x: Number(at[1]), y: Number(at[2]) });

    // ── Resize: the same keys change its size ────────────────────────────
    const resized = await place(page, card, "Resize card", ["ArrowRight", "ArrowDown"]);
    const size = /: (\d+) wide, (\d+) tall\.$/.exec(resized);
    expect(size, `the board said its size: ${resized}`).toBeTruthy();
    await expect(said).toHaveText(`${NOTE.title} dropped.`);
    await expect
      .poll(async () => positionOf(page, session.id, NOTE.title), { message: "the size should be saved" })
      .toMatchObject({ w: Number(size[1]), h: Number(size[2]) });
  });

  /* ── Stop, and the sweep ───────────────────────────────────────────────── */

  test("Dana stops the recording and sweeps the shelf (TABLE-5)", async ({ botRequests }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const bar = page.getByRole("banner");

    const since = await fakebotNow(page);
    await activate(project, page.getByRole("button", { name: "Pause for a break" }));
    await expect
      .poll(async () => (await botRequests("/record/stop", since)).map((r) => r.body?.guild_id), {
        message: "the bot should be asked to stop",
        timeout: 15_000,
      })
      .toEqual([TABLE.campaign.guild_id]);
    await expect(bar.getByText("Not recording", { exact: true })).toBeVisible();
    await expect(bar.getByText("1 of 1 here", { exact: true })).toHaveCount(0);
    // A break stops the bot and nothing else: the evening is still on (D351).
    expect((await api(page, "GET", `/api/sessions/${session.id}`)).status).toBe("in_progress");

    // ── What to keep from tonight ────────────────────────────────────────
    // The sweep has one name wherever it is reached (#1020, IS-476): the bar's
    // on a desktop, the foot of the phone face's.
    await activate(project, page.getByRole("button", { name: "Sweep the shelf…" }));
    const sweep = page.getByRole("dialog", { name: "Sweep the shelf" });
    await expect(sweep).toBeVisible();
    const rows = sweep.getByRole("listitem");
    await expect(rows).toHaveCount(face === "wide" ? 4 : 3);
    await scan(page);

    // Let one go, and take it back (D12): the server keeps the card.
    const row = rows.filter({ hasText: NOTE.title });
    await activate(project, row.getByRole("button", { name: "Discard it" }));
    await expect(row).toContainText("Discarded");
    await activate(project, row.getByRole("button", { name: "Undo" }));
    await expect(row.getByRole("button", { name: "Discard it" })).toBeVisible();
    await scan(page);

    await activate(project, sweep.getByRole("button", { name: "Close" }));
    await expect(sweep).toBeHidden();
  });

  test("Dana leaves the table: the notes are the GMs', and the evening is marked played", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    const reads = sessionReads(page, session.id);
    await activate(project, page.getByRole("banner").getByRole("link", { name: "Leave" }));
    await page.waitForURL(new RegExp(`/sessions/${session.id}$`));
    await reads;

    // Being played, not recording, and the note where D112 puts it: the end
    // of the GMs-only note, with its stamp — or the phone's own line (D122).
    await expect(page.getByRole("heading", { level: 1, name: session.title })).toBeVisible();
    await expect(page.getByText("Not recording", { exact: true })).toBeVisible();
    const note = page.getByRole("textbox", { name: "The note" });
    if (face === "wide") {
      await expect(note).toHaveValue(new RegExp(`\\[\\d+:\\d{2}:\\d{2}\\] ${escapeRegExp(QUICK)}$`));
    } else {
      await expect(note).toHaveValue(PHONE_NOTE);
    }
    await settled(page);
    await scan(page);

    // ── Marked played ────────────────────────────────────────────────────
    await activate(project, page.getByRole("main").first().getByRole("button", { name: /^Manage/ }));
    await activate(project, page.getByRole("menuitem", { name: "Mark as played" }));
    const ask = page.getByRole("dialog", { name: `Mark ${label} as played?` });
    await expect(ask).toBeVisible();
    await activate(project, ask.getByRole("button", { name: "Mark as played" }));
    await expect(ask).toBeHidden();
    await expect.poll(async () => (await api(page, "GET", `/api/sessions/${session.id}`)).status).toBe("completed");
    // The GM's played session has its tabs (D27).
    await expect(page.getByRole("navigation", { name: "This session" })).toBeVisible();
  });
});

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

/**
 * A dialog's rows are as tall as what is in them, however tall the dialog is
 * (#1110).
 *
 * On an iPhone the dialog came up filling the screen, with a gap under every
 * row and Cancel and Show it twice their height: WebKit up to Safari 18 sizes
 * a dialog's rows against the tallest it may be before it takes the height
 * from its content, and the rows shared the spare height out. Chromium, which
 * is what every project here runs, never does that, so this gives the dialog
 * the spare height itself and looks at what the rows do with it. It cannot see
 * a WebKit fault of any other kind.
 */
async function rowsKeepTheirHeight(dialog) {
  const heights = () =>
    dialog.evaluate((d) =>
      [...d.children, ...d.querySelectorAll(".modal__acts .btn")].map((el) =>
        Math.round(el.getBoundingClientRect().height),
      ),
    );
  const before = await heights();
  await dialog.evaluate((d) => {
    d.style.height = `${d.getBoundingClientRect().height + 160}px`;
  });
  const taller = await heights();
  await dialog.evaluate((d) => {
    d.style.height = "";
  });
  expect(taller, "a taller dialog leaves its rows and buttons the height they were").toEqual(before);
}

/** Mark every J4 evening in the campaign that is still to be played, or being played, as played. */
async function finishLeftovers(page, campaignId) {
  const sessions = await api(page, "GET", `/api/campaigns/${campaignId}/sessions`);
  for (const left of sessions.filter((s) => ["confirmed", "in_progress"].includes(s.status))) {
    await api(page, "POST", `/api/sessions/${left.id}/complete`);
  }
}

function unique(what, project) {
  return `J4 ${what} ${project} ${Date.now().toString(36)}`;
}

/** `n` minutes from now, as the API takes a time. */
function minutesOut(n) {
  return new Date(Date.now() + n * 60_000).toISOString();
}

/** A string, safe inside a RegExp. */
function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * The fake bot's clock, for "what did the backend ask after this". Read from
 * the fake itself, so the comparison is on one clock however the containers'
 * drift.
 */
async function fakebotNow(page) {
  const response = await page.request.get(`${FAKEBOT_ORIGIN}/__e2e/requests`, { params: { path: "/none" } });
  return (await response.json()).now;
}

/** How many times the bot was asked to record this session. */
function starts(requests, sessionId) {
  return requests.filter((entry) => entry.body?.session_id === sessionId).length;
}

/** The reveals posted to Discord for this session: what the players were given. */
function reveals(requests, sessionId) {
  return requests
    .filter((entry) => entry.body?.event_type === "shelf_reveal" && entry.body?.session_id === sessionId)
    .map((entry) => ({ title: entry.body.extra?.title, player_text: entry.body.extra?.player_text }));
}

/** Where a card is on the board, as the server has it. */
async function positionOf(page, sessionId, title) {
  const cards = await api(page, "GET", `/api/sessions/${sessionId}/shelf`);
  return cards.find((c) => c.snapshot?.title === title)?.position ?? null;
}

/**
 * Move or Resize a card from its menu, press `keys`, and drop it with Enter.
 * Returns what the board said last before the drop (where it is, or its size).
 */
async function place(page, card, what, keys) {
  await card.getByRole("button", { name: "More" }).press("Enter");
  const menu = page.getByRole("menu", { name: /: its scene, moving it, taking it off the shelf$/ });
  await expect(menu).toBeVisible();
  await menu.getByRole("menuitem", { name: what, exact: true }).press("Enter");
  await expect(menu).toBeHidden();
  // Focus is on the card, where its keys are heard.
  await expect(card).toBeFocused();
  const said = page.getByRole("status").filter({ hasText: /across|wide|Moving|Resizing/ });
  for (const key of keys) await page.keyboard.press(key);
  const pattern = what === "Move card" ? /across, \d+ down\.$/ : /wide, \d+ tall\.$/;
  await expect(said).toHaveText(pattern);
  const last = await said.textContent();
  await page.keyboard.press("Enter");
  return last.trim();
}

/**
 * Nothing on the page is still loading. Every section that waits on a request
 * of its own says so in a `Busy` — a `role="status"` beginning "Loading".
 */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^(Loading|Opening)/ })).toHaveCount(0);
}

/**
 * The GM's table's reads, registered before the navigation and awaited after
 * it: the shelf, what is shown, the scenes, and the recording — and on the
 * wide face the two that draw nothing until they land, Previously on and the
 * quick note's log. The README's rule: the slowest thing, not the first.
 */
function tableReads(page, id, face) {
  const paths = [
    `/api/sessions/${id}/shelf`,
    `/api/sessions/${id}/revealed`,
    `/api/sessions/${id}/record/live`,
  ];
  if (face === "wide") paths.push(`/api/sessions/${id}/shelf/cold-open`, `/api/sessions/${id}/notes`);
  return Promise.all([
    ...paths.map((path) => page.waitForResponse((r) => r.url().endsWith(path))),
    page.waitForResponse((r) => r.url().includes("/scenes?session_id=")),
  ]);
}

/** The table drawn: the recording known, the cards in, nothing loading. */
async function tableSettled(page, face, cards) {
  await expect(page.getByRole("banner").getByText("Status unknown")).toHaveCount(0);
  if (face === "wide") {
    await expect(page.getByText(new RegExp(`^${cards} cards · \\d+ shown$`))).toBeVisible();
  } else {
    await expect(page.getByRole("region", { name: /^Tonight.s cards/ }).getByRole("listitem")).toHaveCount(cards);
  }
  await settled(page);
}

/** The session page's reads that draw nothing while they load. */
function sessionReads(page, id) {
  return Promise.all(
    [`/api/sessions/${id}/notes`, `/api/sessions/${id}/record/live`].map((path) =>
      page.waitForResponse((r) => r.url().endsWith(path)),
    ),
  );
}

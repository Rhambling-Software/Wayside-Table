// J7 — a character: started, shown a block at the table, and levelled up
// (#737, lane 11; docs/design/lane11-build-contract.md §4, PR 17).
//
// The lane's own journey, in two people's hands. Priya (player) starts a
// Pathfinder character from Members & characters: the system's own steps, the
// ancestry, background and class chosen from the loaded content, the
// attributes by boosts — nothing is rolled (D85) — and Finish, which makes the
// character's page (D202). Left half-made, it waits on Members as "Carry on
// with …" (D249). Dana (GM) shows Odile Marsh's block to the table by field
// (D206) while the evening is being played, and Priya is handed the lines that
// were shown and no others: on the players' table, on Odile's page, and in the
// answer behind it. Dana awards the character XP, the sheet says "Level 2 is
// waiting" (D204), and Priya levels up: the level's steps, What changes, Reach
// level 2 — which keeps the sheet as it was as a version and adds a milestone
// to the campaign's history (D210).
//
// **Pathfinder, so no dice.** PF2e's attributes are boosts and its hit points a
// sum, so nothing here depends on what a die came to (the contract's risk
// table). The dice are the backend's unit tests', with the RNG injected.
//
// **Its own campaign, and its own character and evening per project.** Reach
// level 2 adds a milestone, and J6 counts the timeline's rows; a block is
// shown at the table only while an evening is played, and the calendar of The
// Amberwake Accord is everybody's scenery. So it happens in The Blackfen
// Warrant (identities.json's `sheets` block says why), where the seed left the
// character content and Odile's block with nothing shown. Each project makes
// the character it levels, under a name unique to the run, and the evening it
// shows the block in.
//
// **What an earlier project left is put back first.** A block shown is shown
// for good (D206), so the next project would find nothing new to tick; Priya's
// first character is the one she plays, and a second is not, so it would be in
// no party to be awarded anything. Before it starts, and after it ends, J7
// takes the block back, ends any evening still on, and removes the characters
// Priya has here — through the same API the pages use.

import { test, expect, fiction, openAs, axe as scan, FAKEBOT_ORIGIN } from "./fixtures.js";

const SHEETS = fiction.sheets;
const BLOCK = SHEETS.block;
const HERO = SHEETS.character;

test.describe("J7 a character", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  /** @type {{context: any, page: any, person: any}} */
  let dana;
  /** @type {{context: any, page: any, person: any}} */
  let priya;
  let campaignId;
  let priyaId;
  /** Odile Marsh's page, and her block's sheet. */
  let odile;
  /** This project's character: its name, and once finished its page and sheet. */
  let name;
  let hero;
  let session;
  let label;
  /** This project's face of the table: "wide" for desktop and keyboard, "phone" for the phone. */
  let face;

  test.beforeAll(async ({ browser }, testInfo) => {
    face = testInfo.project.name === "phone" ? "phone" : "wide";
    name = `${HERO.name} ${testInfo.project.name} ${Date.now().toString(36)}`;
    dana = await openAs(browser, testInfo, "dana");
    priya = await openAs(browser, testInfo, SHEETS.player);
    priyaId = (await api(priya.page, "GET", "/api/me")).id;

    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === SHEETS.campaign.name)?.id;
    expect(campaignId, "the seed made J7's campaign, and it is Dana's").toBeTruthy();

    const pages = await api(dana.page, "GET", `/api/campaigns/${campaignId}/lore`);
    const found = pages.find((p) => p.title === BLOCK.title);
    expect(found?.sheet?.id, `the seed made ${BLOCK.title}'s page, with a block`).toBeTruthy();
    odile = { id: found.id, sheetId: found.sheet.id };

    await putBack(dana.page, priya.page, { campaignId, priyaId, odile });
  });

  test.afterEach(async () => {
    // The two pages are not the fixture's `page`, so Playwright's own failure
    // screenshot does not see them. A red run says what each person saw.
    const testInfo = test.info();
    if (testInfo.status === testInfo.expectedStatus) return;
    for (const [who, held] of [["dana", dana], [SHEETS.player, priya]]) {
      if (!held) continue;
      await testInfo.attach(`${who}.png`, {
        body: await held.page.screenshot({ fullPage: true }).catch(() => Buffer.alloc(0)),
        contentType: "image/png",
      });
    }
  });

  test.afterAll(async () => {
    // A failure half way through must not leave the next project an evening
    // still being played, a block already shown, or a character in the way.
    if (dana && priya && campaignId && odile) {
      await putBack(dana.page, priya.page, { campaignId, priyaId, odile }).catch(() => {});
    }
    await dana?.context.close();
    await priya?.context.close();
  });

  /* ── Start a character ─────────────────────────────────────────────────── */

  test("Priya starts a Pathfinder character: the content, the boosts, and no dice (D85)", async () => {
    const project = test.info().project.name;
    const page = priya.page;

    // Members & characters is where a character is started (CAMP-8).
    await page.goto(`/campaigns/${campaignId}/members`);
    await expect(page.getByRole("heading", { level: 1, name: "Members & characters" })).toBeVisible();
    await expect(page.getByText("No character yet.", { exact: true })).toBeVisible();
    await settled(page);
    await scan(page);

    await activate(project, page.getByRole("link", { name: "Start a character", exact: true }));
    await page.waitForURL(/\/sheets\/[0-9a-f-]{36}\/start$/);
    const sheetId = /\/sheets\/([0-9a-f-]{36})\/start$/.exec(new URL(page.url()).pathname)[1];
    // Each step saves itself (D40); `kept` waits until the server has it.
    const kept = (has) => saved(page, `/api/campaigns/${campaignId}/sheets/${sheetId}/creation`, has);

    // ── Concept: the system's first step, and Next says why it waits ──────
    const steps = page.getByRole("list", { name: "Steps" });
    await expect(page.getByRole("heading", { level: 1, name: "Concept" })).toBeVisible();
    await expect(steps.getByRole("listitem")).toHaveText([
      /^Concept/,
      /^Ancestry/,
      /^Background/,
      /^Class/,
      /^Attributes/,
      /^Skills/,
      /^Equipment/,
      /^Details/,
    ]);
    const toAncestry = page.getByRole("button", { name: "Next: ancestry" });
    await expect(toAncestry).toHaveAttribute("aria-disabled", "true");
    await expect(toAncestry).toHaveAccessibleDescription("Name is still empty.");
    await scan(page);

    await page.getByRole("textbox", { name: "Name", exact: true }).fill(name);
    await expect(toAncestry).not.toHaveAttribute("aria-disabled", "true");
    await kept((sheet) => sheet.data.name === name);
    await activate(project, toAncestry);

    // ── Ancestry, from the loaded content ─────────────────────────────────
    await expect(page.getByRole("heading", { level: 1, name: "Ancestry" })).toBeFocused();
    await chooseContent(page, project, "Ancestry", HERO.ancestry);
    // What the ancestry brings is on the step, from the pack.
    await expect(page.getByRole("spinbutton", { name: "Ancestry Hit Points" })).toHaveValue("8");
    await kept((sheet) => sheet.data.ancestry === HERO.ancestry && sheet.data["ancestry.hp"] === 8);
    // Only this ancestry's heritage and feat are offered, and the feat shows on the step once added (D291).
    await chooseContent(page, project, "Heritage", "Skilled Human");
    await activate(project, page.getByRole("button", { name: "Choose from the loaded content: ancestry feat", exact: true }));
    const adding = page.getByRole("dialog", { name: "Add to the sheet" });
    await expect(adding.getByRole("button", { name: /^Rock Runner/ })).toHaveCount(0);
    await press(project, adding.getByRole("button", { name: /^Cooperative Nature/ }));
    await activate(project, adding.getByRole("button", { name: "Add the cooperative nature" }));
    await expect(adding).toBeHidden();
    const chosenFeats = page.getByRole("list", { name: "Chosen: ancestry feat" });
    await expect(chosenFeats.getByText("Cooperative Nature")).toBeVisible();
    await expect(page.getByRole("button", { name: "Choose from the loaded content: ancestry feat", exact: true })).toHaveCount(0);
    await scan(page);

    // ── Left half-made, it waits on Members (D249) ────────────────────────
    await page.goto(`/campaigns/${campaignId}/members`);
    const carryOn = page.getByRole("link", { name: `Carry on with ${name}` });
    await expect(carryOn).toBeVisible();
    // The GM sees it too, under Priya's name.
    const waiting = await api(dana.page, "GET", `/api/campaigns/${campaignId}/sheets/creations`);
    expect(waiting.map((w) => [w.sheet_id, w.name, w.for_user_id])).toEqual([[sheetId, name, priyaId]]);
    await settled(page);
    await scan(page);
    await activate(project, carryOn);
    await page.waitForURL(new RegExp(`/sheets/${sheetId}/start$`));
    // …and opens where she left it, with what she chose.
    await expect(page.getByRole("heading", { level: 1, name: "Ancestry" })).toBeVisible();
    await expect(page.getByRole("textbox", { name: "Ancestry", exact: true })).toHaveValue(HERO.ancestry);

    // ── Background and class ──────────────────────────────────────────────
    await activate(project, page.getByRole("button", { name: "Next: background" }));
    await expect(page.getByRole("heading", { level: 1, name: "Background" })).toBeFocused();
    await chooseContent(page, project, "Background", HERO.background);
    await kept((sheet) => sheet.data.background === HERO.background);

    const toClass = page.getByRole("button", { name: "Next: class" });
    await activate(project, toClass);
    await expect(page.getByRole("heading", { level: 1, name: "Class", exact: true })).toBeFocused();
    const toAttributes = page.getByRole("button", { name: "Next: attributes" });
    await expect(toAttributes).toHaveAccessibleDescription("Class is still empty.");
    await chooseContent(page, project, "Class", HERO.class);
    await expect(page.getByRole("spinbutton", { name: "Class Hit Points per level" })).toHaveValue("10");
    await kept((sheet) => sheet.data.class === HERO.class && sheet.data["class.hp"] === 10);
    await activate(project, toAttributes);

    // ── Attributes: boosts by source, and nothing rolled ──────────────────
    await expect(page.getByRole("heading", { level: 1, name: "Attributes" })).toBeFocused();
    const grid = page.getByRole("table", { name: "Boosts by source" });
    await expect(grid).toBeVisible();
    await expect(page.getByRole("button", { name: /roll/i })).toHaveCount(0);
    const toSkills = page.getByRole("button", { name: "Next: skills" });
    await expect(toSkills).toHaveAccessibleDescription("Place the ancestry's boosts first.");
    await scan(page);

    for (const [source, attributes] of Object.entries(HERO.boosts)) {
      for (const attribute of attributes) {
        const toggle = grid.getByRole("button", { name: `${source}: boost ${attribute}`, exact: true });
        await press(project, toggle);
        await expect(toggle).toHaveAttribute("aria-pressed", "true");
      }
    }
    // The modifiers are the boosts counted, by the page and then by the server.
    const totals = grid.getByRole("row").filter({ hasText: "Modifier" }).getByRole("cell");
    await expect(totals).toHaveText(HERO.modifiers);
    // A source that has given all it gives says so, in words.
    await expect(page.getByText(/^Not available now: /)).toContainText("Class: Fighter gives one boost");
    await expect(toSkills).not.toHaveAttribute("aria-disabled", "true");
    // The server works the modifiers out from the boosts it was sent: the same six.
    const modifiers = HERO.modifiers.map(Number);
    await kept((sheet) =>
      ["str", "dex", "con", "int", "wis", "cha"].every((key, i) => sheet.data[`abilities.${key}.mod`] === modifiers[i]),
    );
    await scan(page);

    // ── The rest: nothing more is required of a first character ───────────
    await activate(project, toSkills);
    await expect(page.getByRole("heading", { level: 1, name: "Skills" })).toBeFocused();
    await scan(page);
    await activate(project, page.getByRole("button", { name: "Next: equipment" }));
    await expect(page.getByRole("heading", { level: 1, name: "Equipment" })).toBeFocused();
    await activate(project, page.getByRole("button", { name: "Next: details" }));
    await expect(page.getByRole("heading", { level: 1, name: "Details" })).toBeFocused();
    await scan(page);

    // ── Finish: the page is made now (D202), and the sheet is hers ────────
    const finished = page.waitForResponse(
      (r) => r.url().endsWith(`/sheets/${sheetId}/finish`) && r.request().method() === "POST",
    );
    await activate(project, page.getByRole("button", { name: "Finish", exact: true }));
    const made = await (await finished).json();
    expect(made.status).toBe("active");
    expect(made.lore_entry_id, "Finish made the character's page").toBeTruthy();
    hero = { id: made.character_id, pageId: made.lore_entry_id, sheetId };
    await expect(page.getByRole("heading", { level: 1 })).toBeFocused();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(name);
    await scan(page);

    // The invisible half: the page is a player character's, titled as the
    // character is named, and Priya plays them — nothing rolled, anywhere.
    const entry = await api(page, "GET", `/api/campaigns/${campaignId}/lore/${hero.pageId}`);
    expect(entry.entry.title).toBe(name);
    expect(entry.entry.entry_type).toBe("player_character");
    const sheet = await api(page, "GET", `/api/campaigns/${campaignId}/lore/${hero.pageId}/sheet`);
    expect(sheet.rolls_log, "a Pathfinder character rolls nothing").toEqual([]);
    expect(sheet.access.role).toBe("owner");
    expect(sheet.values["hp.max"]).toBe(20); // 8 ancestry + 10 class + 2 Constitution

    // ── The sheet, read ───────────────────────────────────────────────────
    const read = page.waitForResponse((r) => r.url().endsWith(`/lore/${hero.pageId}/sheet`));
    await activate(project, page.getByRole("link", { name: "Open the sheet" }));
    await page.waitForURL(new RegExp(`/wiki/${hero.pageId}/sheet$`));
    await read;
    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
    await expect(page.getByText(/Level 1, 0\/1,000 XP/)).toBeVisible();
    await settled(page);
    await scan(page);
  });

  /* ── Show the table, by field ──────────────────────────────────────────── */

  test("Dana shows Odile Marsh's block to the table, by field (D206)", async ({ botRequests }) => {
    const project = test.info().project.name;
    const page = dana.page;

    // ── The evening, and Odile's card on its shelf, through the API ───────
    // J4 walks Start; here it is only what makes "at the table" true.
    session = await api(page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: `J7 The warrant is read ${project} ${Date.now().toString(36)}`,
      scheduling_mode: "direct",
      proposed_times: [new Date(Date.now() + 10 * 60_000).toISOString()],
    });
    expect(session.status).toBe("confirmed");
    label = `Session ${session.number}`;
    await api(page, "POST", `/api/sessions/${session.id}/shelf`, { card_kind: "lore", lore_entry_id: odile.id });
    await api(page, "POST", `/api/sessions/${session.id}/record/start`);
    expect((await api(page, "GET", `/api/sessions/${session.id}`)).status).toBe("in_progress");

    // ── Her page first: the block is the GM's, every line of it ───────────
    await page.goto(`/campaigns/${campaignId}/wiki/${odile.id}`);
    const block = page.getByRole("region", { name: "The block" });
    await expect(block).toBeVisible();
    for (const phrase of [...BLOCK.shown, ...BLOCK.hidden]) await expect(block).toContainText(phrase);
    await settled(page);
    await scan(page);

    // ── At the table ──────────────────────────────────────────────────────
    const reads = Promise.all(
      [`/api/sessions/${session.id}/shelf`, `/api/sessions/${session.id}/revealed`].map((path) =>
        page.waitForResponse((r) => r.url().endsWith(path)),
      ),
    );
    await page.goto(`/sessions/${session.id}/table`);
    await reads;
    const bar = page.getByRole("banner");
    await expect(bar.getByRole("heading", { level: 1, name: label })).toBeVisible();
    await expect(bar.getByText("Recording", { exact: true })).toBeVisible();
    await settled(page);

    const row = page.getByRole("region", { name: /^Tonight.s cards/ }).getByRole("button", { name: new RegExp(BLOCK.title) });
    if (face === "wide") {
      const card = page.getByRole("region", { name: "The board" }).getByRole("article", { name: new RegExp(`^${BLOCK.title}`) });
      await expect(card).toBeVisible();
      await scan(page);
      await activate(project, card.getByRole("button", { name: "Show the table", exact: true }));
    } else {
      // The phone's list: a tap puts the card on stage, and the stage shows it.
      await activate(project, row);
      const stage = page.getByRole("region", { name: "The stage" });
      await expect(stage.getByRole("heading", { level: 2, name: new RegExp(`^${BLOCK.title}`) })).toBeVisible();
      await scan(page);
      await activate(project, stage.getByRole("button", { name: "Show the table" }));
    }

    // ── By field: the definition's groups, and where it goes ──────────────
    const reveal = page.getByRole("dialog", { name: `Show ${BLOCK.title} to the table` });
    await expect(reveal).toBeVisible();
    for (const group of [...BLOCK.show, ...BLOCK.keep]) {
      await expect(reveal.getByRole("checkbox", { name: group, exact: true })).not.toBeChecked();
    }
    // The GM's own notes are listed, and can never be ticked.
    await expect(reveal.getByRole("checkbox", { name: new RegExp(`^${BLOCK.never}`) })).toBeDisabled();
    const showIt = reveal.getByRole("button", { name: "Show it" });
    await expect(showIt).toHaveAccessibleDescription("Nothing new is ticked.");
    // An evening is being played, so it goes to the table now — and to
    // Discord, because this campaign has a channel (D36).
    await expect(reveal.getByRole("checkbox", { name: /^Players’ screens/ })).toBeChecked();
    await expect(reveal.getByRole("checkbox", { name: /^Discord/ })).toBeChecked();
    await expect(reveal).toContainText("It is shown on the page from now on, and at the table now.");
    for (const group of BLOCK.show) {
      const box = reveal.getByRole("checkbox", { name: group, exact: true });
      await tick(project, box);
      await expect(box).toBeChecked();
    }
    await scan(page);

    const since = await fakebotNow(page);
    await activate(project, showIt);
    await expect(reveal).toBeHidden();
    if (face === "wide") {
      const strip = page.getByRole("region", { name: "Shown to the table" });
      await expect(strip).toContainText(BLOCK.title);
    } else {
      await expect(row).toContainText("Shown");
    }

    // The invisible half: the bot was asked to post it, with the shown lines
    // and none of the kept ones.
    await expect
      .poll(async () => reveals(await botRequests("stream:qb:bot:events", since), session.id).length, {
        message: "the bot should be asked to post the block to Discord",
        timeout: 30_000,
      })
      .toBe(1);
    const [posted] = reveals(await botRequests("stream:qb:bot:events", since), session.id);
    expect(posted.title).toBe(BLOCK.title);
    for (const phrase of BLOCK.shown) expect(posted.player_text).toContain(phrase);
    for (const phrase of BLOCK.hidden) expect(posted.player_text).not.toContain(phrase);
  });

  test("Priya is handed what was shown and nothing else: at the table, on the page, in the answer", async () => {
    const project = test.info().project.name;
    const page = priya.page;

    // ── The players' table ────────────────────────────────────────────────
    await page.goto(`/campaigns/${campaignId}`);
    const live = page.getByRole("main").first().getByRole("link", { name: "Back to the table" });
    await expect(live).toBeVisible();
    const shown = page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${session.id}/revealed`));
    await activate(project, live);
    await page.waitForURL(new RegExp(`/sessions/${session.id}/table$`));
    await shown;
    const onTable = page.getByRole("region", { name: "On the table" });
    const card = onTable.getByRole("article", { name: BLOCK.title });
    await expect(card).toBeVisible();
    for (const phrase of BLOCK.shown) await expect(card).toContainText(phrase);
    for (const phrase of BLOCK.hidden) await expect(card).not.toContainText(phrase);
    await settled(page);
    await scan(page);

    // ── Odile's page: the block, as far as the party was shown it ─────────
    const entryRead = page.waitForResponse(
      (r) => r.url().endsWith(`/api/campaigns/${campaignId}/lore/${odile.id}`) && r.request().method() === "GET",
    );
    await page.goto(`/campaigns/${campaignId}/wiki/${odile.id}`);
    const answer = await (await entryRead).text();
    const block = page.getByRole("region", { name: "The block" });
    await expect(block).toBeVisible();
    for (const phrase of BLOCK.shown) await expect(block).toContainText(phrase);
    for (const phrase of [...BLOCK.hidden, BLOCK.gm_note]) {
      await expect(page.getByRole("main").first()).not.toContainText(phrase);
    }
    // A player has none of the GM's row.
    await expect(page.getByRole("button", { name: "Show the table…" })).toHaveCount(0);
    await settled(page);
    await scan(page);

    // ── And the answer behind the page ────────────────────────────────────
    for (const phrase of BLOCK.shown) expect(answer).toContain(phrase);
    for (const phrase of [...BLOCK.hidden, BLOCK.gm_note]) {
      expect(answer, `a player is never sent "${phrase}"`).not.toContain(phrase);
    }
    // The sheet behind the block is the same filter's: what she is sent of
    // it has the lines she was shown and none of the rest.
    const direct = await (await page.request.get(`/api/campaigns/${campaignId}/lore/${odile.id}/sheet`)).text();
    for (const phrase of [...BLOCK.hidden, BLOCK.gm_note]) expect(direct).not.toContain(phrase);
  });

  /* ── XP, and level 2 ───────────────────────────────────────────────────── */

  test("Dana awards the character XP, and Level 2 is waiting on the sheet (D204)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    // The party's page is where XP is awarded (WIKI-9).
    await page.goto(`/campaigns/${campaignId}/wiki/party`);
    await expect(page.getByRole("heading", { level: 1, name: "The party" })).toBeVisible();
    // She is in the party the moment she is somebody's character (D168).
    await expect(page.getByRole("region", { name: "The party" }).getByRole("link", { name })).toBeVisible();
    await expect(page.getByText("No XP yet.", { exact: true })).toBeVisible();
    await settled(page);
    await scan(page);
    await activate(project, page.getByRole("button", { name: "Award XP" }));
    const dialog = page.getByRole("dialog", { name: "Award XP" });
    await expect(dialog).toBeVisible();
    await dialog.getByRole("combobox", { name: "To" }).selectOption({ label: name });
    await dialog.getByRole("spinbutton", { name: "XP" }).fill(String(HERO.xp));
    await dialog.getByRole("textbox", { name: "What it was for" }).fill("Stood between the surveyor and the ferry");
    await scan(page);
    await activate(project, dialog.getByRole("button", { name: "Award it" }));
    await expect(dialog).toBeHidden();
    await expect(page.getByText(`Each: ${name} 1,000`, { exact: true })).toBeVisible();

    // The ledger is the sheet's XP (D204): nothing was typed on the sheet.
    const sheet = await api(page, "GET", `/api/campaigns/${campaignId}/lore/${hero.pageId}/sheet`);
    expect(sheet.values["xp.current"]).toBe(HERO.xp);
    expect(sheet.advancement.level_waiting).toBe(true);
    expect(sheet.data["xp.spent"] ?? 0).toBe(0);
  });

  test("Priya levels up: the steps, What changes, and Reach level 2 (D210)", async () => {
    const project = test.info().project.name;
    const page = priya.page;

    const read = page.waitForResponse((r) => r.url().endsWith(`/lore/${hero.pageId}/sheet`));
    await page.goto(`/campaigns/${campaignId}/wiki/${hero.pageId}/sheet`);
    await read;
    await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
    await expect(page.getByText("Level 2 is waiting", { exact: true })).toBeVisible();
    await expect(page.getByText(/Level 1, 1,000\/1,000 XP/)).toBeVisible();
    await expect(page.getByRole("button", { name: "Not yet" })).toBeVisible();
    await settled(page);
    await scan(page);

    await activate(project, page.getByRole("link", { name: "Level up" }));
    await page.waitForURL(new RegExp(`/wiki/${hero.pageId}/sheet/level-up$`));

    // ── Hit points: Pathfinder's are a sum, so there is nothing to roll ───
    await expect(page.getByRole("heading", { level: 1, name: "Hit points" })).toBeVisible();
    await expect(page.getByText(`${name} · Level 2`, { exact: true })).toBeVisible();
    await expect(page.getByText(/Level 2 brings 12 Hit Points\. Max HP 20 → 32/)).toBeVisible();
    await expect(page.getByRole("button", { name: /roll/i })).toHaveCount(0);
    await scan(page);

    // ── A class feat, from the loaded content ─────────────────────────────
    await activate(project, page.getByRole("button", { name: "Next: class feat" }));
    await expect(page.getByRole("heading", { level: 1, name: "Class feat" })).toBeFocused();
    const toSkillFeat = page.getByRole("button", { name: "Next: skill feat" });
    await expect(toSkillFeat).toHaveAttribute("aria-disabled", "true");
    await chooseFeat(page, project, HERO.class_feat);
    await expect(page.getByText(`Chosen: ${HERO.class_feat}`)).toBeVisible();
    await scan(page);
    await activate(project, toSkillFeat);

    // ── A skill feat: one she can't take yet says why ─────────────────────
    await expect(page.getByRole("heading", { level: 1, name: "Skill feat" })).toBeFocused();
    await press(project, page.getByRole("button", { name: new RegExp(`^${HERO.skill_feat_not_yet}`) }));
    const refused = page.getByRole("button", { name: `Choose ${HERO.skill_feat_not_yet}` });
    await expect(refused).toHaveAttribute("aria-disabled", "true");
    await expect(refused).toHaveAccessibleDescription("Needs trained in Acrobatics.");
    await scan(page);
    await chooseFeat(page, project, HERO.skill_feat);
    await expect(page.getByText(`Chosen: ${HERO.skill_feat}`)).toBeVisible();

    // ── What changes ──────────────────────────────────────────────────────
    await activate(project, page.getByRole("button", { name: "Next: what changes" }));
    await expect(page.getByRole("heading", { level: 1, name: "What changes" })).toBeFocused();
    const changes = page.getByRole("table", { name: `What changes for ${name}` });
    await expect(changes).toBeVisible();
    // Before and after, by level. (Why is a column where there is room, and a
    // line under each row's name on a phone, so it is read off the row.)
    for (const column of ["What", "Level 1", "Level 2"]) {
      await expect(changes.getByRole("columnheader", { name: column, exact: true })).toBeVisible();
    }
    const hp = changes.getByRole("row").filter({ hasText: "Hit Points" });
    await expect(hp.getByRole("cell", { name: "20", exact: true })).toBeVisible();
    await expect(hp.getByRole("cell", { name: "32", exact: true })).toBeVisible();
    await expect(changes).toContainText(HERO.class_feat);
    await expect(changes).toContainText(HERO.skill_feat);
    await expect(page.getByText(/The sheet at level 1 is kept as a version first\./)).toBeVisible();
    await scan(page);

    // ── Reach level 2 ─────────────────────────────────────────────────────
    const applied = page.waitForResponse(
      (r) => r.url().endsWith(`/sheets/${hero.sheetId}/level-up/apply`) && r.request().method() === "POST",
    );
    await activate(project, page.getByRole("button", { name: "Reach level 2" }));
    expect((await applied).status()).toBe(200);
    const done = page.getByRole("heading", { level: 1, name: `${name} reached level 2` });
    await expect(done).toBeFocused();
    // The milestone is on the evening being played (D210).
    await expect(page.getByText(`The milestone is on ${session.title}.`, { exact: false })).toBeVisible();
    await scan(page);

    // ── The invisible half ────────────────────────────────────────────────
    // The campaign's history has the milestone, on that session…
    const milestones = await api(page, "GET", `/api/campaigns/${campaignId}/milestones`);
    const reached = milestones.filter((m) => m.title === `${name} reached level 2`);
    expect(reached.map((m) => m.session_id)).toEqual([session.id]);
    // …and the sheet's versions keep it as it was, before the level.
    const versions = await api(page, "GET", `/api/campaigns/${campaignId}/sheets/${hero.sheetId}/versions`);
    expect(versions.map((v) => v.kind)).toEqual(expect.arrayContaining(["creation", "level_before", "level_up"]));

    // ── The sheet at level 2 ──────────────────────────────────────────────
    const again = page.waitForResponse((r) => r.url().endsWith(`/lore/${hero.pageId}/sheet`));
    await activate(project, page.getByRole("link", { name: "Open the sheet" }));
    await page.waitForURL(new RegExp(`/wiki/${hero.pageId}/sheet$`));
    const sheet = await (await again).json();
    // Pathfinder spends the thousand: the ledger still holds the award.
    expect(sheet.data.level).toBe(2);
    expect(sheet.values["xp.current"]).toBe(0);
    expect(sheet.values["hp.max"]).toBe(32);
    expect(sheet.advancement.level_waiting).toBe(false);
    await expect(page.getByText(/Level 2, 0\/1,000 XP/)).toBeVisible();
    await expect(page.getByText("Level 3 is waiting")).toHaveCount(0);
    await settled(page);
    await scan(page);
  });

  /* ── Take it back ──────────────────────────────────────────────────────── */

  test("Dana takes the block back, and it is the GMs' again", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    await page.goto(`/campaigns/${campaignId}/wiki/${odile.id}`);
    const block = page.getByRole("region", { name: "The block" });
    await activate(project, block.getByRole("button", { name: "Show the table…" }));
    const reveal = page.getByRole("dialog", { name: `Show ${BLOCK.title} to the table` });
    for (const group of BLOCK.show) {
      await expect(reveal.getByRole("checkbox", { name: group, exact: true })).toBeChecked();
    }
    await scan(page);
    await activate(project, reveal.getByRole("button", { name: "Take it back" }));
    await expect(reveal).toBeHidden();

    // Priya's copy of the page has no block again, and the table's card is gone.
    const theirs = await priya.page.request.get(`/api/campaigns/${campaignId}/lore/${odile.id}`);
    const answer = await theirs.text();
    for (const phrase of [...BLOCK.shown, ...BLOCK.hidden, BLOCK.gm_note]) expect(answer).not.toContain(phrase);
    const still = await api(priya.page, "GET", `/api/sessions/${session.id}/revealed`);
    expect(still.filter((r) => r.title === BLOCK.title)).toEqual([]);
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
  return response.status() === 204 ? null : response.json();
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

/** A toggle button: Space on the keyboard, which is what a toggle hears. */
async function press(project, target) {
  if (project === "keyboard") await target.press("Space");
  else if (project === "phone") await target.tap();
  else await target.click();
}

/** Tick a checkbox: Space on the keyboard. */
async function tick(project, box) {
  if (project === "keyboard") await box.press("Space");
  else if (project === "phone") await box.tap();
  else await box.click();
}

/**
 * Nothing on the page is still loading. Every section that waits on a request
 * of its own says so in a `Busy` — a `role="status"` beginning "Loading".
 */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^(Loading|Opening|Working)/ })).toHaveCount(0);
}

/**
 * The step has saved itself (D40): the server has what was chosen, and the
 * page says so.
 *
 * Asked of the server rather than read off "Saved at …": the page says that
 * of the save before this one too, for the 800 ms it waits before it sends
 * the next, so the words alone cannot tell "saved" from "about to save".
 * `has(sheet)` is what must be true of the character as the server holds it.
 */
async function saved(page, url, has) {
  await expect
    .poll(async () => has((await api(page, "GET", url)).sheet), { message: "the step should save itself" })
    .toBe(true);
  await expect(page.getByRole("status").filter({ hasText: /^Saved at/ })).toBeVisible();
}

/**
 * Choose a step's content from the loaded content: the field's own "Choose
 * from the loaded content", the picker, the card, and Choose.
 */
async function chooseContent(page, project, field, wanted) {
  const input = page.getByRole("textbox", { name: field, exact: true });
  await expect(input).toBeVisible();
  // A step has one such button for each thing it chooses; each says which.
  const door = page.getByRole("button", { name: `Choose from the loaded content: ${field}`, exact: true });
  await activate(project, door);
  const dialog = page.getByRole("dialog", { name: `${field}: choose from the loaded content` });
  await expect(dialog).toBeVisible();
  await dialog.getByRole("searchbox", { name: "Search the loaded content" }).fill(wanted);
  const row = dialog.getByRole("button", { name: new RegExp(`^${wanted}`) });
  await expect(row).toBeVisible();
  await press(project, row);
  await expect(row).toHaveAttribute("aria-pressed", "true");
  await scan(page);
  await activate(project, dialog.getByRole("button", { name: `Choose ${wanted}`, exact: true }));
  await expect(dialog).toBeHidden();
  await expect(input).toHaveValue(wanted);
}

/** Choose a feat on a level's step: find it, read its card, Choose. */
async function chooseFeat(page, project, wanted) {
  await page.getByRole("searchbox", { name: "Search the loaded content" }).fill(wanted);
  const row = page.getByRole("button", { name: new RegExp(`^${wanted}`) });
  await expect(row).toBeVisible();
  await press(project, row);
  const choose = page.getByRole("button", { name: `Choose ${wanted}`, exact: true });
  await expect(choose).not.toHaveAttribute("aria-disabled", "true");
  await activate(project, choose);
  await expect(page.getByRole("button", { name: `${wanted} is chosen` })).toHaveAttribute("aria-pressed", "true");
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

/** The reveals posted to Discord for this session: what the players were given. */
function reveals(requests, sessionId) {
  return requests
    .filter((entry) => entry.body?.event_type === "shelf_reveal" && entry.body?.session_id === sessionId)
    .map((entry) => ({ title: entry.body.extra?.title, player_text: entry.body.extra?.player_text ?? "" }));
}

/**
 * Put The Blackfen Warrant back as the seed left it, whatever an earlier
 * project did or failed to finish: nothing being recorded, no evening on,
 * the block shown to nobody, and Priya with no character and none half-made.
 */
async function putBack(gm, player, { campaignId, priyaId, odile }) {
  await gm.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`);
  const sessions = await api(gm, "GET", `/api/campaigns/${campaignId}/sessions`);
  for (const left of sessions.filter((s) => ["confirmed", "in_progress"].includes(s.status))) {
    await api(gm, "POST", `/api/sessions/${left.id}/complete`);
  }
  await api(gm, "POST", `/api/campaigns/${campaignId}/sheets/${odile.sheetId}/reveal/take-back`, {});
  for (const award of await api(gm, "GET", `/api/campaigns/${campaignId}/xp`)) {
    await api(gm, "DELETE", `/api/campaigns/${campaignId}/xp/${award.id}`);
  }
  for (const begun of await api(player, "GET", `/api/campaigns/${campaignId}/sheets/creations`)) {
    await api(player, "DELETE", `/api/campaigns/${campaignId}/sheets/${begun.sheet_id}`);
  }
  const members = await api(gm, "GET", `/api/campaigns/${campaignId}/members`);
  const theirs = members.find((m) => m.user_id === priyaId)?.characters ?? [];
  for (const character of theirs) {
    await api(gm, "DELETE", `/api/campaigns/${campaignId}/members/${priyaId}/characters/${character.id}`);
  }
}

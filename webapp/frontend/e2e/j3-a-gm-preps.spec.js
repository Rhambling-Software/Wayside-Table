// J3 — a GM preps the next session (#732, lane 6; docs/design/v4.5.0-brief.md
// §2: "notes, the prep sheet, cards on the shelf, open quests").
//
// Dana finds the session she is prepping on Planning (D41) and opens its sheet
// (PREP-1). She writes what she wants from it and two beats, and the sheet
// saves itself (D40): no Save button, "Saving…" then "Saved". She drafts the
// plan (D38) — the worker writes it into the sheet, so the page only has to
// notice it landing — and puts one of its secrets on the shelf (IS-330). From
// the tool margin (PREP-2) she writes a read-aloud and inserts it, looks up a
// creature in the campaign's rules pack and inserts that, and glances at the
// open quests and adds one. She pins the read-aloud (D39), makes a scene for
// the evening and files the creature in it (D43). The next session's sheet
// carries the pinned block forward (IS-333). On Planning she unpins it and
// takes it back with Undo (P8), and in Generation history (PREP-3) the
// read-aloud says which sheet keeps it, while a run nothing keeps can be
// deleted and brought back (IS-344).
//
// **Three faces of one sheet.** On the desktop and keyboard projects the tools
// are the margin beside the sheet; on the phone they are the Tools sheet, a
// dialog over it (D42). The keyboard project does all of it with no pointer —
// the drawers are disclosure buttons and every "Add to shelf" is a lane 0
// Menu.
//
// **Its own campaign, and its own sessions per project.** Prepping makes
// sessions, and a session made tells its players; so J3 preps in The
// Saltglass Survey, which has none (identities.json's `prep` block says why),
// and each project makes the two sessions it preps under names unique to the
// run. The three projects share the campaign, so everything is found by the
// session's own number, never by "the first". Each project ends its pin, so
// the next one's sheets carry nothing of its.
//
// **The fake AI is scripted.** The plan and the read-aloud are the `prep`
// block's strings (fakes/fake_ai.py), so the spec asserts them.

import { test, expect, fiction, openAs, goVia, axe as scan } from "./fixtures.js";

const PREP = fiction.prep;
const PLAN = PREP.plan;
const READ = PREP.read_aloud;
const CREATURE = PREP.rules.records.find((record) => record.kind === "creature");
const SECRET = PLAN.secrets_and_clues[0];

const WANT = "The company learns the survey was never about the map.";
const BEATS = [
  "The chain goes taut in the assay yard",
  "Marguerite counts the lamps a third time",
];

test.describe("J3 a GM preps", () => {
  test.describe.configure({ mode: "serial", timeout: 180_000 });

  /** @type {{context: any, page: any, person: any}} */
  let dana;
  let campaignId;
  /** The session prepped, and the one after it. */
  let sheet;
  let next;
  /** Names unique to this project's run. */
  let subject;
  let loose;
  let scene;
  let quest;

  test.beforeAll(async ({ browser }, testInfo) => {
    const project = testInfo.project.name;
    dana = await openAs(browser, testInfo, "dana");
    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === PREP.campaign.name)?.id;
    expect(campaignId, "the seed made J3's campaign, and it is Dana's").toBeTruthy();

    // A pin an earlier project left open would ride onto this one's sheets.
    await endPins(dana.page, campaignId);

    const stamp = Date.now().toString(36);
    subject = `the assay yard at dusk (${project} ${stamp})`;
    loose = `the lock-keeper's lantern (${project} ${stamp})`;
    scene = `The sluice-house, ${project} ${stamp}`;
    quest = `Pay the lock-keeper back (${project} ${stamp})`;

    // ── Two sessions ahead, three weeks and four weeks out ───────────────
    sheet = await api(dana.page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: `J3 The drowned cellars ${project} ${stamp}`,
      scheduling_mode: "direct",
      proposed_times: [daysOut(21)],
    });
    next = await api(dana.page, "POST", `/api/campaigns/${campaignId}/sessions`, {
      title: `J3 The sluice at low water ${project} ${stamp}`,
      scheduling_mode: "direct",
      proposed_times: [daysOut(28)],
    });
    expect(next.number, "the second session is the next by number").toBe(sheet.number + 1);

    // ── A run made for the sheet and not kept: History's to delete ──────
    const run = await api(
      dana.page,
      "POST",
      `/api/campaigns/${campaignId}/workbench/description/generate?session_id=${sheet.id}`,
      { subject: loose },
    );
    expect(run.status, "a read-aloud runs inline").toBe("ready");
  });

  test.afterEach(async () => {
    // The page is not the fixture's, so Playwright's own failure screenshot
    // does not see it. A red run says what Dana saw.
    const testInfo = test.info();
    if (testInfo.status === testInfo.expectedStatus || !dana) return;
    await testInfo.attach("dana.png", {
      body: await dana.page.screenshot({ fullPage: true }).catch(() => Buffer.alloc(0)),
      contentType: "image/png",
    });
  });

  test.afterAll(async () => {
    // The pin ends at the sheet it was made on, so the next project's sheets
    // carry nothing of this one's.
    if (dana && campaignId) await endPins(dana.page, campaignId).catch(() => {});
    await dana?.context.close();
  });

  /* ── The sheet, found on Planning, and saving itself ───────────────────── */

  test("Dana finds her sheet on Planning, and what she writes saves itself (D40)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    // The Contents is drawn before it knows whose campaign this is: its
    // "Running it" group, where Planning is, waits for the campaign list to
    // say Dana is a GM here. So that read is waited for, not the rail.
    const listed = page.waitForResponse(
      (r) => r.url().endsWith("/api/campaigns") && r.request().method() === "GET",
    );
    await page.goto(`/campaigns/${campaignId}`);
    await listed;
    await expect(
      page.getByRole("navigation", { name: "Contents" }).or(page.getByRole("button", { name: "Contents" })).first(),
    ).toBeVisible();
    const planning = planningReads(page, campaignId);
    await goVia(page, "Planning", new RegExp(`/campaigns/${campaignId}/planning$`));
    await planning;
    await planningSettled(page);
    await scan(page);

    // Sessions ahead: this project's, by its number (IS-347). A new session
    // has no sheet yet, so its button starts one.
    const row = aheadRow(page, sheet.number);
    await expect(row).toContainText("Nothing yet");
    const reads = sheetReads(page, sheet.id);
    await activate(project, row.getByRole("link", { name: "Start its sheet" }));
    await page.waitForURL(new RegExp(`/sessions/${sheet.id}/prep$`));
    await reads;
    await sheetSettled(page, sheet);

    // Where we left it: the close of the last recap, the seeded evening's.
    await expect(page.locator("#p-where")).toContainText("did not come back");
    // History: the run made for this sheet and not kept, with its label.
    await expect(page.locator("#p-history").getByRole("listitem").filter({ hasText: loose })).toHaveCount(1);
    // A document, not a form: nothing to press to keep it.
    await expect(page.getByRole("button", { name: "Save", exact: true })).toHaveCount(0);
    await scan(page);

    // ── What I want, and two beats ───────────────────────────────────────
    await page.getByRole("textbox", { name: "What I want from this session" }).fill(WANT);
    await activate(project, page.getByRole("button", { name: "Add a beat" }));
    const first = page.getByRole("textbox", { name: "Beat 1" });
    await expect(first).toBeFocused();
    await first.fill(BEATS[0]);
    // Enter starts the next beat, as a list in a word processor does.
    await first.press("Control+End");
    await first.press("Enter");
    const second = page.getByRole("textbox", { name: "Beat 2" });
    await expect(second).toBeFocused();
    await second.fill(BEATS[1]);

    // Typing is "Saving…" until a second after it stops and the save lands.
    await expect(page.getByRole("status").filter({ hasText: "Saving…" })).toBeVisible();
    await expect(page.getByRole("status").filter({ hasText: /^Saved at / })).toBeVisible({ timeout: 15_000 });
    await expect(page.getByRole("status").filter({ hasText: "Saving…" })).toHaveCount(0);

    // The invisible half: the server has it.
    const saved = await api(page, "GET", `/api/sessions/${sheet.id}/prep`);
    expect(saved.want).toBe(WANT);
    expect(saved.beat_notes).toBe(BEATS.join("\n"));

    // And it is there after a reload.
    const again = sheetReads(page, sheet.id);
    await page.reload();
    await again;
    await sheetSettled(page, sheet);
    await expect(page.getByRole("textbox", { name: "What I want from this session" })).toHaveValue(WANT);
    await expect(page.getByRole("textbox", { name: "Beat 1" })).toHaveValue(BEATS[0]);
    await expect(page.getByRole("textbox", { name: "Beat 2" })).toHaveValue(BEATS[1]);
  });

  /* ── The plan ──────────────────────────────────────────────────────────── */

  test("The plan drafts from the sheet, and a secret goes on the shelf (D38, IS-330)", async ({
    aiRequests,
    aiNow,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const plan = page.locator("#p-plan");
    await expect(plan).toContainText("Nothing drafted yet.");

    const since = await aiNow();
    await activate(project, plan.getByRole("button", { name: "Draft the plan" }));

    // The worker writes it into the sheet; the page notices it land.
    await expect(plan.getByText(PLAN.strong_start)).toBeVisible({ timeout: 60_000 });
    for (const part of ["Strong start", "Scenes", "Secrets & clues", "NPCs", "Loose ends"]) {
      await expect(plan.getByRole("heading", { level: 3, name: part })).toBeVisible();
    }
    for (const line of [...PLAN.scenes, ...PLAN.secrets_and_clues, ...PLAN.loose_ends]) {
      await expect(plan.getByText(line)).toBeVisible();
    }
    // Neither NPC has an article, and the plan says so rather than linking.
    await expect(plan.getByText("not in the wiki")).toHaveCount(PLAN.npcs.length);
    await expect(plan.getByText(/^Drafted /)).toBeVisible();
    await expect(plan.getByRole("button", { name: "Redraft" })).toBeVisible();

    // The model was asked once, with the plan's schema, and the sheet read it
    // from the saved sheet: what she wants is in the prompt the plan was made
    // from (the fake records the size, and the server stored the run).
    const asked = (await aiRequests("chat", since)).filter((r) => r.scripted === "plan");
    expect(asked, "the plan was drafted by the model, once").toHaveLength(1);
    const drafted = await api(page, "GET", `/api/sessions/${sheet.id}/prep`);
    expect(drafted.plan_stale).toBe(false);
    await sheetSettled(page, sheet);
    await scan(page);

    // ── One secret onto this session's shelf, in no scene ────────────────
    await activate(project, plan.getByRole("button", { name: `Add to shelf: ${SECRET}` }));
    const menu = page.getByRole("menu", { name: "Add to the shelf, in" });
    await expect(menu).toBeVisible();
    await activate(project, menu.getByRole("menuitem", { name: "No scene" }));
    await expect(menu).toBeHidden();
    await expect(plan.getByRole("listitem").filter({ hasText: SECRET })).toContainText("On the shelf");

    const shelf = await api(page, "GET", `/api/sessions/${sheet.id}/shelf`);
    expect(shelf.filter((card) => card.snapshot?.summary === SECRET)).toHaveLength(1);
  });

  /* ── The margin's tools ────────────────────────────────────────────────── */

  test("From the tools: a read-aloud, a creature and a quest, and a pin that carries (D39, PREP-2)", async ({
    aiRequests,
    aiNow,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const tools = await openTools(page, project);

    // ── Improv → Read-aloud: nothing typed is nothing sent (PR-119) ──────
    await activate(project, tools.getByRole("button", { name: /^Improv\b/ }));
    const improv = tools.getByRole("region", { name: "Improv" });
    await expect(improv.getByRole("button", { name: "Read-aloud" })).toHaveAttribute("aria-pressed", "true");
    const quiet = await aiNow();
    await activate(project, improv.getByRole("button", { name: "Write it" }));
    await expect(improv.getByRole("alert")).toHaveText("Say what to describe, or pick an article.");
    await expect(improv.getByRole("textbox", { name: "What to describe" })).toHaveAttribute("aria-invalid", "true");
    // Counted by what a Read-aloud asks for (its schema's scripted answer),
    // so a pipeline another journey left running cannot answer for it.
    expect(
      (await aiRequests("chat", quiet)).filter((r) => r.scripted === "read_aloud"),
      "an empty Read-aloud sends nothing to the model",
    ).toEqual([]);

    const since = await aiNow();
    await improv.getByRole("textbox", { name: "What to describe" }).fill(subject);
    await activate(project, improv.getByRole("button", { name: "Write it" }));
    await expect(improv.getByText(READ.one_liner)).toBeVisible({ timeout: 30_000 });
    await expect(improv.getByText(READ.paragraph)).toBeVisible();
    expect((await aiRequests("chat", since)).filter((r) => r.scripted === "read_aloud")).toHaveLength(1);
    await activate(project, improv.getByRole("button", { name: "Insert into sheet" }));
    await expect(improv.getByRole("status").filter({ hasText: "In the sheet" })).toBeVisible();

    // ── Rules & bestiary: the campaign's pack, searched ──────────────────
    await activate(project, tools.getByRole("button", { name: /^Rules & bestiary\b/ }));
    const rules = tools.getByRole("region", { name: "Rules & bestiary" });
    await rules.getByRole("searchbox", { name: "Search rules and bestiary" }).fill("lamprey");
    await expect(rules.getByText("Bestiary", { exact: true })).toBeVisible();
    await activate(project, rules.getByRole("button", { name: `Insert ${CREATURE.name}` }));
    await expect(rules.getByRole("status").filter({ hasText: "In the sheet" })).toBeVisible();

    // ── Quests: what is open, and a quick add ────────────────────────────
    await activate(project, tools.getByRole("button", { name: /^Quests\b/ }));
    const quests = tools.getByRole("region", { name: "Quests" });
    for (const seeded of PREP.quests) {
      await expect(quests.getByRole("listitem").filter({ hasText: seeded.title })).toHaveCount(1);
    }
    await quests.getByRole("textbox", { name: "A new quest" }).fill(quest);
    await activate(project, quests.getByRole("button", { name: "Add", exact: true }));
    await expect(quests.getByRole("listitem").filter({ hasText: quest })).toContainText("Active");
    await expect(quests.getByRole("textbox", { name: "A new quest" })).toHaveValue("");
    await expect(quests.getByRole("link", { name: "The quest log" })).toBeVisible();
    await scan(page);

    if (project === "phone") {
      await activate(project, page.getByRole("dialog", { name: "Tools" }).getByRole("button", { name: "Close" }));
      await expect(page.getByRole("dialog", { name: "Tools" })).toBeHidden();
    }

    // ── What went into the sheet, each in its own section (P10) ─────────
    const generated = page.locator("#p-gen");
    await expect(generated).toContainText(READ.one_liner);
    await expect(generated).toContainText("Read-aloud");
    const bestiary = page.locator("#p-rules");
    await expect(bestiary).toContainText(CREATURE.name);
    await expect(bestiary).toContainText(`Creature ${CREATURE.level}`);

    // ── Pin: it carries forward from here (D39, IS-333) ──────────────────
    await activate(project, generated.getByRole("button", { name: "Pin", exact: true }));
    await expect(generated.getByRole("button", { name: "Pinned", exact: true })).toHaveAttribute("aria-pressed", "true");
    await expect(generated).toContainText(`Pinned · carries to Session ${next.number} and on`);
    await sheetSettled(page, sheet);
    await scan(page);
  });

  /* ── The shelf ─────────────────────────────────────────────────────────── */

  test("A scene made for the evening, and the creature filed in it (D43)", async () => {
    const project = test.info().project.name;
    const page = dana.page;
    const shelf = page.locator("#p-shelf");

    await activate(project, shelf.getByRole("button", { name: "New scene" }));
    const name = shelf.getByRole("textbox", { name: "Name the new scene" });
    await expect(name).toBeFocused();
    await name.fill(scene);
    await activate(project, shelf.getByRole("button", { name: "Make the scene" }));
    // The campaign's scenes are all listed, each with what this session's
    // shelf has in it — the other projects' too, empty here — so this one is
    // read by its own heading's line: "Empty · Rename", then "1 card".
    const heading = shelf.getByRole("heading", { level: 3, name: scene });
    await expect(heading).toBeVisible();
    const line = heading.locator("..");
    await expect(line).toContainText("Empty");

    const bestiary = page.locator("#p-rules");
    await activate(project, bestiary.getByRole("button", { name: `Add to shelf: ${CREATURE.name}` }));
    const menu = page.getByRole("menu", { name: "Add to the shelf, in" });
    await expect(menu).toBeVisible();
    await activate(project, menu.getByRole("menuitem", { name: scene }));
    await expect(menu).toBeHidden();
    await expect(bestiary).toContainText("On the shelf");
    await expect(line).toContainText("1 card");
    await expect(shelf.getByRole("listitem").filter({ hasText: CREATURE.name })).toHaveCount(1);

    // The invisible half: the card is filed in the scene, and the scene was
    // made for this session (Planning's "Made for Session n").
    const scenes = await api(page, "GET", `/api/campaigns/${campaignId}/scenes`);
    const made = scenes.find((s) => s.name === scene);
    expect(made, "the scene was made").toBeTruthy();
    const cards = await api(page, "GET", `/api/sessions/${sheet.id}/shelf`);
    const filed = cards.find((card) => card.snapshot?.title === CREATURE.name);
    expect(filed?.scene_id, "the creature is filed in the new scene").toBe(made.id);
    await sheetSettled(page, sheet);
    await scan(page);
  });

  /* ── Carried forward ───────────────────────────────────────────────────── */

  test("The next session's sheet carries the pinned read-aloud forward (IS-333)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    const planning = planningReads(page, campaignId);
    await goVia(page, "Planning", new RegExp(`/campaigns/${campaignId}/planning$`));
    await planning;
    await planningSettled(page);

    // The sheet just written says what is on it.
    await expect(aheadRow(page, sheet.number)).toContainText("2 beats · the plan drafted · 2 kept");
    // And the scene says whose it is (IS-349).
    await expect(
      page.locator("#scenes").getByRole("listitem").filter({ hasText: scene }),
    ).toContainText(`Session ${sheet.number} · 1 card`);

    const reads = sheetReads(page, next.id);
    await activate(project, aheadRow(page, next.number).getByRole("link", { name: "Start its sheet" }));
    await page.waitForURL(new RegExp(`/sessions/${next.id}/prep$`));
    await reads;
    await sheetSettled(page, next);

    const carried = page.locator("#p-carry");
    await expect(carried).toContainText(READ.one_liner);
    await expect(carried).toContainText(`Carried from Session ${sheet.number}`);
    await expect(carried.getByRole("button", { name: "Pinned", exact: true })).toHaveAttribute("aria-pressed", "true");
    await scan(page);
  });

  /* ── Planning: unpin, and Undo ─────────────────────────────────────────── */

  test("On Planning the pin can be ended, and Undo takes it back (P8)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    const planning = planningReads(page, campaignId);
    await goVia(page, "Planning", new RegExp(`/campaigns/${campaignId}/planning$`));
    await planning;
    await planningSettled(page);

    const carried = page.locator("#carried");
    const row = carried.getByRole("listitem").filter({ hasText: pinnedIn(sheet.number) });
    await expect(row).toHaveCount(1);
    await activate(project, row.getByRole("button", { name: /^Unpin / }));

    // It stops at the sheet it was pinned on: nothing played carries it.
    const notice = carried.getByRole("status").filter({ hasText: /^Unpinned / });
    await expect(notice).toContainText(`It stops at Session ${sheet.number}`);
    await expect(row).toHaveCount(0);
    await scan(page);

    await activate(project, notice.getByRole("button", { name: "Undo" }));
    await expect(row).toHaveCount(1);
    const read = await api(page, "GET", `/api/campaigns/${campaignId}/planning`);
    expect(
      read.pins.filter((pin) => pin.start?.number === sheet.number && !pin.end),
      "Undo reopened the same pin",
    ).toHaveLength(1);
  });

  /* ── Generation history ────────────────────────────────────────────────── */

  test("History says which sheet keeps a run, and a loose one can be deleted and undone (PREP-3)", async () => {
    const project = test.info().project.name;
    const page = dana.page;

    const history = page.waitForResponse((r) => r.url().includes(`/campaigns/${campaignId}/workbench/history`));
    await activate(project, page.getByRole("link", { name: "Generation history" }));
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/planning/history$`));
    await history;
    await expect(page.getByRole("heading", { level: 1, name: "Generation history" })).toBeVisible();
    await settled(page);

    const kept = page.getByRole("listitem").filter({ hasText: subject });
    await expect(kept).toContainText(`In Session ${sheet.number}’s sheet · pinned`);
    // A run a sheet keeps is not History's to delete.
    await expect(kept.getByRole("button", { name: /^Delete/ })).toHaveCount(0);

    const plan = page
      .getByRole("listitem")
      .filter({ hasText: new RegExp(`The plan · Session ${sheet.number}(?!\\d)`) });
    await expect(plan).toContainText(`In Session ${sheet.number}’s sheet`);

    const row = page.getByRole("listitem").filter({ hasText: loose });
    await expect(row).toContainText(/Clears in \d+ days/);
    await scan(page);

    await activate(project, row.getByRole("button", { name: `Delete: ${loose}` }));
    const notice = page.getByRole("status").filter({ hasText: `Deleted “${loose}”` });
    await expect(notice).toBeVisible();
    await expect(row).toHaveCount(0);
    await activate(project, notice.getByRole("button", { name: "Undo" }));
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(/Clears in \d+ days/);
  });
});

// ── Helpers ──────────────────────────────────────────────────────────────────

/** A JSON call as the signed-in person, failing loudly with what came back. */
async function api(page, method, url, body) {
  const response = await page.request.fetch(url, {
    method,
    ...(body === undefined ? {} : { data: body }),
  });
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

/** `n` days from now, as the API takes a time. */
function daysOut(n) {
  return new Date(Date.now() + n * 86_400_000).toISOString();
}

/** A string, safe inside a RegExp. */
function escapeRegExp(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/** "Pinned in Session 4 ·", and not Session 40's. */
function pinnedIn(number) {
  return new RegExp(`Pinned in Session ${number} ·`);
}

/** End every open pin in the campaign, where it started (Planning's Unpin). */
async function endPins(page, campaignId) {
  const read = await api(page, "GET", `/api/campaigns/${campaignId}/planning`);
  for (const pin of read.pins ?? []) {
    await api(page, "POST", `/api/campaigns/${campaignId}/pins/${pin.pin_id}/unpin`);
  }
}

/** Planning's row for Session `number` under Sessions ahead. */
function aheadRow(page, number) {
  return page
    .locator("#ahead")
    .getByRole("listitem")
    .filter({ hasText: new RegExp(`^${escapeRegExp(`Session ${number}`)} ·`) });
}

/**
 * Nothing on the page is still loading. Every section that waits on a request
 * of its own says so in a `Busy` — a `role="status"` beginning "Loading".
 */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^(Loading|Searching)/ })).toHaveCount(0);
  // The margin's arcs and quests say "…" until their lists land. Counted
  // whether or not the margin is on screen: on a phone it is mounted behind
  // the Tools button, and its reads are the page's slowest.
  await expect(page.getByText("…", { exact: true })).toHaveCount(0);
}

/**
 * Planning's one read, registered before the navigation and awaited after it.
 * (The margin's lists are the client's short-lived GET cache's to answer, so
 * they are waited on by what they draw, in `settled`.)
 */
function planningReads(page, campaignId) {
  return page.waitForResponse((r) => r.url().endsWith(`/api/campaigns/${campaignId}/planning`));
}

async function planningSettled(page) {
  await expect(page.getByRole("heading", { level: 1, name: "Planning" })).toBeVisible();
  await expect(page.getByRole("heading", { level: 2, name: "Sessions ahead" })).toBeVisible();
  await settled(page);
}

/** A sheet's reads that are never cached: the sheet, its shelf and the scenes. */
function sheetReads(page, id) {
  return Promise.all([
    page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${id}/prep`)),
    page.waitForResponse((r) => r.url().endsWith(`/api/sessions/${id}/shelf`)),
    page.waitForResponse((r) => r.url().includes(`/scenes?session_id=${id}`)),
  ]);
}

/** The sheet drawn: its heading, its shelf, nothing loading. */
async function sheetSettled(page, session) {
  await expect(
    page.getByRole("heading", { level: 1, name: `Prep — Session ${session.number} · ${session.title}` }),
  ).toBeVisible();
  await expect(page.locator("#p-shelf").getByRole("heading", { level: 2, name: "Shelf" })).toBeVisible();
  await settled(page);
}

/**
 * The tools, whichever shape this viewport gives them: the margin beside the
 * sheet (an `aside` named "Tools"), or — where there is no room for it — the
 * Tools sheet behind the header's Tools button (D42). Chosen by what is
 * visible, as the shell's helpers choose.
 */
async function openTools(page, project) {
  const margin = page.getByRole("complementary", { name: "Tools" });
  if (await margin.isVisible()) return margin;
  await activate(project, page.getByRole("button", { name: "Tools", exact: true }));
  const dialog = page.getByRole("dialog", { name: "Tools" });
  await expect(dialog).toBeVisible();
  return dialog;
}

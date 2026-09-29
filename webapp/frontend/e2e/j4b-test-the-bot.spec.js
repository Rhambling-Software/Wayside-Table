// J4b — before the evening, Dana tests the bot (D124, #824, lane 10's half of
// J4; #736).
//
// "Test the bot" is a whole run of the recording pipeline — capture, handing
// over, transcription, the summary — that belongs to no session. It lives in
// Settings → Recording, and the session page sends a GM there while the start
// window is still shut (D149, D222). So Dana goes the way the product sends
// her: Session 3's page, a week out, offers it; she runs one, reads what it
// heard and what the summariser made of it, and closes it, which deletes it
// (D150). A second run is kept, listed, and deleted from the list.
//
// **What it proves is mostly what did not happen** (D124). A test notifies
// nobody, posts nothing to Discord and does not start the session: no bell row
// for Priya, no event on the bot's stream, and Session 3 still Confirmed.
//
// **The fake bot plays the whole of the bot's side** (fakes/fake_bot.py):
// `/record/test` publishes the test's status, and after the thirty seconds it
// writes one WAV per voice into `audio_temp/tests/{id}/` and hands them over,
// as the real bot's `_process_test` does. Those WAVs are generated at run
// time and are near-silence — never committed, never a voice (repo
// CLAUDE.md). The fake AI answers from the file names, so the lines it
// "heard" are the fiction's (`recording.lines`).
//
// **In The Amberwake Accord, read-only.** A test attaches to nothing, so the
// seeded campaign is the honest place for it: Priya is in it (the voices the
// fake hears are Dana's and hers), and Session 3 is the confirmed evening a
// test must not start. Nothing kept outlives a project: every run this spec
// makes is deleted before it ends, and before it starts (a project that died
// half way).
//
// **And when the announcement can't land (D171).** In a campaign of its own —
// starting a recording moves its session on (D116) — the fake is told the
// next announcement lands nowhere. The bot records anyway, and the recording
// panel tells the GM to tell the table. (This replaces the survey's "O3's
// refusal": the owner chose recording anyway over refusing.)

import {
  test,
  expect,
  campaign,
  fiction,
  people,
  openAs,
  axe as scan,
  FAKEBOT_ORIGIN,
} from "./fixtures.js";

const RECORDING = fiction.recording;
/** A line the fake transcriber "heard" from Priya's track. */
const PRIYAS_LINE = RECORDING.lines.find((line) => line.who === "priya").text;
/** The fake summariser's prose (fakes/fake_ai.py, `_PROSE`): a test's summary
 *  asks for no schema and matches none of the scripted prompts. */
const SUMMARY_OPENS = "The council met beneath the Amberwake";

test.describe("J4b Dana tests the bot before the evening", () => {
  // A test records for thirty seconds before anything is transcribed, and
  // there are two of them.
  test.describe.configure({ mode: "serial", timeout: 240_000 });

  /** @type {{context: any, page: any, person: any}} */
  let dana;
  /** @type {{context: any, page: any, person: any}} */
  let priya;
  let campaignId;
  let sessionThree;

  test.beforeAll(async ({ browser }, testInfo) => {
    dana = await openAs(browser, testInfo, "dana");
    priya = await openAs(browser, testInfo, "priya");
    // Nothing an earlier project left running in the bot, or kept here.
    const reset = await dana.page.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`);
    expect(reset.ok(), "the fake bot should reset").toBe(true);

    const mine = await api(dana.page, "GET", "/api/campaigns");
    campaignId = mine.find((c) => c.name === campaign.name)?.id;
    expect(campaignId, "the seeded campaign is Dana's").toBeTruthy();
    await clearTests(dana.page, campaignId);

    const sessions = await api(dana.page, "GET", `/api/campaigns/${campaignId}/sessions`);
    sessionThree = sessions.find((s) => s.number === campaign.next_session_number);
    expect(sessionThree?.status, "the seed confirmed Session 3").toBe("confirmed");
  });

  test.afterEach(async () => {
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
    await dana?.page.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`).catch(() => {});
    if (dana && campaignId) await clearTests(dana.page, campaignId).catch(() => {});
    await dana?.context.close();
    await priya?.context.close();
  });

  test("from Session 3's page, a test run end to end — and nothing else happens (D124)", async ({
    botRequests,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;
    const bellBefore = (await everyBellRow(priya.page)).map((row) => row.id);
    const since = await fakebotNow(page);

    // ── The way there: the session page, while Start is still shut ───────
    await page.goto(`/sessions/${sessionThree.id}`);
    const offer = page.getByRole("link", { name: /^Test the bot/ });
    await expect(offer).toBeVisible();
    await activate(project, offer);
    await page.waitForURL(new RegExp(`/campaigns/${campaignId}/settings/recording(#testbot)?$`));

    // ── Launch: what it does, and Delete as the default (D150) ───────────
    const start = page.getByRole("button", { name: "Test the bot", exact: true });
    await expect(start).toBeEnabled();
    await expect(
      page.getByRole("radio", { name: "Delete the results when I close them" }),
    ).toBeChecked();
    await expect(page.getByText("None kept. A test you choose to keep turns up here.")).toBeVisible();
    await settled(page);
    await scan(page);

    const started = page.waitForResponse(
      (r) => r.url().endsWith(`/api/campaigns/${campaignId}/recording-tests`) && r.request().method() === "POST",
    );
    await activate(project, start);
    const run = await (await started).json();
    expect(run.keep).toBe(false);
    // Announced in the campaign's own channel, which the bot was given.
    expect(run.announced_in).toBe("channel");
    const asked = (await botRequests("/record/test", since)).find(
      (entry) => entry.body?.test_id === run.id,
    );
    expect(asked?.body.channel_id).toBe(campaign.notification_channel_id);
    expect(asked?.body.guild_id).toBe(campaign.guild_id);

    // ── Running: the clock, and who it hears ─────────────────────────────
    await expect(page.getByRole("heading", { level: 3, name: "Testing the bot" })).toBeVisible();
    const stages = page.getByRole("list", { name: "Stages" });
    await expect(stages.getByRole("listitem").first()).toContainText(/Recording · \d+:\d{2}/);
    // Priya by her name, because her Discord is linked and she is a member;
    // Dana's is not linked, so she is counted and never named.
    await expect(stages).toContainText(`Hears ${people.priya.name} · someone not linked to Quest Board`);
    await scan(page);

    // ── The result: every stage ✓, the lines, the summary ────────────────
    await expect(page.getByRole("heading", { level: 3, name: "The test worked" })).toBeVisible({
      timeout: 120_000,
    });
    await expect(stages.getByRole("listitem")).toHaveCount(4);
    for (const row of await stages.getByRole("listitem").all()) {
      await expect(row).toContainText("Done");
    }
    await expect(page.getByText("What it heard", { exact: true })).toBeVisible();
    await expect(page.getByText(PRIYAS_LINE, { exact: false })).toBeVisible();
    await expect(page.getByText("The summary", { exact: true })).toBeVisible();
    await expect(page.getByText(SUMMARY_OPENS, { exact: false })).toBeVisible();
    await expect(page.getByText("Deleted when you close this.")).toBeVisible();
    // The audio went the moment it was transcribed, whatever keep says (D150).
    const done = await api(page, "GET", `/api/campaigns/${campaignId}/recording-tests/${run.id}`);
    expect(done.status).toBe("done");
    expect(done.audio_deleted).toBe(true);
    expect(done.stages.recording.announced_in).toBe("channel");
    await settled(page);
    await scan(page);

    // ── Nothing else happened (D124) ─────────────────────────────────────
    // Not a post, a DM or anything else on the bot's stream about this
    // campaign, nor on its HTTP fast path; no recording of a session…
    const told = (await botRequests("", since)).filter(
      (entry) => entry.body?.campaign_id === campaignId && entry.path !== "/record/test",
    );
    expect(told.map((entry) => `${entry.path} ${entry.body?.event_type ?? ""}`)).toEqual([]);
    expect(await botRequests("/record/start", since)).toEqual([]);
    // …no bell row for anybody in it…
    expect((await everyBellRow(priya.page)).map((row) => row.id)).toEqual(bellBefore);
    // …and the evening a week out is still only confirmed (D116: only a
    // session's own Start begins it).
    const still = await api(page, "GET", `/api/sessions/${sessionThree.id}`);
    expect(still.status).toBe("confirmed");
    expect(still.started_at ?? null).toBeNull();

    // ── Close deletes it ─────────────────────────────────────────────────
    const deleted = page.waitForResponse(
      (r) => r.url().endsWith(`/recording-tests/${run.id}`) && r.request().method() === "DELETE",
    );
    await activate(project, page.getByRole("button", { name: "Close", exact: true }));
    expect((await deleted).status()).toBe(204);
    await expect(start).toBeVisible();
    const gone = await page.request.get(`/api/campaigns/${campaignId}/recording-tests/${run.id}`);
    expect(gone.status()).toBe(404);
    await expect(page.getByText("None kept. A test you choose to keep turns up here.")).toBeVisible();
  });

  test("a run kept as a test run is listed, then deleted from the list (D150)", async () => {
    const project = test.info().project.name;
    const page = dana.page;
    await page.goto(`/campaigns/${campaignId}/settings/recording#testbot`);

    const keep = page.getByRole("radio", { name: "Keep them as a test run" });
    await expect(keep).toBeVisible();
    await choose(project, keep);
    await expect(keep).toBeChecked();

    const start = page.getByRole("button", { name: "Test the bot", exact: true });
    await activate(project, start);
    await expect(page.getByText("Kept", { exact: true })).toBeVisible();

    // Stopped early: what was heard so far is still transcribed (D221).
    const stopEarly = page.getByRole("button", { name: "Stop early" });
    await activate(project, stopEarly);
    await expect(page.getByRole("heading", { level: 3, name: "The test worked" })).toBeVisible({
      timeout: 90_000,
    });
    await expect(page.getByText("Kept in Test runs below.")).toBeVisible();
    await activate(project, page.getByRole("button", { name: "Close", exact: true }));

    // ── The kept list ────────────────────────────────────────────────────
    const runs = page.getByRole("heading", { level: 3, name: "Test runs" }).locator("..");
    const row = runs.getByRole("listitem").filter({ hasText: people.dana.name });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText("Worked");
    await settled(page);
    await scan(page);

    // Delete is final, so it asks (D12).
    await activate(project, row.getByRole("button", { name: "Delete", exact: true }));
    const asking = page.getByRole("dialog", { name: "Delete this test run?" });
    await expect(asking).toBeVisible();
    await scan(page);
    await activate(project, asking.getByRole("button", { name: "Delete it", exact: true }));
    await expect(asking).toBeHidden();
    await expect(page.getByText("None kept. A test you choose to keep turns up here.")).toBeVisible();
    expect(await api(page, "GET", `/api/campaigns/${campaignId}/recording-tests`)).toEqual([]);
  });

  test("the announcement can't land: it records anyway, and the GM is told (D171)", async ({
    botRequests,
  }) => {
    const project = test.info().project.name;
    const page = dana.page;

    // A campaign of the spec's own, with a Discord server and no channel:
    // starting a recording starts its session (D116), and the seeded
    // evenings are every other journey's. One for the stack, not one per
    // project: creating campaigns is limited to twenty an hour, and the three
    // projects of a local run share the allowance. Each project makes its own
    // evening in it, after playing out any a failed project left.
    const name = "J4b Unannounced";
    let table = (await api(page, "GET", "/api/campaigns")).find((c) => c.name === name);
    if (!table) {
      table = await api(page, "POST", "/api/campaigns", {
        name,
        game_system: campaign.game_system,
        timezone: campaign.timezone,
      });
      const guildId = `9000000${Date.now()}`.slice(0, 19);
      await api(page, "PATCH", `/api/campaigns/${table.id}`, { guild_id: guildId });
    }
    for (const left of await api(page, "GET", `/api/campaigns/${table.id}/sessions`)) {
      if (["confirmed", "in_progress"].includes(left.status)) {
        await page.request.post(`/api/sessions/${left.id}/complete`);
      }
    }
    const session = await api(page, "POST", `/api/campaigns/${table.id}/sessions`, {
      title: `J4b An evening nobody was told of ${project}`,
      scheduling_mode: "direct",
      // Inside the start window (D123).
      proposed_times: [new Date(Date.now() + 10 * 60_000).toISOString()],
    });

    try {
      // Neither the campaign's channel (it has none) nor the voice channel's
      // own chat takes the announcement.
      const armed = await page.request.post(`${FAKEBOT_ORIGIN}/__e2e/announce-fails`);
      expect(armed.ok()).toBe(true);
      const since = await fakebotNow(page);

      await page.goto(`/sessions/${session.id}`);
      const startIt = page.getByRole("button", { name: "Start recording" });
      await expect(startIt).toBeEnabled();
      const answered = page.waitForResponse(
        (r) => r.url().endsWith(`/api/sessions/${session.id}/record/start`) && r.request().method() === "POST",
      );
      await activate(project, startIt);
      const reply = await answered;
      // Not refused: it records (D171, the owner's choice over refusing).
      expect(reply.status()).toBe(200);
      expect((await reply.json()).announced_in).toBeNull();
      const asked = (await botRequests("/record/start", since)).find(
        (entry) => entry.body?.session_id === session.id,
      );
      // No channel to give it — not the "0" it used to send (#839).
      expect(asked.body).not.toHaveProperty("channel_id");

      await expect(
        page.getByText("Recording — but I couldn’t post the announcement.", { exact: true }),
      ).toBeVisible();
      await expect(page.getByText("Tell the table it’s being recorded.", { exact: true })).toBeVisible();
      const now = await api(page, "GET", `/api/sessions/${session.id}`);
      expect(now.status).toBe("in_progress");
      await settled(page);
      await scan(page);

      await activate(project, page.getByRole("button", { name: "Stop", exact: true }));
      await expect(page.getByRole("button", { name: "Stop", exact: true })).toHaveCount(0);
      // Stop ends the evening (SE-040's default), so it is played now.
      await expect
        .poll(async () => (await api(page, "GET", `/api/sessions/${session.id}`)).status, {
          message: "stopping should mark the evening played",
        })
        .toBe("completed");
    } finally {
      // Whatever happened above, nothing is left recording or on the
      // calendar. Best-effort: Stop may be finishing the evening at the same
      // moment, and "already played" is as good as done.
      await page.request.post(`${FAKEBOT_ORIGIN}/__e2e/reset`).catch(() => {});
      await page.request.post(`/api/sessions/${session.id}/complete`).catch(() => {});
    }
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

/** Delete every test run the campaign still has: kept, or left running. */
async function clearTests(page, campaignId) {
  const runs = await api(page, "GET", `/api/campaigns/${campaignId}/recording-tests`);
  for (const run of runs) {
    await api(page, "DELETE", `/api/campaigns/${campaignId}/recording-tests/${run.id}`);
  }
}

/** Every row in the reader's bell, by the server's pages (see J2). */
async function everyBellRow(page) {
  const rows = [];
  let before = null;
  for (let pages = 0; pages < 20; pages += 1) {
    const query = new URLSearchParams({ limit: "50" });
    if (before) query.set("before", before);
    const answer = await api(page, "GET", `/api/me/notifications?${query}`);
    rows.push(...answer.items);
    before = answer.next_before;
    if (!before) break;
  }
  return rows;
}

/** The fake bot's clock, for "what did the backend ask after this". */
async function fakebotNow(page) {
  const response = await page.request.get(`${FAKEBOT_ORIGIN}/__e2e/requests`, { params: { path: "/none" } });
  return (await response.json()).now;
}

/** Press something the way this project's person would. */
async function activate(project, target) {
  if (project === "keyboard") await target.press("Enter");
  else if (project === "phone") await target.tap();
  else await target.click();
}

/** Choose a radio: Space from the keyboard, `check()` otherwise — the input
 *  is drawn over by its label, which `check()` goes through. */
async function choose(project, radio) {
  if (project === "keyboard") {
    await radio.focus();
    await radio.press("Space");
  } else {
    await radio.check();
  }
}

/** Nothing on the page is still loading (see J2's `settled`). */
async function settled(page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
}

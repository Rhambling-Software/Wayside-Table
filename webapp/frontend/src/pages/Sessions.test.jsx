/**
 * The sessions list (CAMP-2). Every row state, every tab, both roles, and the
 * three states the old panel had that are easy to lose in a rewrite: an empty
 * tab worded for whoever is reading it, a filter that matches nothing, and a
 * list that wouldn’t load.
 *
 * The fiction is the prototype's: Dana Whitlock runs The Amberwake Accord;
 * Priya Raghunathan plays Ossian Vale.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Sessions from "./Sessions.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";
import * as seriesApi from "../api/series.js";

const mockNavigate = vi.fn();

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1" }),
  };
});

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
}));
vi.mock("../api/sessions.js", () => ({
  completeSession: vi.fn(),
  fetchSessionNotes: vi.fn(),
  fetchSessionsPage: vi.fn(),
  saveSessionNote: vi.fn(),
  uncancelSession: vi.fn(),
  uncompleteSession: vi.fn(),
}));
/* The series is read here now (CAMP-4, `IS-368`): the card above the list is
   the GM's, the "every other Monday" on a row is everyone's. */
vi.mock("../api/series.js", () => ({
  deactivateSeries: vi.fn(),
  detachSeriesFromSession: vi.fn(),
  fetchCampaignSeries: vi.fn(),
  fetchSeriesSessions: vi.fn(),
  updateSeries: vi.fn(),
}));

/* The clock a row is printed against is the reader's own, always with its
   abbreviation (D17) — so the file has to say where the reader is. */
process.env.TZ = "America/Chicago";

const CAMPAIGN = {
  id: "campaign-1",
  name: "The Amberwake Accord",
  game_system: "Pathfinder 2e",
  timezone: "America/Chicago",
};

const s = (o) => ({
  id: "s-x",
  title: null,
  scheduling_mode: "direct",
  status: "confirmed",
  confirmed_time: null,
  recap_line: null,
  time_slot_count: 0,
  ...o,
});

const LIVE = s({
  id: "s-14",
  number: 14,
  title: "The Coast Road",
  status: "in_progress",
  confirmed_time: "2026-09-22T01:00:00Z",
});
const VOTING = s({
  id: "s-15",
  number: 15,
  status: "proposed",
  scheduling_mode: "vote",
  time_slot_count: 3,
});
const PENCILLED = s({
  id: "s-16",
  number: 16,
  title: "A Bell, Slowly Rung",
  status: "proposed",
  scheduling_mode: "tentative",
  confirmed_time: "2026-10-20T01:00:00Z",
});
const CONFIRMED = s({
  id: "s-17",
  number: 17,
  title: "Ninety Miles of Fog",
  status: "confirmed",
  confirmed_time: "2026-09-29T01:00:00Z",
});
const PLAYED = s({
  id: "s-13",
  number: 13,
  title: "The Drowned Halls",
  status: "completed",
  confirmed_time: "2026-09-15T01:00:00Z",
  recap_line: "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
});
const CANCELLED = s({
  id: "s-9",
  number: 9,
  title: "A Civil Matter",
  status: "cancelled",
});

const ALL = [LIVE, VOTING, PENCILLED, CONFIRMED, PLAYED, CANCELLED];

/**
 * The rule the fiction runs on: The Amberwake Accord has met every other
 * Monday since March, and from Session 14 the sessions are made by it.
 */
const SERIES = {
  id: "series-1",
  campaign_id: "campaign-1",
  cadence: "biweekly",
  weekday: 0,
  time_of_day: "20:00",
  start_date: "2026-09-21",
  until_date: null,
  count: null,
  default_duration_minutes: 180,
  title_template: null,
  active: true,
};

function setup({ role = "gm", items = ALL, total = items.length, series = [], made = [], entries } = {}) {
  campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: role }]);
  campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
  sessionsApi.fetchSessionsPage.mockResolvedValue({ items, total });
  seriesApi.fetchCampaignSeries.mockResolvedValue(series);
  seriesApi.fetchSeriesSessions.mockResolvedValue(made);
  return render(
    <MemoryRouter initialEntries={entries ?? ["/campaigns/campaign-1/sessions"]}>
      <Sessions />
    </MemoryRouter>,
  );
}

const rows = () => Array.from(document.querySelectorAll(".slist > li"));
const rowFor = async (name) => (await screen.findByText(name)).closest("li");
const tab = (name) => screen.getByRole("tab", { name: new RegExp(`^${name}`) });

beforeEach(() => {
  mockNavigate.mockReset();
});

afterEach(() => {
  vi.clearAllMocks();
});

/* ── The tabs, and who has which ──────────────────────────────────────────── */

describe("Sessions · the tabs", () => {
  it("counts each tab to agree with the list under it", async () => {
    setup();

    await screen.findByRole("tab", { name: /Upcoming/ });
    expect(tab("Upcoming")).toHaveTextContent("4");
    expect(tab("Played")).toHaveTextContent("1");
    expect(tab("Canceled")).toHaveTextContent("1");
    expect(screen.getByText("1 played, 1 canceled, 4 coming up.")).toBeInTheDocument();
  });

  it("keeps the Cancelled tab, and New session, to the GM", async () => {
    setup({ role: "player" });

    await screen.findByRole("tab", { name: /Upcoming/ });
    expect(screen.queryByRole("tab", { name: /Canceled/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New session/ })).not.toBeInTheDocument();
  });

  // The form is a page of its own (`CA-123`), so this is a link to an address
  // and not a toggle that unfolds a panel in the middle of the list.
  it("takes the GM to the form that makes one", async () => {
    setup();

    expect(await screen.findByRole("link", { name: /New session/ })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/sessions/new",
    );
  });
});

/* ── Two sessions on one day (D299) ───────────────────────────────────────── */

describe("Sessions · also that day", () => {
  it("marks each of two upcoming sessions with the other, quietly", async () => {
    const a = s({ id: "s-a", number: 15, confirmed_time: "2030-10-21T01:00:00Z" });
    const b = s({ id: "s-b", number: 16, confirmed_time: "2030-10-21T01:30:00Z" });
    setup({ items: [a, b] });
    const rowA = (await screen.findAllByText(/^Session 15/))[0].closest("li");
    const rowB = (await screen.findAllByText(/^Session 16/))[0].closest("li");
    expect(rowA).toHaveTextContent("Also that day: Session 16");
    expect(rowB).toHaveTextContent("Also that day: Session 15");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("says nothing for sessions on different days", async () => {
    const a = s({ id: "s-a", number: 15, confirmed_time: "2030-10-07T01:00:00Z" });
    const b = s({ id: "s-b", number: 16, confirmed_time: "2030-10-21T01:00:00Z" });
    setup({ items: [a, b] });
    await screen.findAllByText(/^Session 15/);
    expect(document.body).not.toHaveTextContent("Also that day");
  });
});

/* ── One row per status (CA-144) ──────────────────────────────────────────── */

describe("Sessions · a row per status", () => {
  it("says which of the six states a row is in, in words", async () => {
    setup();

    const live = await rowFor("The Coast Road");
    expect(live).toHaveTextContent("Being played now");

    // A session out to a vote has no time yet — it has times.
    const voting = rows().find((r) => r.textContent.includes("Voting"));
    // No title yet, so it goes by its number until it has one (D86).
    expect(voting).toHaveTextContent("Session 15");
    expect(voting).toHaveTextContent("3 times");

    expect(await rowFor("A Bell, Slowly Rung")).toHaveTextContent("Penciled in");

    const confirmed = await rowFor("Ninety Miles of Fog");
    expect(confirmed).toHaveTextContent(/8:00\s?PM/);
    expect(confirmed).toHaveTextContent(/CDT/);
  });

  it("prints a row's time on the reader's clock, not the table's (D17)", async () => {
    const tz = process.env.TZ;
    process.env.TZ = "Europe/London";
    try {
      setup();
      const row = await rowFor("Ninety Miles of Fog");
      expect(row).toHaveTextContent(/2:00\s?AM/);
      expect(row).not.toHaveTextContent(/CDT/);
      // A marker for the zone, always; which one depends on the reader's
      // locale data (CLDR names British Summer Time under en-GB, not en-US).
      expect(row).toHaveTextContent(/BST|GMT\+1/);
    } finally {
      process.env.TZ = tz;
    }
  });

  it("asks for the campaign only for the one thing here that is not an instant", async () => {
    // A session's time is the reader's own (D17), so the campaign's zone is
    // not read for *that*. It is read for the abbreviation a recurrence rule
    // keeps, which is a wall clock in a named zone and not a moment (`CA-137`).
    setup();

    await screen.findByText("The Coast Road");
    expect(campaignsApi.fetchCampaign).toHaveBeenCalledWith("campaign-1");
  });

  it("gives a played row its recap line, and says when there is none (D91)", async () => {
    const user = userEvent.setup();
    setup({ items: [PLAYED, s({ id: "s-12", title: "Kettlebridge", status: "completed" })] });

    await user.click(await screen.findByRole("tab", { name: /Played/ }));

    const played = await rowFor("The Drowned Halls");
    expect(played).toHaveTextContent(
      "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
    );
    expect(await rowFor("Kettlebridge")).toHaveTextContent("No recap yet");
  });

  it("gives a dated session a second line saying where it fell in the story (#126)", async () => {
    const user = userEvent.setup();
    setup({
      items: [
        { ...PLAYED, world_range: "3–5 Mirtul, 1492 DR" },
        s({ id: "s-12", title: "Kettlebridge", status: "completed" }),
      ],
    });

    await user.click(await screen.findByRole("tab", { name: /Played/ }));

    expect(await rowFor("The Drowned Halls")).toHaveTextContent("In the story: 3–5 Mirtul, 1492 DR");
    expect(await rowFor("Kettlebridge")).not.toHaveTextContent("In the story");
  });

  it("reads a cancelled row as cancelled, and not only by its ruling", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("tab", { name: /Canceled/ }));

    const row = await rowFor("A Civil Matter");
    expect(row).toHaveTextContent("Canceled");
    expect(row.className).toContain("slist--x");
  });

  it("names a session by its title, with its number beside it (#760, D86)", async () => {
    setup();

    const row = await rowFor("The Coast Road");
    // The drawing's leading column: "S14" to the eye, "Session 14" read out.
    const n = row.querySelector(".slist__n");
    expect(n).toHaveTextContent("S14");
    expect(within(n).getByText("S14")).toHaveAttribute("aria-hidden", "true");
    expect(within(n).getByText("Session 14")).toHaveClass("sr-only");
    // The title stays the row's name, and the link's.
    expect(screen.getByRole("link", { name: "The Coast Road" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
  });

  it("keeps a canceled session's number in its row: the gap is not closed up", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("tab", { name: /Canceled/ }));

    expect((await rowFor("A Civil Matter")).querySelector(".slist__n")).toHaveTextContent("S9");
  });
});

/* ── What the GM can do from a row ────────────────────────────────────────── */

describe("Sessions · the GM's row actions", () => {
  it("carries the session into Prep, named for it (CA-145)", async () => {
    setup();

    expect(
      await screen.findByRole("link", { name: "Prep Ninety Miles of Fog" }),
    ).toHaveAttribute("href", "/sessions/s-17/prep");
  });

  it("offers a player no way into Prep", async () => {
    setup({ role: "player" });

    await screen.findByText("Ninety Miles of Fog");
    expect(
      screen.queryByRole("link", { name: "Prep Ninety Miles of Fog" }),
    ).not.toBeInTheDocument();
  });

  it("ends the session being played, from its row, with no question (CA-146)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.completeSession.mockResolvedValue({ ...LIVE, status: "completed" });

    const live = await rowFor("The Coast Road");
    await user.click(within(live).getByRole("button", { name: "Mark as played" }));

    expect(sessionsApi.completeSession).toHaveBeenCalledWith("s-14");
    // The row leaves Upcoming and the counts follow it.
    await waitFor(() => expect(tab("Played")).toHaveTextContent("2"));
  });

  it("asks before putting a played session back, and says what stays (CA-147)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.uncompleteSession.mockResolvedValue({ ...PLAYED, status: "confirmed" });

    await user.click(await screen.findByRole("tab", { name: /Played/ }));
    const row = await rowFor("The Drowned Halls");
    await user.click(within(row).getByRole("button", { name: "Mark as not played" }));

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "It moves back to Upcoming. Its recap, transcript and notes stay as they are.",
    );
    expect(dialog).toHaveAccessibleName("Mark The Drowned Halls as not played?");
    await user.click(within(dialog).getByRole("button", { name: "Mark as not played" }));
    expect(sessionsApi.uncompleteSession).toHaveBeenCalledWith("s-13");
  });

  it("keeps a played session played when the question is declined", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("tab", { name: /Played/ }));
    const row = await rowFor("The Drowned Halls");
    await user.click(within(row).getByRole("button", { name: "Mark as not played" }));
    await user.click(await screen.findByRole("button", { name: "Keep it played" }));

    expect(sessionsApi.uncompleteSession).not.toHaveBeenCalled();
  });

  it("reinstates a canceled session, and reuses one (CA-148, CA-150)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.uncancelSession.mockResolvedValue({ ...CANCELLED, status: "confirmed" });

    await user.click(await screen.findByRole("tab", { name: /Canceled/ }));
    const row = await rowFor("A Civil Matter");
    expect(within(row).getByRole("link", { name: "Reuse the session" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/sessions/new?reuse=s-9",
    );

    await user.click(within(row).getByRole("button", { name: "Put back on the calendar" }));
    expect(sessionsApi.uncancelSession).toHaveBeenCalledWith("s-9");
  });

  it("says when an action did not go through, and leaves the row alone", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.completeSession.mockRejectedValue(new Error("network down"));

    const live = await rowFor("The Coast Road");
    await user.click(within(live).getByRole("button", { name: "Mark as played" }));

    expect(await screen.findByText("Wayside Table couldn’t update the session")).toBeInTheDocument();
    expect(screen.getByText("The session is as it was.")).toBeInTheDocument();
    expect(screen.getByText("The Coast Road")).toBeInTheDocument();
  });
});

/* ── Moving a canceled session's notes (CA-149, CA-194, CA-195, CA-197) ──── */

describe("Sessions · moving a canceled session's notes", () => {
  const openMerge = async (user) => {
    await user.click(await screen.findByRole("tab", { name: /Canceled/ }));
    const row = await rowFor("A Civil Matter");
    await user.click(within(row).getByRole("button", { name: "Move the notes" }));
  };

  it("fetches the note it is about to move, and will not move until it has", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    sessionsApi.fetchSessionNotes.mockImplementation(
      () => new Promise((resolve) => { release = resolve; }),
    );

    await openMerge(user);

    expect(await screen.findByText("Loading note…")).toBeInTheDocument();
    expect(screen.getByText("Wayside Table is still loading the note.")).toBeInTheDocument();
    release({ mine: null, table: null });
  });

  /* The table note (D97) is what moves: the one note of a session everyone
     at the table reads. */
  const tableNote = (content, updated_at = "2026-09-20T19:00:00Z") => ({
    mine: null,
    table: { content, updated_at, updated_by: { id: "u-dana", name: "Dana Whitlock" } },
  });

  it("says it replaces, because it does — and only once there is a target", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchSessionNotes.mockResolvedValue(tableNote("Nobody could make Monday."));

    await openMerge(user);

    expect(await screen.findByDisplayValue("Nobody could make Monday.")).toBeInTheDocument();
    expect(screen.getByText("Choose a session to move it into.")).toBeInTheDocument();
    expect(screen.queryByText(/This replaces/)).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Move it into"), "s-13");
    expect(
      screen.getByText("This replaces The Drowned Halls’s table note."),
    ).toBeInTheDocument();
  });

  it("moves the note into the chosen session's table note, replacing it", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchSessionNotes.mockImplementation(async (id) =>
      id === "s-17"
        ? tableNote("What was there.", "2026-09-21T08:00:00Z")
        : tableNote("Nobody could make Monday."),
    );
    sessionsApi.saveSessionNote.mockResolvedValue({});

    await openMerge(user);
    await screen.findByDisplayValue("Nobody could make Monday.");
    await user.selectOptions(screen.getByLabelText("Move it into"), "s-17");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move the notes" }));

    expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith(
      "s-17",
      "table",
      "Nobody could make Monday.",
      "2026-09-21T08:00:00Z",
      "moved",
    );
  });

  it("moves into a session with no table note yet", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchSessionNotes.mockImplementation(async (id) =>
      id === "s-17" ? { mine: null, table: null } : tableNote("Nobody could make Monday."),
    );
    sessionsApi.saveSessionNote.mockResolvedValue({});

    await openMerge(user);
    await screen.findByDisplayValue("Nobody could make Monday.");
    await user.selectOptions(screen.getByLabelText("Move it into"), "s-17");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move the notes" }));

    expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith(
      "s-17",
      "table",
      "Nobody could make Monday.",
      null,
      "moved",
    );
  });

  it("says nothing was changed when it did not move", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchSessionNotes.mockResolvedValue(tableNote("Nobody could make Monday."));
    sessionsApi.saveSessionNote.mockRejectedValue(new Error("network down"));

    await openMerge(user);
    await screen.findByDisplayValue("Nobody could make Monday.");
    await user.selectOptions(screen.getByLabelText("Move it into"), "s-17");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Move the notes" }));

    expect(
      await screen.findByText(/Wayside Table couldn’t move the notes\. Nothing changed\. Try again\./),
    ).toBeInTheDocument();
  });
});

/* ── The filter (D16) ─────────────────────────────────────────────────────── */

describe("Sessions · the filter", () => {
  it("narrows the list already on screen", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByText("The Coast Road");
    await user.type(screen.getByRole("searchbox"), "fog");

    expect(screen.getByText("Ninety Miles of Fog")).toBeInTheDocument();
    expect(screen.queryByText("The Coast Road")).not.toBeInTheDocument();
  });

  it("says a filter matched nothing differently from an empty tab, and clears", async () => {
    const user = userEvent.setup();
    setup();

    await screen.findByText("The Coast Road");
    await user.type(screen.getByRole("searchbox"), "kraken");

    expect(screen.getByText(/No sessions match “kraken”\./)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear the filter" }));
    expect(await screen.findByText("The Coast Road")).toBeInTheDocument();
  });

  it("is not offered where there is nothing to narrow", async () => {
    setup({ items: [] });

    await screen.findByRole("tab", { name: /Upcoming/ });
    expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
  });

  it("also matches a played row's recap line, not only its title (D91)", async () => {
    const user = userEvent.setup();
    setup({ items: [PLAYED, s({ id: "s-12", title: "Kettlebridge", status: "completed" })] });

    await user.click(await screen.findByRole("tab", { name: /Played/ }));
    await user.type(screen.getByRole("searchbox"), "abandoned camp");

    expect(screen.getByText("The Drowned Halls")).toBeInTheDocument();
    expect(screen.queryByText("Kettlebridge")).not.toBeInTheDocument();
  });
});

/* ── Empty, and the ways of saying so (CA-143) ────────────────────────────── */

describe("Sessions · empty", () => {
  it("words an empty Upcoming as a thing to fix, for the GM", async () => {
    setup({ items: [] });

    expect(
      await screen.findByText("Nothing scheduled. Make one, or let the table vote on a few times."),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing yet.")).toBeInTheDocument();
  });

  it("words it as a thing to be told about, for a player", async () => {
    setup({ role: "player", items: [] });

    expect(
      await screen.findByText("Nothing scheduled yet. The GM will schedule the next one."),
    ).toBeInTheDocument();
  });

  it("words an empty Completed for each of them too", async () => {
    const user = userEvent.setup();
    setup({ items: [CONFIRMED] });

    await user.click(await screen.findByRole("tab", { name: /Played/ }));
    expect(
      screen.getByText("No sessions played yet. Once you mark one as played, its recap shows here."),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing played yet. 1 coming up.")).toBeInTheDocument();
  });

  it("says nothing has been cancelled, which only the GM ever reads", async () => {
    const user = userEvent.setup();
    setup({ items: [CONFIRMED] });

    await user.click(await screen.findByRole("tab", { name: /Canceled/ }));
    expect(screen.getByText("No session has been canceled.")).toBeInTheDocument();
  });
});

/* ── The rest of the list, and when it will not come ──────────────────────── */

describe("Sessions · loading the rest", () => {
  it("says how much of the list it has, and asks for the rest", async () => {
    const user = userEvent.setup();
    setup({ items: ALL, total: 14 });
    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: ALL, total: 14 });

    const more = await screen.findByRole("button", { name: "Load more (6 of 14)" });
    sessionsApi.fetchSessionsPage.mockResolvedValue({
      items: [s({ id: "s-1", title: "Nobody’s Bridge", status: "completed" })],
      total: 14,
    });
    await user.click(more);

    expect(sessionsApi.fetchSessionsPage).toHaveBeenLastCalledWith("campaign-1", {
      limit: 50,
      offset: 6,
    });
    await waitFor(() => expect(tab("Played")).toHaveTextContent("2"));
  });

  it("says so, and keeps what is already here, when the rest will not load", async () => {
    const user = userEvent.setup();
    setup({ items: ALL, total: 14 });

    const more = await screen.findByRole("button", { name: "Load more (6 of 14)" });
    sessionsApi.fetchSessionsPage.mockRejectedValue(new Error("network down"));
    await user.click(more);

    expect(
      await screen.findByText("Wayside Table couldn’t load the rest of the list"),
    ).toBeInTheDocument();
    expect(screen.getByText("What’s already here is unchanged.")).toBeInTheDocument();
    expect(screen.getByText("The Coast Road")).toBeInTheDocument();
  });

  it("reads the list again from the start when it grew in between, so no row is missed or doubled (#1733)", async () => {
    const user = userEvent.setup();
    setup({ items: ALL, total: 14 });
    const more = await screen.findByRole("button", { name: "Load more (6 of 14)" });

    const NEW = s({ id: "s-18", number: 18, title: "Made Meanwhile", status: "confirmed", confirmed_time: "2026-10-05T01:00:00Z" });
    sessionsApi.fetchSessionsPage.mockResolvedValueOnce({ items: [CANCELLED], total: 15 }).mockResolvedValueOnce({ items: [NEW, ...ALL], total: 15 });
    await user.click(more);

    expect(await screen.findByText("Made Meanwhile")).toBeInTheDocument();
    expect(sessionsApi.fetchSessionsPage).toHaveBeenLastCalledWith("campaign-1", { limit: 56 });
    expect(tab("Canceled")).toHaveTextContent("1");
  });

  it("draws a row that came back on both pages once", async () => {
    const user = userEvent.setup();
    setup({ items: ALL, total: 14 });
    const more = await screen.findByRole("button", { name: "Load more (6 of 14)" });
    sessionsApi.fetchSessionsPage.mockResolvedValue({
      items: [PLAYED, s({ id: "s-1", number: 1, title: "Nobody’s Bridge", status: "completed" })],
      total: 14,
    });
    await user.click(more);
    await waitFor(() => expect(tab("Played")).toHaveTextContent("2"));
  });

  it("reads the rows again once a series is stopped (#1733)", async () => {
    const user = userEvent.setup();
    setup({ series: [SERIES], made: [] });
    seriesApi.deactivateSeries.mockResolvedValue(null);
    await user.click(await screen.findByRole("button", { name: "Manage the series" }));
    await user.click(screen.getByRole("button", { name: "Stop the series…" }));
    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: [PLAYED], total: 1 });
    await user.click(screen.getByRole("button", { name: "Stop the series" }));
    await waitFor(() => expect(tab("Upcoming")).toHaveTextContent("0"));
  });

  it("does not offer it when the list is all of them", async () => {
    setup();

    await screen.findByText("The Coast Road");
    expect(screen.queryByRole("button", { name: /Load more/ })).not.toBeInTheDocument();
  });

  it("says what it is doing while it loads", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    sessionsApi.fetchSessionsPage.mockImplementation(() => new Promise(() => {}));
    render(
      <MemoryRouter>
        <Sessions />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Loading the sessions…")).toBeInTheDocument();
  });

  it("says so, with a way to try again, when none of it loads", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    sessionsApi.fetchSessionsPage.mockRejectedValue(new Error("network down"));
    render(
      <MemoryRouter>
        <Sessions />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Wayside Table couldn’t load the sessions")).toBeInTheDocument();
    expect(screen.getByText("Nothing has changed.")).toBeInTheDocument();

    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: ALL, total: ALL.length });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The Coast Road")).toBeInTheDocument();
  });
});

/* ── The series, where its sessions are (CAMP-4) ──────────────────────────── */

describe("Sessions · a recurring series", () => {
  const madeByIt = [
    { id: "s-14", title: "The Coast Road", status: "in_progress", confirmed_time: "2026-09-22T01:00:00Z", rescheduled: false },
    { id: "s-17", title: "Ninety Miles of Fog", status: "confirmed", confirmed_time: "2026-09-29T01:00:00Z", rescheduled: false },
  ];

  it("says what the rule does in one line, above the sessions it made (CA-153)", async () => {
    setup({ series: [SERIES], made: madeByIt });

    // The date's order is the reader's locale's, so the assertion is about
    // what the line says rather than about which of Sep and 21 comes first.
    expect(await screen.findByText(/Every other Monday ·/)).toHaveTextContent(
      /^Every other Monday · 8:00 PM CDT · 3 hours · from Mon (21 Sep|Sep 21), no end$/,
    );
    expect(screen.getByRole("button", { name: "Manage the series" })).toBeInTheDocument();
  });

  it("marks the rows the rule put there, for a player too (IS-368)", async () => {
    setup({ role: "player", series: [SERIES], made: madeByIt });

    const row = await rowFor("The Coast Road");
    // Lower-cased into the row's sentence, but Monday is a proper noun.
    expect(await within(row).findByText(/every other Monday/)).toBeInTheDocument();
    // The machine that makes them is the GM's; the sessions are everyone's.
    expect(screen.queryByRole("button", { name: "Manage the series" })).not.toBeInTheDocument();
    expect(screen.queryByText("Loading the series…")).not.toBeInTheDocument();
  });

  it("leaves a list with no series unmarked, and says nothing about one (CA-152, D20)", async () => {
    setup({ series: [] });

    await screen.findByText("The Coast Road");
    expect(screen.queryByText(/every other Monday/)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Manage the series" })).not.toBeInTheDocument();
  });

  it("says it is fetching the rule before it draws one (CA-152)", async () => {
    seriesApi.fetchCampaignSeries.mockImplementation(() => new Promise(() => {}));
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: ALL, total: ALL.length });
    render(
      <MemoryRouter>
        <Sessions />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Loading the series…")).toBeInTheDocument();
  });

  it("leaves the sessions alone when the rule will not load", async () => {
    seriesApi.fetchCampaignSeries.mockRejectedValue(new Error("network down"));
    campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: "gm" }]);
    campaignsApi.fetchCampaign.mockResolvedValue(CAMPAIGN);
    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: ALL, total: ALL.length });
    render(
      <MemoryRouter>
        <Sessions />
      </MemoryRouter>,
    );

    expect(await screen.findByText("The Coast Road")).toBeInTheDocument();
    expect(screen.queryByText("Loading the series…")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Manage the series" })).not.toBeInTheDocument();
  });

  it("opens the card the session page sent it to (IS-368)", async () => {
    setup({
      series: [SERIES],
      made: madeByIt,
      entries: ["/campaigns/campaign-1/sessions?series=series-1"],
    });

    expect(await screen.findByRole("button", { name: "Close" })).toBeInTheDocument();
    expect(screen.getByText("Change which sessions?")).toBeInTheDocument();
  });

  it("says where a series' sessions will appear, once, after it is made (CA-124)", async () => {
    setup({
      series: [SERIES],
      made: madeByIt,
      entries: [
        { pathname: "/campaigns/campaign-1/sessions", state: { seriesMade: "series-1" } },
      ],
    });

    expect(await screen.findByText("Series made")).toBeInTheDocument();
    expect(
      screen.getByText("Wayside Table adds its sessions here, 2 ahead at a time."),
    ).toBeInTheDocument();
  });

  it("does not say it on an ordinary visit", async () => {
    setup({ series: [SERIES], made: madeByIt });

    await screen.findByText("The Coast Road");
    expect(screen.queryByText("Series made")).not.toBeInTheDocument();
  });
});

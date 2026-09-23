/**
 * The sessions list (CAMP-2). Every row state, every tab, both roles, and the
 * three states the old panel had that are easy to lose in a rewrite: an empty
 * tab worded for whoever is reading it, a filter that matches nothing, and a
 * list that would not load.
 *
 * The fiction is the prototype's: Dana Whitlock runs The Amberwake Accord;
 * Priya Raghunathan plays Ossian Vale.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Sessions, { firstSentence } from "./Sessions.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";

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
  fetchMyNotes: vi.fn(),
  fetchSessionsPage: vi.fn(),
  uncancelSession: vi.fn(),
  uncompleteSession: vi.fn(),
  upsertMyNote: vi.fn(),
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
  description: null,
  scheduling_mode: "direct",
  status: "confirmed",
  confirmed_time: null,
  summary: null,
  time_slots: [],
  ...o,
});

const LIVE = s({
  id: "s-14",
  title: "The Coast Road",
  status: "in_progress",
  confirmed_time: "2026-09-22T01:00:00Z",
});
const VOTING = s({
  id: "s-15",
  status: "proposed",
  scheduling_mode: "vote",
  time_slots: [{ id: "t1" }, { id: "t2" }, { id: "t3" }],
});
const PENCILLED = s({
  id: "s-16",
  title: "A Bell, Slowly Rung",
  status: "proposed",
  scheduling_mode: "tentative",
  confirmed_time: "2026-10-20T01:00:00Z",
});
const CONFIRMED = s({
  id: "s-17",
  title: "Ninety Miles of Fog",
  status: "confirmed",
  confirmed_time: "2026-09-29T01:00:00Z",
});
const PLAYED = s({
  id: "s-13",
  title: "The Drowned Halls",
  status: "completed",
  confirmed_time: "2026-09-15T01:00:00Z",
  summary: "Flooded passage, an abandoned camp, and a ledger with a wren on it. Then the water rose.",
});
const CANCELLED = s({
  id: "s-9",
  title: "A Civil Matter",
  description: "The assayer is still waiting.",
  status: "cancelled",
});

const ALL = [LIVE, VOTING, PENCILLED, CONFIRMED, PLAYED, CANCELLED];

function setup({ role = "gm", items = ALL, total = items.length } = {}) {
  campaignsApi.fetchCampaigns.mockResolvedValue([{ ...CAMPAIGN, my_role: role }]);
  sessionsApi.fetchSessionsPage.mockResolvedValue({ items, total });
  return render(
    <MemoryRouter>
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
    expect(tab("Completed")).toHaveTextContent("1");
    expect(tab("Cancelled")).toHaveTextContent("1");
    expect(screen.getByText("1 played, 1 cancelled, 4 coming up.")).toBeInTheDocument();
  });

  it("keeps the Cancelled tab, and New session, to the GM", async () => {
    setup({ role: "player" });

    await screen.findByRole("tab", { name: /Upcoming/ });
    expect(screen.queryByRole("tab", { name: /Cancelled/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New session/ })).not.toBeInTheDocument();
  });

  it("takes the GM to the form that makes one", async () => {
    setup();

    expect(await screen.findByRole("link", { name: /New session/ })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/manage?open=session",
    );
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
    expect(voting).toHaveTextContent("Untitled session");
    expect(voting).toHaveTextContent("3 times");

    expect(await rowFor("A Bell, Slowly Rung")).toHaveTextContent("Pencilled in");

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

  it("does not ask for the campaign at all", async () => {
    // The zone was the only thing this page ever wanted from it, and a
    // session's time is the reader's own now.
    setup();

    await screen.findByText("The Coast Road");
    expect(campaignsApi.fetchCampaign).not.toHaveBeenCalled();
  });

  it("gives a played row its recap's first line, and says when there is none", async () => {
    const user = userEvent.setup();
    setup({ items: [PLAYED, s({ id: "s-12", title: "Kettlebridge", status: "completed" })] });

    await user.click(await screen.findByRole("tab", { name: /Completed/ }));

    const played = await rowFor("The Drowned Halls");
    expect(played).toHaveTextContent(
      "Flooded passage, an abandoned camp, and a ledger with a wren on it.",
    );
    expect(played).not.toHaveTextContent("Then the water rose");
    expect(await rowFor("Kettlebridge")).toHaveTextContent("No recap yet");
  });

  it("reads a cancelled row as cancelled, and not only by its ruling", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("tab", { name: /Cancelled/ }));

    const row = await rowFor("A Civil Matter");
    expect(row).toHaveTextContent("Cancelled");
    expect(row.className).toContain("slist--x");
  });

  it("names a session by its title and never by a number (#760)", async () => {
    setup();

    await screen.findByText("The Coast Road");
    expect(document.querySelector(".slist").textContent).not.toMatch(/\bS1\d\b/);
    expect(screen.getByRole("link", { name: "The Coast Road" })).toHaveAttribute(
      "href",
      "/sessions/s-14",
    );
  });
});

/* ── What the GM can do from a row ────────────────────────────────────────── */

describe("Sessions · the GM's row actions", () => {
  it("carries the session into Prep, named for it (CA-145)", async () => {
    setup();

    expect(
      await screen.findByRole("link", { name: "Prep Ninety Miles of Fog" }),
    ).toHaveAttribute("href", "/campaigns/campaign-1/planning?tool=session_prep&session=s-17");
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
    await waitFor(() => expect(tab("Completed")).toHaveTextContent("2"));
  });

  it("asks before putting a played session back, and says what stays (CA-147)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.uncompleteSession.mockResolvedValue({ ...PLAYED, status: "confirmed" });

    await user.click(await screen.findByRole("tab", { name: /Completed/ }));
    const row = await rowFor("The Drowned Halls");
    await user.click(within(row).getByRole("button", { name: "Mark as not played" }));

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toHaveTextContent(
      "It moves back to Upcoming. Its recap, transcript and notes stay exactly as they are.",
    );
    expect(dialog).toHaveAccessibleName("Mark The Drowned Halls as not played?");
    await user.click(within(dialog).getByRole("button", { name: "Mark as not played" }));
    expect(sessionsApi.uncompleteSession).toHaveBeenCalledWith("s-13");
  });

  it("keeps a played session played when the question is declined", async () => {
    const user = userEvent.setup();
    setup();

    await user.click(await screen.findByRole("tab", { name: /Completed/ }));
    const row = await rowFor("The Drowned Halls");
    await user.click(within(row).getByRole("button", { name: "Mark as not played" }));
    await user.click(await screen.findByRole("button", { name: "Keep it played" }));

    expect(sessionsApi.uncompleteSession).not.toHaveBeenCalled();
  });

  it("reinstates a cancelled session, and reuses one (CA-148, CA-150)", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.uncancelSession.mockResolvedValue({ ...CANCELLED, status: "confirmed" });

    await user.click(await screen.findByRole("tab", { name: /Cancelled/ }));
    const row = await rowFor("A Civil Matter");
    expect(within(row).getByRole("link", { name: "Reuse" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/manage?open=session&reuse=s-9",
    );

    await user.click(within(row).getByRole("button", { name: "Reinstate" }));
    expect(sessionsApi.uncancelSession).toHaveBeenCalledWith("s-9");
  });

  it("says when an action did not go through, and leaves the row alone", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.completeSession.mockRejectedValue(new Error("network down"));

    const live = await rowFor("The Coast Road");
    await user.click(within(live).getByRole("button", { name: "Mark as played" }));

    expect(await screen.findByText("That did not go through")).toBeInTheDocument();
    expect(screen.getByText("The session is as it was.")).toBeInTheDocument();
    expect(screen.getByText("The Coast Road")).toBeInTheDocument();
  });
});

/* ── Moving a cancelled session's notes (CA-149, CA-194, CA-195, CA-197) ──── */

describe("Sessions · moving a cancelled session's notes", () => {
  const openMerge = async (user) => {
    await user.click(await screen.findByRole("tab", { name: /Cancelled/ }));
    const row = await rowFor("A Civil Matter");
    await user.click(within(row).getByRole("button", { name: "Merge notes" }));
  };

  it("fetches the note it is about to move, and will not move until it has", async () => {
    const user = userEvent.setup();
    setup();
    let release;
    sessionsApi.fetchMyNotes.mockImplementation(
      () => new Promise((resolve) => { release = resolve; }),
    );

    await openMerge(user);

    expect(await screen.findByText("Loading note…")).toBeInTheDocument();
    expect(screen.getByText("The note is still being fetched.")).toBeInTheDocument();
    release([]);
  });

  it("says it replaces, because it does — and only once there is a target", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchMyNotes.mockResolvedValue([
      { visibility: "public", content: "Nobody could make Monday." },
    ]);

    await openMerge(user);

    expect(await screen.findByDisplayValue("Nobody could make Monday.")).toBeInTheDocument();
    expect(screen.getByText("Choose a session to move it into.")).toBeInTheDocument();
    expect(screen.queryByText(/This replaces/)).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Move it into"), "s-13");
    expect(
      screen.getByText("This replaces The Drowned Halls’s existing note."),
    ).toBeInTheDocument();
  });

  it("moves the note into the session chosen", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchMyNotes.mockResolvedValue([
      { visibility: "public", content: "Nobody could make Monday." },
    ]);
    sessionsApi.upsertMyNote.mockResolvedValue({});

    await openMerge(user);
    await screen.findByDisplayValue("Nobody could make Monday.");
    await user.selectOptions(screen.getByLabelText("Move it into"), "s-17");
    await user.click(screen.getByRole("button", { name: "Move the notes" }));

    expect(sessionsApi.upsertMyNote).toHaveBeenCalledWith(
      "s-17",
      "Nobody could make Monday.",
      "public",
    );
  });

  it("says nothing was changed when it did not move", async () => {
    const user = userEvent.setup();
    setup();
    sessionsApi.fetchMyNotes.mockResolvedValue([
      { visibility: "public", content: "Nobody could make Monday." },
    ]);
    sessionsApi.upsertMyNote.mockRejectedValue(new Error("network down"));

    await openMerge(user);
    await screen.findByDisplayValue("Nobody could make Monday.");
    await user.selectOptions(screen.getByLabelText("Move it into"), "s-17");
    await user.click(screen.getByRole("button", { name: "Move the notes" }));

    expect(
      await screen.findByText(/The notes did not move\. Nothing was changed — try again\./),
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
      await screen.findByText("Nothing scheduled yet. The GM will put the next one up."),
    ).toBeInTheDocument();
  });

  it("words an empty Completed for each of them too", async () => {
    const user = userEvent.setup();
    setup({ items: [CONFIRMED] });

    await user.click(await screen.findByRole("tab", { name: /Completed/ }));
    expect(
      screen.getByText("No sessions played yet. Once one is marked as played, its recap turns up here."),
    ).toBeInTheDocument();
    expect(screen.getByText("Nothing played yet. 1 coming up.")).toBeInTheDocument();
  });

  it("says nothing has been cancelled, which only the GM ever reads", async () => {
    const user = userEvent.setup();
    setup({ items: [CONFIRMED] });

    await user.click(await screen.findByRole("tab", { name: /Cancelled/ }));
    expect(screen.getByText("Nothing has been cancelled.")).toBeInTheDocument();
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
    await waitFor(() => expect(tab("Completed")).toHaveTextContent("2"));
  });

  it("says so, and keeps what is already here, when the rest will not load", async () => {
    const user = userEvent.setup();
    setup({ items: ALL, total: 14 });

    const more = await screen.findByRole("button", { name: "Load more (6 of 14)" });
    sessionsApi.fetchSessionsPage.mockRejectedValue(new Error("network down"));
    await user.click(more);

    expect(
      await screen.findByText("The rest of the list could not be loaded"),
    ).toBeInTheDocument();
    expect(screen.getByText("What is already here is unchanged.")).toBeInTheDocument();
    expect(screen.getByText("The Coast Road")).toBeInTheDocument();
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

    expect(await screen.findByText("The sessions could not be loaded")).toBeInTheDocument();
    expect(screen.getByText("Nothing in this campaign has changed.")).toBeInTheDocument();

    sessionsApi.fetchSessionsPage.mockResolvedValue({ items: ALL, total: ALL.length });
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("The Coast Road")).toBeInTheDocument();
  });
});

describe("firstSentence", () => {
  it("stops at the first full stop, and copes with none", () => {
    expect(firstSentence("One. Two.")).toBe("One.");
    expect(firstSentence("No stop at all")).toBe("No stop at all");
    expect(firstSentence("")).toBeNull();
    expect(firstSentence(null)).toBeNull();
  });
});

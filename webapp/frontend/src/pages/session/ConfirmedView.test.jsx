/**
 * A confirmed session (SESS-2, #730): the lead, the GM's meta line, at risk,
 * When (with the calendar, Move it and how the time was picked), Are you in?,
 * Previously on, the GM's Recording, the notes, and Manage.
 *
 * The fiction is the prototype's (`testData.js`). The reader is in Chicago,
 * which is the table's zone too; a traveller moves the *table's* zone. "Now"
 * is Wednesday noon, five days before Monday's session — only `Date` is
 * faked, never the timers (#803).
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage, { confirmedSections } from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as shelfApi from "../../api/shelf.js";
import * as seriesApi from "../../api/series.js";
import { ApiError } from "../../api/client.js";
import { pageKey } from "../../components/session/PreviouslyOn.jsx";
import {
  COLD,
  MEMBERS,
  MON,
  NOTES,
  NOW,
  RSVPS,
  VOTES,
  confirmedSession,
  rsvpsFrom,
} from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  // Read by a played session only; here it only has to exist (#730).
  fetchAttendance: vi.fn(),
  fetchSessionPlay: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  confirmSession: vi.fn(),
  cancelSession: vi.fn(),
  completeSession: vi.fn(),
  reopenForVoting: vi.fn(),
  updateSession: vi.fn(),
  fetchRsvps: vi.fn(),
  setMyRsvp: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  fetchReschedulePreview: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({ fetchShelf: vi.fn(), fetchShelfColdOpen: vi.fn(), fetchSessionReveals: vi.fn() }));
vi.mock("../../api/series.js", () => ({
  fetchCampaignSeries: vi.fn(),
  detachSeriesFromSession: vi.fn(),
}));
/* What a played session reads, for the one test that plays it (#730). */
vi.mock("../../api/highlights.js", () => ({
  fetchSessionHighlights: vi.fn(async () => []),
  fetchLineOfTheNight: vi.fn(async () => null),
}));
vi.mock("../../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(async () => []),
  fetchSessionXp: vi.fn(async () => []),
  fetchSessionGold: vi.fn(async () => []),
}));
vi.mock("./RecordingPanel.jsx", () => ({
  default: () => <div>The recording panel</div>,
}));

const SERIES = {
  id: "series-1",
  campaign_id: "c-1",
  cadence: "biweekly",
  weekday: 0,
  time_of_day: "20:00",
  default_duration_minutes: 180,
  active: true,
};

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s-14"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
        <Route path="/sessions/:id/table" element={<div>The table</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = (o = {}) => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(confirmedSession({ my_role: "gm", ...o }));
};

const section = async (name) =>
  (await screen.findByRole("heading", { level: 2, name })).closest("section");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(NOW);
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  localStorage.clear();
  sessionsApi.fetchSession.mockResolvedValue(confirmedSession());
  sessionsApi.fetchVotes.mockResolvedValue(VOTES);
  sessionsApi.fetchRsvps.mockResolvedValue(RSVPS);
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD);
  seriesApi.fetchCampaignSeries.mockResolvedValue([SERIES]);
});

afterEach(() => {
  vi.useRealTimers();
});

/* ── The head ─────────────────────────────────────────────────────────────── */

describe("the head", () => {
  it("leads with the reader's day, how far off it is, and who is coming", async () => {
    renderPage();
    expect(
      await screen.findByText("Monday, in five days. Three in, one maybe."),
    ).toBeInTheDocument();
  });

  it("gives a player no meta line and no Manage", async () => {
    renderPage();
    await section("When");
    expect(screen.queryByRole("link", { name: /Prep this session/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move the session" })).not.toBeInTheDocument();
  });

  it("tells the GM which series made it, with the way to manage it, and Prep", async () => {
    asGm({ series_id: "series-1" });
    renderPage();
    expect(await screen.findByText(/Made by the series · every other Monday/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Manage the series" })).toHaveAttribute(
      "href",
      "/campaigns/c-1/sessions?series=series-1",
    );
    expect(screen.getByRole("link", { name: /Prep this session/ })).toHaveAttribute(
      "href",
      "/sessions/s-14/prep",
    );
  });

  it("has no series half for a session no series made", async () => {
    asGm();
    renderPage();
    await screen.findByRole("link", { name: /Prep this session/ });
    expect(screen.queryByText(/Made by the series/)).not.toBeInTheDocument();
    expect(seriesApi.fetchCampaignSeries).not.toHaveBeenCalled();
  });
});

/* ── Just confirmed (D50) ─────────────────────────────────────────────────── */

describe("just confirmed from penciled in", () => {
  const justConfirmed = {
    scheduling_mode: "tentative",
    time_slots: [{ id: "t-pen", proposed_time: MON }],
    updated_at: "2026-09-16T15:00:00Z", // two hours ago
  };

  it("tells the GM the soft answers carried over", async () => {
    asGm(justConfirmed);
    sessionsApi.fetchRsvps.mockResolvedValue(
      rsvpsFrom({ "u-priya": "yes", "u-marcus": "yes", "u-tomas": "maybe" }, "2026-09-14T00:00:00Z"),
    );
    renderPage();
    expect(await screen.findByText("Confirmed", { selector: ".banner__t" })).toBeInTheDocument();
    expect(
      screen.getByText(
        "The three answers you had while it was penciled in carry over. Everyone else is asked now.",
      ),
    ).toBeInTheDocument();
  });

  it("does not count an answer given after it was confirmed", async () => {
    asGm(justConfirmed);
    sessionsApi.fetchRsvps.mockResolvedValue([
      ...rsvpsFrom({ "u-priya": "yes" }, "2026-09-14T00:00:00Z").filter((r) => r.user_id !== "u-ines"),
      { ...MEMBERS[4], status: "no", responded_at: "2026-09-16T16:00:00Z" },
    ]);
    renderPage();
    expect(
      await screen.findByText(
        "The 1 answer you had while it was penciled in carries over. Quest Board is asking everyone else now.",
      ),
    ).toBeInTheDocument();
  });

  it("is gone once it is days old, and never shown for a session that was voted on", async () => {
    asGm({ ...justConfirmed, updated_at: "2026-09-10T00:00:00Z" });
    const { unmount } = renderPage();
    await screen.findByText("Monday, in five days. Three in, one maybe.");
    expect(screen.queryByText(/carry over/)).not.toBeInTheDocument();
    unmount();

    asGm({ updated_at: "2026-09-16T15:00:00Z" });
    renderPage();
    await screen.findByText("Monday, in five days. Three in, one maybe.");
    expect(screen.queryByText(/carry over/)).not.toBeInTheDocument();
  });
});

/* ── At risk (SE-017) ─────────────────────────────────────────────────────── */

describe("at risk", () => {
  const risky = { at_risk: true, at_risk_detail: { likely_attendance: 3, quorum_min_players: 4 } };

  it("tells a player it is below what the campaign needs, and that nothing is cancelled", async () => {
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession(risky));
    renderPage();
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("At risk — below the four this campaign needs");
    await waitFor(() =>
      expect(alert).toHaveTextContent(
        "Three have said yes. Nothing has been canceled and nobody has to do anything.",
      ),
    );
  });

  it("tells the GM it is below the four they set", async () => {
    asGm(risky);
    renderPage();
    expect(await screen.findByRole("alert")).toHaveTextContent("At risk — below the four you set");
  });

  it("says nothing when it is not at risk", async () => {
    renderPage();
    await section("When");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

/* ── When ─────────────────────────────────────────────────────────────────── */

describe("when", () => {
  it("gives the one time in the reader's zone with its abbreviation (D17)", async () => {
    renderPage();
    const when = await section("When");
    expect(when.textContent).toMatch(/8:00\s?PM\s\S+/);
    expect(when).not.toHaveTextContent("The table calls this");
  });

  it("reconciles to the table's day only when the table's is another day", async () => {
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession({ campaign_timezone: "Europe/London" }));
    renderPage();
    const when = await section("When");
    expect(when).toHaveTextContent("The table calls this Tuesday’s session.");
    expect(when.textContent).not.toMatch(/BST|GMT\+1/);
  });

  it("offers the calendar as a menu named for what each way does, lasting as the series plans", async () => {
    asGm({ series_id: "series-1" });
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    renderPage();
    await screen.findByText(/Made by the series/);
    await userEvent.click(screen.getByRole("button", { name: /Add to your calendar/ }));
    const menu = screen.getByRole("menu", { name: "Add to your calendar" });
    expect(within(menu).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([
      "Google Calendar ↗ (opens in a new tab)",
      "Apple Calendar, Outlook and others (.ics)",
    ]);
    await userEvent.click(within(menu).getByRole("menuitem", { name: /Google Calendar/ }));
    const url = new URL(open.mock.calls[0][0]);
    // Three hours, the series' default duration — not four.
    expect(url.searchParams.get("dates")).toBe("20260922T010000Z/20260922T040000Z");
    expect(url.searchParams.get("text")).toBe("Session 14");
    open.mockRestore();
  });

  it("offers no calendar once the evening has started (SE-150)", async () => {
    vi.setSystemTime(Date.parse(MON) + 60_000);
    renderPage();
    await section("When");
    expect(screen.queryByRole("button", { name: /Add to your calendar/ })).not.toBeInTheDocument();
  });

  it("folds how the time was picked, with each time's points and the one confirmed", async () => {
    renderPage();
    const when = await section("When");
    const fold = within(when).getByText("How the time was picked").closest("details");
    await waitFor(() =>
      expect(fold).toHaveTextContent("4 times offered · Mon, Sep 21 won with 7 points"),
    );
    const rows = within(fold).getAllByRole("listitem");
    expect(rows).toHaveLength(4);
    expect(rows[0]).toHaveTextContent("7 points · 4 answered");
    expect(rows[0]).toHaveTextContent("Confirmed");
    expect(rows[1]).not.toHaveTextContent("Confirmed");
  });

  it("has nothing to fold for a time that was set, not voted on", async () => {
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ scheduling_mode: "direct", time_slots: [{ id: "t-1", proposed_time: MON }] }),
    );
    renderPage();
    await section("When");
    expect(screen.queryByText("How the time was picked")).not.toBeInTheDocument();
  });

  it("lets the GM move it, saying everyone is asked again (D99)", async () => {
    asGm();
    sessionsApi.updateSession.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Move the session" }));
    const form = screen.getByRole("form", { name: "Move it to" });
    expect(form).toHaveTextContent("Quest Board tells everyone who has answered and asks them again.");
    fireEvent.change(within(form).getByLabelText("Day"), { target: { value: "2026-09-22" } });
    await userEvent.click(within(form).getByRole("button", { name: "Move the session" }));
    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-14", {
        reschedule_time: "2026-09-23T01:00:00.000Z",
        expected_updated_at: "2026-09-12T00:00:00Z",
      }),
    );
  });
});

/* ── Are you in? (SE-025 to SE-027, IS-231) ───────────────────────────────── */

describe("are you in?", () => {
  it("asks with three pressed-or-not answers, and says what was saved", async () => {
    sessionsApi.setMyRsvp.mockResolvedValue({});
    renderPage();
    const who = await section("Are you in?");
    const group = await within(who).findByRole("group", { name: "Are you in?" });
    expect(within(group).getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
    expect(within(who).getByText("Saved. You’re in.")).toBeInTheDocument();

    await userEvent.click(within(group).getByRole("button", { name: "Maybe" }));
    expect(sessionsApi.setMyRsvp).toHaveBeenCalledWith("s-14", "maybe");
    expect(await within(who).findByText("Saved. You’re a maybe.")).toBeInTheDocument();
  });

  it("says it did not save, and keeps what the server has", async () => {
    sessionsApi.setMyRsvp.mockRejectedValue(new ApiError("Nope", 500));
    renderPage();
    const who = await section("Are you in?");
    const group = await within(who).findByRole("group", { name: "Are you in?" });
    await userEvent.click(within(group).getByRole("button", { name: "No" }));
    const alert = await within(who).findByRole("alert");
    expect(alert).toHaveTextContent("Quest Board couldn’t save your answer");
    expect(alert).toHaveTextContent("It still says what it said before.");
    expect(within(group).getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
    expect(within(alert).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("counts the players at the table, and prints each character with their own pronouns", async () => {
    renderPage();
    const who = await section("Are you in?");
    expect(await within(who).findByText("4 of 5 players have answered")).toBeInTheDocument();
    const rows = within(who).getAllByRole("listitem");
    const ossian = rows.find((r) => r.textContent.includes("Ossian Vale"));
    // Ossian is he/him; Priya, who plays him, is she/her (IS-231).
    expect(ossian).toHaveTextContent("Ossian Vale he/him");
    expect(ossian).toHaveTextContent("Priya Raghunathan");
    expect(rows.find((r) => r.textContent.includes("Sister Quill"))).toHaveTextContent("No answer");
  });

  it("says who is coming wouldn’t load, and the rest is fine", async () => {
    sessionsApi.fetchRsvps.mockRejectedValue(new ApiError("Nope", 500));
    renderPage();
    const who = await section("Are you in?");
    expect(await within(who).findByText("Quest Board couldn’t load who is coming")).toBeInTheDocument();
    expect(within(who).getByText("The rest of this page is fine.")).toBeInTheDocument();
  });
});

/* ── Previously on (IS-006, SE-006 to SE-009) ─────────────────────────────── */

describe("previously on", () => {
  it("gives where the story stopped, the quests still open, and the cards carried", async () => {
    renderPage();
    const prev = await section("Previously on");
    expect(prev).toHaveTextContent("The flooded halls gave up one thing worth keeping.");
    expect(prev).toHaveTextContent("The ledger, under a stone at the tideline");
    expect(within(prev).getByRole("link", { name: "Read all of Session 13" })).toHaveAttribute(
      "href",
      "/sessions/s-13",
    );
    const quests = within(prev).getAllByRole("listitem");
    expect(quests[0]).toHaveTextContent("The Tidewatch ledgerOpen");
    expect(quests[1]).toHaveTextContent("Where Sister Quill has beenNew last time");
    expect(prev).toHaveTextContent("Three cards carried forward from last time.");
  });

  it("hides to its heading, remembered for this session and this reader, and shows again", async () => {
    renderPage();
    const prev = await section("Previously on");
    await userEvent.click(within(prev).getByRole("button", { name: "Hide “Previously on”" }));
    expect(prev).not.toHaveTextContent("The flooded halls");
    expect(localStorage.getItem(pageKey("s-14", "u-priya"))).toBe("1");
    await userEvent.click(within(prev).getByRole("button", { name: "Show" }));
    expect(prev).toHaveTextContent("The flooded halls");
    expect(localStorage.getItem(pageKey("s-14", "u-priya"))).toBeNull();
  });

  it("says it wouldn’t load, with Try again and no Hide", async () => {
    shelfApi.fetchShelfColdOpen.mockRejectedValueOnce(new ApiError("Nope", 500));
    renderPage();
    const prev = await section("Previously on");
    expect(prev).toHaveTextContent("Last time’s recap wouldn’t load");
    expect(prev).toHaveTextContent("The rest of this page is fine.");
    expect(within(prev).queryByRole("button", { name: "Hide “Previously on”" })).not.toBeInTheDocument();
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD);
    await userEvent.click(within(prev).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/The flooded halls gave up/)).toBeInTheDocument();
  });

  it("is not there at all for a first session", async () => {
    shelfApi.fetchShelfColdOpen.mockResolvedValue({ previously_on: null, open_loops: [], carried_count: 0 });
    renderPage();
    await section("Are you in?");
    await waitFor(() => expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { name: /Previously on/ })).not.toBeInTheDocument();
  });
});

/* ── Recording and notes ──────────────────────────────────────────────────── */

describe("the GM's recording, and the notes", () => {
  it("gives the GM the recording panel under #recording, led by 'Not recorded yet'", async () => {
    asGm();
    renderPage();
    const rec = await section("Recording");
    expect(rec).toHaveAttribute("id", "recording");
    expect(rec).toHaveTextContent("Not recorded yet.");
    expect(within(rec).getByRole("link", { name: "Open the table" })).toHaveAttribute(
      "href",
      "/sessions/s-14/table",
    );
    expect(within(rec).getByText("The recording panel")).toBeInTheDocument();
  });

  it("gives a player no recording section (D10)", async () => {
    renderPage();
    await section("Notes");
    expect(screen.queryByRole("heading", { name: /Recording/ })).not.toBeInTheDocument();
  });

  it("asks for notes before the reader's Monday", async () => {
    renderPage();
    const notes = await section("Notes");
    expect(await within(notes).findByPlaceholderText("Anything to remember before Monday")).toBeInTheDocument();
  });
});

/* ── Manage (D52) ─────────────────────────────────────────────────────────── */

async function openManage() {
  await userEvent.click(await screen.findByRole("button", { name: /Manage/ }));
  return screen.getByRole("menu", { name: "Manage" });
}

describe("Manage, for the GM", () => {
  it("holds the everyday first and the destructive last and apart", async () => {
    asGm({ series_id: "series-1" });
    renderPage();
    const menu = await openManage();
    const groups = menu.querySelectorAll(".menu__list");
    expect(groups).toHaveLength(2);
    expect(within(groups[0]).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([
      "Edit the title and description",
      "Set up the calendar",
      "Mark as played",
      "Take it out of the series",
    ]);
    expect(within(groups[1]).getAllByRole("menuitem").map((i) => i.textContent)).toEqual([
      "Put it back on the calendar on the calendar to a vote",
      "Cancel the session",
    ]);
  });

  it("offers no 'Take it out of the series' for a session no series made", async () => {
    asGm();
    renderPage();
    const menu = await openManage();
    expect(within(menu).queryByRole("menuitem", { name: "Take it out of the series" })).not.toBeInTheDocument();
  });

  it("marks it played after asking, and then the played page takes over", async () => {
    asGm();
    sessionsApi.completeSession.mockResolvedValue({});
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Mark as played" }));
    const dialog = screen.getByRole("dialog", { name: "Mark Session 14 as played?" });
    expect(dialog).toHaveTextContent(
      "It moves to Played, and Quest Board stops asking who’s in. Quest Board processes any recording as usual.",
    );
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession({ status: "completed", my_role: "gm" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Mark as played" }));
    expect(sessionsApi.completeSession).toHaveBeenCalledWith("s-14");
    // A played session is the Read tab's now (SESS-3).
    expect(await screen.findByRole("heading", { level: 2, name: "What happened" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("Played");
  });

  it("says when marking it played did not go through, and that it is still on", async () => {
    asGm();
    sessionsApi.completeSession.mockRejectedValue(new ApiError("Nope", 500));
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Mark as played" }));
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Mark as played" }),
    );
    const alerts = await screen.findAllByRole("alert");
    const failed = alerts.find((a) => a.textContent.includes("was not marked as played"));
    expect(failed).toHaveTextContent("Session 14 was not marked as played");
    expect(failed).toHaveTextContent("It’s still confirmed, and nothing changed. Try again.");
  });

  it("takes it out of the series after asking", async () => {
    asGm({ series_id: "series-1" });
    seriesApi.detachSeriesFromSession.mockResolvedValue({});
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Take it out of the series" }));
    const dialog = screen.getByRole("dialog", { name: "Take Session 14 out of the series?" });
    expect(dialog).toHaveTextContent("It stays on the calendar as it is");
    await userEvent.click(within(dialog).getByRole("button", { name: "Take it out" }));
    await waitFor(() => expect(seriesApi.detachSeriesFromSession).toHaveBeenCalledWith("s-14"));
  });

  it("goes back to voting, saying the answers go, with no 'add a time instead'", async () => {
    asGm();
    sessionsApi.reopenForVoting.mockResolvedValue({});
    renderPage();
    await screen.findByText("Monday, in five days. Three in, one maybe.");
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Put it back on the calendar on the calendar to a vote" }));
    const dialog = screen.getByRole("dialog", { name: "Put this back to a vote?" });
    // Five answered, Dana among them.
    expect(dialog).toHaveTextContent("The five answers you already have are deleted");
    expect(within(dialog).queryByRole("button", { name: "add a time instead" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the vote" }));
    await waitFor(() => expect(sessionsApi.reopenForVoting).toHaveBeenCalled());
  });

  it("cancels, asking by the reader's weekday", async () => {
    asGm();
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Cancel the session" }));
    expect(screen.getByRole("dialog", { name: "Cancel Monday’s session?" })).toBeInTheDocument();
  });
});

/* ── The shell's place ────────────────────────────────────────────────────── */

describe("its headings, for the Contents", () => {
  it("are When · Are you in? · Previously on · Notes, with the GM's Recording before Notes", () => {
    expect(confirmedSections({ isGm: false, recap: true }).map((s) => s.label)).toEqual([
      "When",
      "Are you in?",
      "Previously on",
      "Notes",
    ]);
    expect(confirmedSections({ isGm: true, recap: true }).map((s) => s.id)).toEqual([
      "when",
      "who",
      "prev",
      "recording",
      "notes",
    ]);
    // A first session has no recap, and so no heading for one.
    expect(confirmedSections({ isGm: false, recap: false }).map((s) => s.id)).toEqual([
      "when",
      "who",
      "notes",
    ]);
  });
});

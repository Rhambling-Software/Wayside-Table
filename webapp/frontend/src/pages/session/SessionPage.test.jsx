/**
 * The session page (#730): which drawing a session gets, the page's own
 * states, its head, and the GM's actions through Manage.
 *
 * The fiction is the prototype's (`testData.js`): Dana Whitlock runs The
 * Amberwake Accord; Priya Raghunathan plays Ossian Vale. The reader's zone is
 * pinned to Chicago, which is also the table's.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage, { viewOf } from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as availabilityApi from "../../api/availability.js";
import * as shelfApi from "../../api/shelf.js";
import * as seriesApi from "../../api/series.js";
import { ApiError } from "../../api/client.js";
import {
  COLD,
  MEMBERS,
  MON,
  NOTES,
  RSVPS,
  TUE,
  VOTES,
  cancelledSession,
  confirmedSession,
  liveSession,
  pencilledSession,
  playedSession,
  voteSession,
} from "./testData.js";
import * as highlightsApi from "../../api/highlights.js";
import * as lootApi from "../../api/loot.js";
import * as discussionsApi from "../../api/discussions.js";
import * as safetyApi from "../../api/safety.js";
import * as calendarApi from "../../api/worldCalendar.js";
import { HARPTOS } from "../../calendar/testCalendars.js";
import { useCampaignAi } from "../../hooks/useCampaignAi.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));

vi.mock("../../api/sessions.js", () => ({
  // A played session's reads (#730, SESS-3).
  fetchAttendance: vi.fn(),
  fetchNewSummary: vi.fn(() => Promise.resolve({ allowed: false, reason: null, transcript_edited: false })),
  fetchSessionEventLog: vi.fn(),
  fetchSessionPlay: vi.fn(),
  setMyTranscriptFeedback: vi.fn(),
  clearMyTranscriptFeedback: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  submitVote: vi.fn(),
  deleteVote: vi.fn(),
  addTimeslot: vi.fn(),
  removeTimeslot: vi.fn(),
  confirmSession: vi.fn(),
  cancelSession: vi.fn(),
  deleteSession: vi.fn(),
  reopenForVoting: vi.fn(),
  updateSession: vi.fn(),
  fetchRsvps: vi.fn(),
  setMyRsvp: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  fetchReschedulePreview: vi.fn(),
  completeSession: vi.fn(),
  uncancelSession: vi.fn(),
  fetchSessions: vi.fn(),
  // The GM's Review tab (SESS-4).
  fetchPendingCorrections: vi.fn(),
  fetchSummaryVersions: vi.fn(),
  fetchTranscriptVersions: vi.fn(),
  fetchProcessAgain: vi.fn(),
  fetchSummaryRecomposeStatus: vi.fn(),
  fetchSpeakerStats: vi.fn(async () => []),
  fetchLatestSummarisationRun: vi.fn(async () => null),
  fetchAttendanceProposals: vi.fn(async () => ({ proposals: [], unmatched_speakers: [] })),
  fetchCharacterPins: vi.fn(async () => []),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
/* The in-world calendar (#126): read when the GM opens "In the story". */
vi.mock("../../api/worldCalendar.js", () => ({ fetchCalendar: vi.fn() }));
vi.mock("../../api/availability.js", () => ({ fetchCampaignAvailability: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  fetchShelfColdOpen: vi.fn(),
  fetchSessionReveals: vi.fn(),
}));
vi.mock("../../api/series.js", () => ({
  fetchCampaignSeries: vi.fn(),
  detachSeriesFromSession: vi.fn(),
}));
vi.mock("../../api/highlights.js", () => ({
  fetchSessionHighlights: vi.fn(),
  fetchLineOfTheNight: vi.fn(async () => null),
}));
vi.mock("../../api/safety.js", () => ({ sendToTheGms: vi.fn(async () => ({ sent: true })) }));
vi.mock("../../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(),
  fetchSessionXp: vi.fn(),
  fetchSessionGold: vi.fn(),
}));
/* Talk (lane 7): the tab's count and the threads about the session. */
vi.mock("../../api/discussions.js", () => ({
  fetchTalkCounts: vi.fn(),
  fetchThreads: vi.fn(),
}));
/* The recording panel is lane 5's, mounted unchanged; here it only has to be
   there or not. */
vi.mock("./RecordingPanel.jsx", () => ({
  default: () => <div>The recording panel</div>,
}));

function renderPage(path = "/sessions/s-14") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
        <Route path="/sessions/:id/review" element={<SessionPage tab="review" />} />
        <Route path="/sessions/:id/talk" element={<SessionPage tab="talk" />} />
        <Route path="/dashboard" element={<div>Your campaigns page</div>} />
        <Route path="/campaigns/:id/settings/calendar" element={<div>The calendar settings</div>} />
        <Route path="/campaigns/:id/sessions" element={<div>The Sessions list</div>} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = () => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
};

/** The state chip beside the heading says `word` — waited for, as it may change. */
const chipSays = (word) =>
  waitFor(() =>
    expect(
      screen.getByRole("heading", { level: 1 }).parentElement.querySelector(".chip"),
    ).toHaveTextContent(word),
  );

beforeEach(() => {
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(voteSession());
  sessionsApi.fetchVotes.mockResolvedValue(VOTES);
  sessionsApi.fetchRsvps.mockResolvedValue([]);
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  availabilityApi.fetchCampaignAvailability.mockResolvedValue({ members: [] });
  shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD);
  seriesApi.fetchCampaignSeries.mockResolvedValue([]);
  sessionsApi.fetchAttendance.mockResolvedValue([]);
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: null, created_at: null, events: [] });
  shelfApi.fetchSessionReveals.mockResolvedValue([]);
  highlightsApi.fetchSessionHighlights.mockResolvedValue([]);
  sessionsApi.fetchPendingCorrections.mockResolvedValue({ corrections: [] });
  sessionsApi.fetchSummaryVersions.mockResolvedValue([]);
  sessionsApi.fetchTranscriptVersions.mockResolvedValue([]);
  sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: false, reason: null, estimate_minutes: null });
  sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: null });
  discussionsApi.fetchTalkCounts.mockResolvedValue({ discussions_unread: 0, about: { threads: 0, open: 0 }, safety_waiting: null });
  discussionsApi.fetchThreads.mockResolvedValue({ threads: [], next_cursor: null });
  sessionsApi.fetchSpeakerStats.mockResolvedValue([]);
  shelfApi.fetchShelf.mockResolvedValue([]);
  lootApi.fetchSessionLoot.mockResolvedValue([]);
  lootApi.fetchSessionXp.mockResolvedValue([]);
  lootApi.fetchSessionGold.mockResolvedValue([]);
});

/* ── Which drawing ────────────────────────────────────────────────────────── */

describe("the dispatcher", () => {
  it("draws a vote for a proposed session in vote mode", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { level: 1, name: "Session 14" })).toBeInTheDocument();
    expect(screen.getByText("Finding a time")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Times to vote on" })).toBeInTheDocument();
  });

  it("draws penciled in for a proposed session in tentative mode", async () => {
    sessionsApi.fetchSession.mockResolvedValue(pencilledSession());
    renderPage();
    expect(await screen.findByText("Penciled in")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "When" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Could you make it?" })).toBeInTheDocument();
  });

  it("draws a confirmed session", async () => {
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession());
    sessionsApi.fetchRsvps.mockResolvedValue(RSVPS);
    renderPage();
    await chipSays("Confirmed");
    expect(screen.getByRole("heading", { level: 2, name: "When" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Are you in?" })).toBeInTheDocument();
  });

  it("draws a session being played", async () => {
    sessionsApi.fetchSession.mockResolvedValue(liveSession());
    renderPage();
    await chipSays("Being played now");
    expect(screen.getByRole("link", { name: "Open the table" })).toBeInTheDocument();
  });

  it("draws a canceled session", async () => {
    sessionsApi.fetchSession.mockResolvedValue(cancelledSession());
    renderPage("/sessions/s-9");
    await chipSays("Canceled");
    expect(screen.getByRole("heading", { level: 1, name: "A Civil Matter" })).toBeInTheDocument();
  });

  it("draws a played session's Read tab (SESS-3)", async () => {
    sessionsApi.fetchSession.mockResolvedValue(playedSession());
    renderPage("/sessions/s-13");
    await chipSays("Played");
    expect(screen.getByRole("heading", { level: 2, name: "What happened" })).toBeInTheDocument();
  });

  it("says it could not draw a status it does not know, rather than guess", async () => {
    sessionsApi.fetchSession.mockResolvedValue(
      voteSession({ status: "archived", scheduling_mode: "direct", confirmed_time: MON }),
    );
    renderPage();
    expect(await screen.findByRole("heading", { level: 1, name: "Wayside Table couldn’t load this session" })).toBeInTheDocument();
    expect(screen.getByText("Nothing in it has changed.")).toBeInTheDocument();
    expect(screen.queryByText("Finding a time")).not.toBeInTheDocument();
  });

  it("draws a proposed session nobody put to a vote as penciled in", async () => {
    // A "direct" session is confirmed when it is made; a proposed one comes
    // only from an import, with its one time waiting to be confirmed.
    sessionsApi.fetchSession.mockResolvedValue(
      pencilledSession({ scheduling_mode: "direct" }),
    );
    renderPage();
    expect(await screen.findByText("Penciled in")).toBeInTheDocument();
  });

  it("names the drawings by status and mode", () => {
    expect(viewOf({ status: "proposed", scheduling_mode: "vote" })).toBe("vote");
    expect(viewOf({ status: "proposed", scheduling_mode: "tentative" })).toBe("pencilled");
    expect(viewOf({ status: "proposed", scheduling_mode: "direct" })).toBe("pencilled");
    expect(viewOf({ status: "confirmed", scheduling_mode: "vote" })).toBe("confirmed");
    expect(viewOf({ status: "confirmed", scheduling_mode: "tentative" })).toBe("confirmed");
    expect(viewOf({ status: "in_progress" })).toBe("live");
    expect(viewOf({ status: "cancelled" })).toBe("cancelled");
    expect(viewOf({ status: "completed" })).toBe("read");
    expect(viewOf({ status: "archived" })).toBeNull();
  });
});

/* ── Flag a concern (T2(a), IS-210; lane 7) ───────────────────────────────── */

describe("flagging a concern about the session", () => {
  it("is a quiet door at the foot of a played session, and the flag names the session", async () => {
    sessionsApi.fetchSession.mockResolvedValue(playedSession());
    renderPage("/sessions/s-13");
    await chipSays("Played");
    await userEvent.click(screen.getByRole("button", { name: "Flag a concern" }));
    const dialog = screen.getByRole("dialog", { name: "Flag something to the GM" });
    expect(dialog).toHaveTextContent("About Session 13. No name is stored with it.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send it" }));
    expect(within(dialog).getByRole("textbox")).toHaveAttribute("aria-invalid", "true");
    expect(within(dialog).getByRole("textbox")).toHaveAccessibleDescription(/Write what you want to flag first\.$/);
    await userEvent.type(within(dialog).getByRole("textbox"), "The drowning scene went on.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Send it" }));
    await waitFor(() =>
      expect(safetyApi.sendToTheGms).toHaveBeenCalledWith("c-1", {
        kind: "concern",
        text: "The drowning scene went on.",
        sessionId: "s-13",
      }),
    );
  });

  it("is there while the session is being played", async () => {
    sessionsApi.fetchSession.mockResolvedValue(liveSession());
    renderPage();
    await chipSays("Being played now");
    expect(screen.getByRole("button", { name: "Flag a concern" })).toBeInTheDocument();
  });

  it("is not on a session still to come, nor on the GM's page", async () => {
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession());
    const { unmount } = renderPage();
    await chipSays("Confirmed");
    expect(screen.queryByRole("button", { name: "Flag a concern" })).not.toBeInTheDocument();
    unmount();

    asGm();
    sessionsApi.fetchSession.mockResolvedValue(playedSession({ my_role: "gm" }));
    renderPage("/sessions/s-13");
    await chipSays("Played");
    expect(screen.queryByRole("button", { name: "Flag a concern" })).not.toBeInTheDocument();
  });
});

/* ── A played session's Review tab (D27) ──────────────────────────────────── */

describe("the Review tab", () => {
  it("gives the GM the head, the tabs and every section of Review", async () => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(playedSession({ my_role: "gm" }));
    renderPage("/sessions/s-13/review");
    expect(await screen.findByRole("heading", { level: 2, name: "Still to do" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "The recording" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "The summary" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "The events it was built from" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Who was there" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Highlights" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: "The Drowned Halls" })).toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Review" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Read" })).toHaveAttribute("href", "/sessions/s-13");
    // Read is not drawn under it.
    expect(screen.queryByRole("heading", { level: 2, name: "What happened" })).not.toBeInTheDocument();
  });

  it("sends a player who opens it to the session itself", async () => {
    sessionsApi.fetchSession.mockResolvedValue(playedSession());
    renderPage("/sessions/s-13/review");
    expect(await screen.findByRole("heading", { level: 2, name: "What happened" })).toBeInTheDocument();
    // A player's bar is Read and Talk (IS-202); Review is the GM's.
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).queryByRole("link", { name: /Review/ })).not.toBeInTheDocument();
    expect(within(tabs).getByRole("link", { name: "Read" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Talk" })).toHaveAttribute("href", "/sessions/s-13/talk");
  });
});

/* ── Talk (SESS-6, lane 7) ─────────────────────────────────────────────────── */

describe("the Talk tab", () => {
  it("lists the threads about a played session, with the open ones counted", async () => {
    discussionsApi.fetchTalkCounts.mockResolvedValue({ discussions_unread: 1, about: { threads: 2, open: 1 }, safety_waiting: null });
    discussionsApi.fetchThreads.mockResolvedValue({
      threads: [
        {
          id: "t1",
          kind: "discussion",
          state: "open",
          title: "Who is holding the manifest now?",
          started_by: { user_id: "u-tomas", name: "Tomás", is_gm: false },
          started_by_you: false,
          created_at: "2026-09-17T19:00:00Z",
          last_post_at: "2026-09-17T19:00:00Z",
          reply_count: 5,
          about: { kind: "session", id: "s-13", label: "Session 13" },
          audience: { kind: "table", people: [], by: "players", gms: [] },
          following: false,
          unread: 0,
        },
      ],
      next_cursor: null,
    });
    sessionsApi.fetchSession.mockResolvedValue(playedSession());
    renderPage("/sessions/s-13/talk");
    expect(await screen.findByRole("link", { name: "Who is holding the manifest now?" })).toHaveAttribute(
      "href",
      "/campaigns/c-1/discussions/t1",
    );
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Talk 1" })).toHaveAttribute("aria-current", "page");
    expect(discussionsApi.fetchThreads).toHaveBeenCalledWith("c-1", { session_id: "s-13" }, expect.anything());
    // Read's sections are not drawn under it.
    expect(screen.queryByRole("heading", { level: 2, name: "What happened" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Start a thread about this/ })).toHaveAttribute(
      "href",
      "/campaigns/c-1/discussions/new?session=s-13",
    );
  });

  it("gives a session that has not been played the session and Talk (T1(a))", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession());
    renderPage("/sessions/s-14");
    const tabs = await screen.findByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "The session" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: "Talk" })).toHaveAttribute("href", "/sessions/s-14/talk");
  });

  it("says nothing has been said yet", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession());
    renderPage("/sessions/s-14/talk");
    expect(await screen.findByText("Nothing has been said about this session yet.")).toBeInTheDocument();
  });

  it("sends anybody to the session itself when it has not been played", async () => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm" }));
    renderPage("/sessions/s-14/review");
    expect(await screen.findByRole("heading", { level: 2, name: "Times to vote on" })).toBeInTheDocument();
  });
});

/* ── The page's own states ────────────────────────────────────────────────── */

describe("the page's states", () => {
  it("says it is loading the session", async () => {
    sessionsApi.fetchSession.mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(screen.getByText("Session")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Loading the session…");
  });

  it.each([404, 403])("says a %s session is not here, with two ways on", async (code) => {
    sessionsApi.fetchSession.mockRejectedValue(new ApiError("Nope", code));
    renderPage();
    expect(
      await screen.findByRole("heading", { level: 1, name: "This session isn’t here" }),
    ).toBeInTheDocument();
    expect(
      screen.getByText("Someone may have deleted it, or the link is from another campaign."),
    ).toBeInTheDocument();
    // Arrived from outside (an email, a bookmark): there is no list to go
    // back to that the server would name, so it goes to the reader's
    // campaigns.
    expect(screen.getByRole("link", { name: "Back to Sessions" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    await userEvent.click(screen.getByRole("link", { name: "Your campaigns" }));
    expect(await screen.findByText("Your campaigns page")).toBeInTheDocument();
  });

  it("says when it could not load for its own reasons, and tries again", async () => {
    sessionsApi.fetchSession
      .mockRejectedValueOnce(new ApiError("Server error", 500))
      .mockResolvedValue(voteSession());
    renderPage();
    await screen.findByText("Something went wrong on our side");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Finding a time")).toBeInTheDocument();
  });
});

/* ── The head ─────────────────────────────────────────────────────────────── */

describe("the head", () => {
  it("labels the session by number, heads it by its title, and says what it is about", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ title: "The Coast Road" }));
    renderPage();
    expect(
      await screen.findByRole("heading", { level: 1, name: "The Coast Road" }),
    ).toBeInTheDocument();
    expect(screen.getByText("Session 14")).toBeInTheDocument();
    expect(
      screen.getByText("Kettlebridge, and whoever keeps the assay office’s books. Bring the ledger."),
    ).toBeInTheDocument();
  });

  it("leads a vote with who has answered", async () => {
    renderPage();
    expect(
      await screen.findByText("No time yet. 5 people need to answer, and 4 have."),
    ).toBeInTheDocument();
  });

  it("gives a player no Manage", async () => {
    renderPage();
    await screen.findByText("Finding a time");
    expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
  });
});

/* ── Manage (D52) ─────────────────────────────────────────────────────────── */

async function openManage() {
  await userEvent.click(await screen.findByRole("button", { name: /Manage/ }));
  return screen.getByRole("menu", { name: "Manage" });
}

describe("In the story (#126)", () => {
  const dated = {
    world_calendar: true,
    world_range: "3–5 Mirtul, 1492 DR",
    world_moons: [{ name: "Selûne", phase: "full", fraction: 0.5 }],
  };

  it("says under the head where the session was in the story, to every member", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession(dated));
    renderPage();
    const line = await screen.findByText(/In the story:/);
    expect(line).toHaveTextContent("In the story: 3–5 Mirtul, 1492 DR · Selûne full");
    // A player has no way to change it.
    expect(screen.queryByRole("button", { name: "Change when it was in the story" })).not.toBeInTheDocument();
  });

  it("says nothing when the session has no dates", async () => {
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ world_calendar: true, world_range: null }));
    renderPage();
    await screen.findByRole("heading", { level: 1 });
    expect(screen.queryByText(/In the story:/)).not.toBeInTheDocument();
  });

  it("gives the GM 'In the story…' in Manage when the campaign has a calendar, and opens it", async () => {
    asGm();
    calendarApi.fetchCalendar.mockResolvedValue({ definition: HARPTOS, revision: 1, today: null });
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm", world_calendar: true }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /Manage/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "In the story…" }));
    expect(await screen.findByRole("dialog", { name: "In the story" })).toBeInTheDocument();
  });

  it("gives the GM a Change beside the dates", async () => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ ...dated, my_role: "gm" }));
    renderPage();
    expect(await screen.findByRole("button", { name: "Change when it was in the story" })).toBeInTheDocument();
  });

  it.each(["review", "talk"])("opens from Change on the %s tab too (#1733)", async (where) => {
    asGm();
    calendarApi.fetchCalendar.mockResolvedValue({ definition: HARPTOS, revision: 1, today: null });
    sessionsApi.fetchSession.mockResolvedValue(playedSession({ ...dated, my_role: "gm" }));
    renderPage(`/sessions/s-13/${where}`);
    await userEvent.click(await screen.findByRole("button", { name: "Change when it was in the story" }));
    expect(await screen.findByRole("dialog", { name: "In the story" })).toBeInTheDocument();
  });

  it("points the GM at the calendar's settings when there is none", async () => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm", world_calendar: false }));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /Manage/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Set up the calendar" }));
    expect(await screen.findByText("The calendar settings")).toBeInTheDocument();
  });
});

describe("Manage, for the GM", () => {
  beforeEach(() => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm" }));
  });

  it("holds a vote's rarer actions, the destructive ones last and apart", async () => {
    renderPage();
    const menu = await openManage();
    const items = within(menu).getAllByRole("menuitem").map((i) => i.textContent);
    expect(items).toEqual([
      "Edit the title and description",
      "Set up the calendar",
      "Start the vote again",
      "Cancel the session",
    ]);
    const groups = menu.querySelectorAll(".menu__list");
    expect(groups).toHaveLength(2);
    expect(groups[1]).toHaveTextContent("Start the vote againCancel the session");
  });

  it("holds penciled in's, with letting the table vote among the everyday ones", async () => {
    sessionsApi.fetchSession.mockResolvedValue(pencilledSession({ my_role: "gm" }));
    renderPage();
    const menu = await openManage();
    const groups = menu.querySelectorAll(".menu__list");
    expect(groups[0]).toHaveTextContent("Edit the title and descriptionSet up the calendarLet the table vote instead");
    expect(groups[1]).toHaveTextContent("Cancel the session");
  });

  it("edits the title and description against the version it loaded", async () => {
    sessionsApi.updateSession.mockResolvedValue({});
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Edit the title and description" }));
    const dialog = screen.getByRole("dialog", { name: "Edit the title and description" });
    await userEvent.type(within(dialog).getByLabelText("Title"), "The Coast Road");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the title and description" }));

    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-14", {
        title: "The Coast Road",
        description: "Kettlebridge, and whoever keeps the assay office’s books. Bring the ledger.",
        expected_updated_at: "2026-09-12T00:00:00Z",
      }),
    );
  });

  it("keeps what was typed when someone else saved first", async () => {
    sessionsApi.updateSession.mockRejectedValue(new ApiError("Changed", 409));
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Edit the title and description" }));
    const dialog = screen.getByRole("dialog", { name: "Edit the title and description" });
    await userEvent.type(within(dialog).getByLabelText("Title"), "The Coast Road");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save the title and description" }));

    expect(
      await within(dialog).findByText("Someone else changed this session while you were editing"),
    ).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Title")).toHaveValue("The Coast Road");
  });

  it("cancels, saying why, and then shows the cancelled session", async () => {
    sessionsApi.cancelSession.mockResolvedValue({});
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Cancel the session" }));
    // A vote has no day yet, so it is asked by number.
    const dialog = screen.getByRole("dialog", { name: "Cancel Session 14?" });
    expect(dialog).toHaveTextContent("The notes and times stay");
    const why = within(dialog).getByLabelText("Why, for the people you’re telling");
    expect(why).toHaveAttribute("placeholder", "3 of us are out and I have no voice");
    await userEvent.type(why, "Three of us are out");

    sessionsApi.fetchSession.mockResolvedValue(
      voteSession({ status: "cancelled", my_role: "gm", cancel_reason: "Three of us are out" }),
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Cancel the session" }));

    await waitFor(() =>
      expect(sessionsApi.cancelSession).toHaveBeenCalledWith("s-14", "Three of us are out"),
    );
    await chipSays("Canceled");
    expect(screen.getByRole("heading", { level: 2, name: "Why" }).closest("section")).toHaveTextContent(
      "Three of us are out",
    );
  });

  it("offers Delete only while the server says nothing has happened on the session (D298)", async () => {
    renderPage();
    const menu = await openManage();
    expect(within(menu).queryByRole("menuitem", { name: /Delete/ })).not.toBeInTheDocument();
  });

  it("puts Delete last, beside Cancel, when the session is empty", async () => {
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ my_role: "gm", can_delete: true }),
    );
    renderPage();
    const menu = await openManage();
    const groups = menu.querySelectorAll(".menu__list");
    expect(groups[groups.length - 1]).toHaveTextContent("Cancel the sessionDelete the session…");
  });

  it("asks what deleting costs in two short sentences, then goes to the Sessions list", async () => {
    sessionsApi.deleteSession.mockResolvedValue(null);
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ my_role: "gm", can_delete: true, series_id: "ser-1" }),
    );
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Delete the session…" }));
    const dialog = screen.getByRole("dialog", { name: "Delete Session 14?" });
    expect(dialog).toHaveTextContent("Wayside Table deletes it permanently and tells nobody. This can’t be undone.");
    expect(dialog).toHaveTextContent("The series won’t make it again.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete the session" }));

    await waitFor(() => expect(sessionsApi.deleteSession).toHaveBeenCalledWith("s-14"));
    expect(await screen.findByText("The Sessions list")).toBeInTheDocument();
  });

  it("says nothing about a series for a session that is in none", async () => {
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ my_role: "gm", can_delete: true, series_id: null }),
    );
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Delete the session…" }));
    expect(screen.getByRole("dialog", { name: "Delete Session 14?" })).not.toHaveTextContent(
      "series",
    );
  });

  it("keeps the session and says why when it was refused", async () => {
    sessionsApi.deleteSession.mockRejectedValue(
      new ApiError("Something has happened on this session, so it can only be cancelled.", 409),
    );
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ my_role: "gm", can_delete: true }),
    );
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Delete the session…" }));
    const dialog = screen.getByRole("dialog", { name: "Delete Session 14?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Delete the session" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "it can only be cancelled",
    );
    expect(screen.queryByText("The Sessions list")).not.toBeInTheDocument();
  });

  it("asks a pencilled-in session's cancel by the reader's weekday", async () => {
    sessionsApi.fetchSession.mockResolvedValue(pencilledSession({ my_role: "gm" }));
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Cancel the session" }));
    expect(screen.getByRole("dialog", { name: "Cancel Monday’s session?" })).toBeInTheDocument();
  });

  it("starts the vote again, saying what it costs, with the times offered back", async () => {
    sessionsApi.reopenForVoting.mockResolvedValue({});
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Start the vote again" }));
    const dialog = screen.getByRole("dialog", { name: "Put this back to a vote?" });
    expect(dialog).toHaveTextContent("Wayside Table deletes the 4 answers you already have");
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the vote" }));

    await waitFor(() => expect(sessionsApi.reopenForVoting).toHaveBeenCalled());
    const [, times] = sessionsApi.reopenForVoting.mock.calls[0];
    expect(times.map((t) => Date.parse(t))).toEqual(
      voteSession().time_slots.map((s) => Date.parse(s.proposed_time)),
    );
  });

  it("shows the server's sentence when the vote could not start", async () => {
    sessionsApi.reopenForVoting.mockRejectedValue(
      new ApiError("A vote offers two to five times.", 422),
    );
    renderPage();
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Start the vote again" }));
    const dialog = screen.getByRole("dialog", { name: "Put this back to a vote?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the vote" }));
    expect(await within(dialog).findByText("A vote offers two to five times.")).toBeInTheDocument();
  });

  it("lets the table vote instead of a pencilled-in time, saying the answers are cleared (D100)", async () => {
    sessionsApi.fetchSession.mockResolvedValue(pencilledSession({ my_role: "gm" }));
    sessionsApi.fetchRsvps.mockResolvedValue([
      { user_id: "u-priya", display_name: "Priya Raghunathan", status: "yes" },
      { user_id: "u-marcus", display_name: "Marcus", status: "maybe" },
      { user_id: "u-tomas", display_name: "Tomás", status: "no" },
    ]);
    sessionsApi.reopenForVoting.mockResolvedValue({});
    renderPage();
    await screen.findByText("3 of 5 have said");
    const menu = await openManage();
    await userEvent.click(within(menu).getByRole("menuitem", { name: "Let the table vote instead" }));
    const dialog = screen.getByRole("dialog", { name: "Let the table vote instead?" });
    expect(dialog).toHaveTextContent("The vote replaces the 3 answers so far.");
    // One time is not a vote.
    await userEvent.click(within(dialog).getByRole("button", { name: "Start the vote" }));
    expect(within(dialog).getByText("Offer at least 2 times.")).toBeInTheDocument();
    expect(sessionsApi.reopenForVoting).not.toHaveBeenCalled();
  });
});

/* ── A GM action that failed (SE-153) ─────────────────────────────────────── */

describe("a GM action that failed", () => {
  beforeEach(() => {
    asGm();
    sessionsApi.fetchSession.mockResolvedValue(voteSession({ my_role: "gm" }));
  });

  it("says what did not happen and that nothing changed, over a page still all there", async () => {
    sessionsApi.confirmSession.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Confirm Monday" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Wayside Table couldn’t confirm Session 14");
    expect(alert).toHaveTextContent(
      "Something went wrong on our side. The vote is still open, and nothing changed. Try again.",
    );
    expect(screen.getByRole("table")).toBeInTheDocument();

    sessionsApi.confirmSession.mockResolvedValue({});
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sessionsApi.confirmSession).toHaveBeenCalledTimes(2));
    expect(sessionsApi.confirmSession).toHaveBeenLastCalledWith("s-14", "t-mon");
  });

  it("reads the session again after a 409, so Try again can go through (#1732)", async () => {
    const mine = confirmedSession({ my_role: "gm", updated_at: "v1" });
    sessionsApi.fetchSession.mockResolvedValue(mine);
    sessionsApi.updateSession.mockImplementation(async (_id, body) => {
      if (body.expected_updated_at !== "v2") throw new ApiError("Changed", 409);
      return {};
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Move the session" }));
    const form = screen.getByRole("form", { name: "Move it to" });
    fireEvent.change(within(form).getByLabelText("Day"), { target: { value: "2026-09-22" } });
    sessionsApi.fetchSession.mockResolvedValue({ ...mine, updated_at: "v2" });
    await userEvent.click(within(form).getByRole("button", { name: "Move the session" }));

    const alert = (await screen.findByText(/^Someone else changed this session just now/)).closest(
      "[role=alert]",
    );
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(sessionsApi.updateSession).toHaveBeenCalledTimes(2));
    expect(sessionsApi.updateSession.mock.calls[1][1].expected_updated_at).toBe("v2");
    await waitFor(() => expect(screen.queryByRole("button", { name: "Try again" })).not.toBeInTheDocument());
  });

  it("confirms the time ahead, named by its weekday, and then shows the confirmed session", async () => {
    sessionsApi.confirmSession.mockResolvedValue({});
    renderPage();
    const confirm = await screen.findByRole("button", { name: "Confirm Monday" });
    sessionsApi.fetchSession.mockResolvedValue(
      voteSession({ status: "confirmed", confirmed_time: MON, my_role: "gm" }),
    );
    await userEvent.click(confirm);
    expect(sessionsApi.confirmSession).toHaveBeenCalledWith("s-14", "t-mon");
    await chipSays("Confirmed");
  });

  it("names the date as well when two times share the weekday", async () => {
    const nextMon = "2026-09-29T01:00:00Z";
    sessionsApi.fetchSession.mockResolvedValue(
      voteSession({
        my_role: "gm",
        time_slots: [
          { id: "t-mon", proposed_time: MON },
          { id: "t-mon2", proposed_time: nextMon },
          { id: "t-tue", proposed_time: TUE },
        ],
      }),
    );
    renderPage();
    expect(await screen.findByRole("button", { name: /^Confirm Mon, Sep 21/ })).toBeInTheDocument();
  });
});

/* ── The campaign's switch for AI features (#1857) ────────────────────────── */


describe("AI features, on a session", () => {
  afterEach(() => useCampaignAi.mockReset());
  const off = () => useCampaignAi.mockReturnValue({ on: false, known: true, writing: null, recording: null });

  it("draws no recording while they are off", async () => {
    asGm();
    off();
    sessionsApi.fetchSession.mockResolvedValue(confirmedSession({ my_role: "gm" }));
    renderPage();
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByText("The recording panel")).toBeNull());
    expect(screen.queryByRole("heading", { level: 2, name: /recording/i })).toBeNull();
  });

  it("keeps a recording that was made before, with nothing to run again", async () => {
    asGm();
    off();
    sessionsApi.fetchSession.mockResolvedValue(playedSession({ my_role: "gm" }));
    renderPage("/sessions/s-13/review");
    expect(await screen.findByRole("heading", { level: 2, name: "The recording" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Rewrite|Look again|Transcribe the recording again|Summarize the transcript again/ })).toBeNull();
    expect(screen.getByRole("button", { name: "Edit it yourself" })).toBeInTheDocument();
  });
});

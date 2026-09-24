import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import SessionDetail from "./SessionDetail.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";
import * as lootApi from "../api/loot.js";
import * as highlightsApi from "../api/highlights.js";
import * as shelfApi from "../api/shelf.js";
import { whenText } from "../utils/when.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", display_name: "GM", is_admin: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "session-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/DateTimePicker.jsx", () => ({
  default: ({ value = "", onChange = () => {} }) => (
    <input
      aria-label="date-time-picker"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  ),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchMembers: vi.fn(),
  fetchCampaign: vi.fn(),
  fetchSessionTitleSuggestions: vi.fn(),
  regenerateSessionTitleSuggestions: vi.fn(),
}));

vi.mock("../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(),
  fetchSessionXp: vi.fn(),
  fetchSessionGold: vi.fn(),
}));

vi.mock("../api/highlights.js", () => ({
  fetchSessionHighlights: vi.fn(),
  createHighlight: vi.fn(),
  updateHighlight: vi.fn(),
  deleteHighlight: vi.fn(),
}));

// The cold-open panel (#388) mounts on confirmed/in-progress sessions for
// every member, so like the RSVP read above it needs a resolved default —
// seeded in `beforeEach` rather than `renderPage`, so a test wanting a recap
// can simply say so before rendering.
vi.mock("../api/shelf.js", () => ({
  fetchShelfColdOpen: vi.fn(),
}));

const COLD_OPEN_EMPTY = {
  previously_on: null,
  open_loops: [],
  carried_count: 0,
};

vi.mock("../api/sessions.js", () => ({
  applyAttendanceProposals: vi.fn(),
  approveSessionContent: vi.fn(),
  cancelSession: vi.fn(),
  completeSession: vi.fn(),
  confirmSession: vi.fn(),
  dismissAttendanceProposals: vi.fn(),
  fetchAttendance: vi.fn(),
  // Default: no proposals, so the banner is opt-in per test (mirrors the
  // loot/XP/gold session-scoped reads below). `vi.clearAllMocks()` in
  // `afterEach` clears call history but not this implementation.
  fetchAttendanceProposals: vi.fn().mockResolvedValue({ proposals: [], unmatched_speakers: [] }),
  // Default: no run recorded, which is what every session summarised before
  // #332 returns. The provenance note is opt-in per test (#358).
  fetchLatestSummarisationRun: vi.fn().mockResolvedValue(null),
  // Default: no verified events, so the "everything that happened" disclosure
  // (#568) is opt-in per test and every existing summary test renders exactly
  // what it did before.
  fetchSessionEventLog: vi.fn().mockResolvedValue({ run_id: null, created_at: null, events: [] }),
  // Default: no regenerate was ever asked for (#424), so the correction
  // controls are the only part of it a test has to opt into.
  fetchSummaryRecomposeStatus: vi.fn().mockResolvedValue({
    status: null,
    error: null,
    requested_at: null,
    run_id: null,
    stale: false,
  }),
  recomposeSummary: vi.fn(),
  restorePreviousSummary: vi.fn(),
  fetchMyNotes: vi.fn(),
  // RecordingPanel (#386) mounts on every GM session page and asks the server
  // once on mount. Default to a definite "nothing is recording" so the panel
  // settles into its Idle state instead of the "Unknown" one a rejected read
  // would leave it in.
  fetchRecordingLive: vi.fn().mockResolvedValue({ active: false }),
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
  // The RSVP panel (#370) mounts on confirmed/tentative sessions, so like the
  // proposals read above it needs a resolved default or every confirmed-session
  // test in this file explodes on an undefined promise.
  fetchRsvps: vi.fn().mockResolvedValue([]),
  setMyRsvp: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  generateLoreProposals: vi.fn(),
  // Editing a live slate one slot at a time (#371).
  addTimeslot: vi.fn(),
  removeTimeslot: vi.fn(),
  reopenForVoting: vi.fn(),
  retryAudio: vi.fn(),
  setAttendance: vi.fn(),
  unapproveSessionContent: vi.fn(),
  updateSession: vi.fn(),
  upsertMyNote: vi.fn(),
}));

function buildSession(status, overrides = {}) {
  return {
    id: "session-1",
    campaign_id: "campaign-1",
    title: "Session One",
    description: null,
    scheduling_mode: "direct",
    status,
    confirmed_time: "2026-04-21T20:00:00Z",
    end_time: null,
    session_notes: null,
    created_by: "user-1",
    created_at: "2026-04-20T20:00:00Z",
    time_slots: [],
    recording_url: null,
    transcript: null,
    summary: null,
    canonical_names: [],
    transcript_updated_at: null,
    audio_processing_status: null,
    audio_processing_error: null,
    transcript_feedback_counts: null,
    erasure_notes: null,
    content_approved_at: null,
    content_approved_by_id: null,
    ...overrides,
  };
}

// myNotes lets tests seed the private/public note panels (with an updated_at
// token) without hand-rolling the whole renderPage call each time (#403).
async function renderPage(status, overrides = {}, myNotes = [], votes = []) {
  campaignsApi.fetchMembers.mockResolvedValue([
    { user_id: "user-1", role: "gm", display_name: "GM" },
  ]);
  // A fixed campaign timezone so scheduling conversions are deterministic (#95).
  campaignsApi.fetchCampaign.mockResolvedValue({
    id: "campaign-1",
    timezone: "America/Chicago",
    // RecordingPanel disables Start without one, which is the truth about a
    // campaign with no Discord server but not what most of these tests are
    // about (#386).
    guild_id: "guild-1",
  });
  sessionsApi.fetchSession.mockResolvedValue(buildSession(status, overrides));
  sessionsApi.fetchVotes.mockResolvedValue(votes);
  sessionsApi.fetchMyNotes.mockResolvedValue(myNotes);
  sessionsApi.fetchAttendance.mockResolvedValue([]);
  // TitleSuggestions only mounts inside the (opt-in) GM edit form; default to
  // no suggestions so tests that don't open the edit form never touch this.
  campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({ suggestions: [], generated_at: null });
  // Loot/XP/gold default to unresolved-but-tolerated (Promise.all wraps a
  // plain `undefined` fine, and the component falls back to `?? []`); tests
  // that care about the section set lootApi mocks explicitly before calling
  // renderPage.

  // SessionHighlights calls `.then` directly on the return value (no
  // Promise.all wrapper), so it needs an actual resolved promise by default;
  // tests that care about highlights override this before calling renderPage.
  highlightsApi.fetchSessionHighlights.mockResolvedValue([]);

  await act(async () => {
    render(
      <MemoryRouter>
        <SessionDetail />
      </MemoryRouter>
    );
  });
}

describe("SessionDetail", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", display_name: "GM", is_admin: false };
    window.localStorage.clear();
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD_OPEN_EMPTY);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows the complete control for confirmed sessions", async () => {
    await renderPage("confirmed");

    expect(await screen.findByRole("button", { name: "Complete Session" })).toBeInTheDocument();
  });

  it("hides the complete control for completed sessions", async () => {
    await renderPage("completed");

    expect(await screen.findByRole("heading", { level: 2, name: "Session One" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Complete Session" })).not.toBeInTheDocument();
  });

  it("offers to suggest wiki updates when session context exists", async () => {
    await renderPage("completed", { summary: "A big reveal happened." });

    expect(await screen.findByRole("button", { name: "Suggest wiki updates" })).toBeInTheDocument();
  });

  // ── RSVP (#370) ────────────────────────────────────────────────────────────
  // "Are you in?" is the new session page's now (#730, `AreYouIn`); this page
  // only draws a played session, which asks nobody.

  it("does not ask a played session whether anyone is in", async () => {
    await renderPage("completed");

    expect(await screen.findByRole("heading", { level: 2, name: "Session One" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Are you in?" })).not.toBeInTheDocument();
  });

  it("puts the recording controls on the session page itself", async () => {
    await renderPage("in_progress");

    // No "Recording →" link to a second screen any more (#386) — the controls
    // are here.
    expect(await screen.findByRole("heading", { name: "Recording" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "▶ Start Recording" })).toBeEnabled();
    expect(screen.queryByRole("link", { name: "Recording →" })).not.toBeInTheDocument();
  });

  // ── Cancel / reschedule controls ───────────────────────────────────────────

  it("shows the cancel control for confirmed sessions that haven't started", async () => {
    await renderPage("confirmed");

    expect(await screen.findByRole("button", { name: "Cancel Session" })).toBeInTheDocument();
  });

  it("asks why before cancelling, and sends the reason (D101)", async () => {
    sessionsApi.cancelSession.mockResolvedValue({});
    const user = userEvent.setup();
    await renderPage("confirmed");

    await user.click(await screen.findByRole("button", { name: "Cancel Session" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Everyone who said yes is told/)).toBeInTheDocument();
    const why = within(dialog).getByLabelText("Why, for the people you are telling");
    expect(why).toHaveAttribute("placeholder", "Three of us are out and I have no voice");
    await user.type(why, "The ferry is not running");
    await user.click(within(dialog).getByRole("button", { name: "Cancel the session" }));

    await waitFor(() =>
      expect(sessionsApi.cancelSession).toHaveBeenCalledWith("session-1", "The ferry is not running"),
    );
    expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1");
  });

  it("keeps the session when the GM says keep it", async () => {
    const user = userEvent.setup();
    await renderPage("confirmed");

    await user.click(await screen.findByRole("button", { name: "Cancel Session" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Keep it" }));

    expect(sessionsApi.cancelSession).not.toHaveBeenCalled();
  });

  it("hides the cancel control for completed sessions", async () => {
    await renderPage("completed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: "Cancel Session" })).not.toBeInTheDocument();
  });

  it("gives the time once, in the reader's own zone with its abbreviation (D17)", async () => {
    // The campaign is in Chicago; the time is the reader's, and there is no
    // second "your time" line (`viewerSecondaryTime` is gone, #730).
    await renderPage("confirmed");

    const confirmed = await screen.findByText(/Confirmed:/);
    expect(confirmed.textContent).toBe(`Confirmed: ${whenText(buildSession("confirmed").confirmed_time)}`);
    expect(screen.queryByText(/your time:/i)).not.toBeInTheDocument();
  });

  it("reopens a confirmed session for voting with the new proposed times", async () => {
    const user = userEvent.setup();
    sessionsApi.reopenForVoting.mockResolvedValue(
      buildSession("proposed", { scheduling_mode: "vote", confirmed_time: null })
    );
    await renderPage("confirmed");

    await user.click(await screen.findByRole("button", { name: "Reopen for voting" }));
    const pickers = await screen.findAllByLabelText("date-time-picker");
    await user.type(pickers[0], "2026-05-01T18:00");
    await user.type(pickers[1], "2026-05-02T18:00");
    await user.click(screen.getByRole("button", { name: "Reopen for Voting" }));

    // The picker values are campaign-zone (America/Chicago) wall-clock times,
    // so 18:00 there is 23:00 UTC (CDT, UTC-5) — NOT the browser zone (#95).
    await waitFor(() => expect(sessionsApi.reopenForVoting).toHaveBeenCalledWith(
      "session-1",
      ["2026-05-01T23:00:00.000Z", "2026-05-02T23:00:00.000Z"]
    ));
  });


  // ── Wiki suggestion status display ───────────────────────────────────────

  it("hides the suggest-updates button while a run is pending", async () => {
    await renderPage("completed", {
      summary: "A big reveal happened.",
      lore_generation_status: "pending",
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: /lore/i })).not.toBeInTheDocument();
  });

  it("hides the suggest-updates button while a run is extracting", async () => {
    await renderPage("completed", {
      summary: "A big reveal happened.",
      lore_generation_status: "extracting",
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: /suggest wiki updates|look for wiki updates again/i })).not.toBeInTheDocument();
  });

  it("hides the suggest-updates button while a run is matching", async () => {
    await renderPage("completed", {
      summary: "A big reveal happened.",
      lore_generation_status: "matching",
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: /suggest wiki updates|look for wiki updates again/i })).not.toBeInTheDocument();
  });

  // #375 — this is the only link the product offers from a finished session to
  // the queue it just filled, and it used to land on the wiki's front page
  // instead, where nothing mentions suggestions. Pinning the destination.
  it("points 'Review suggestions' at the proposals queue, not the wiki home", async () => {
    await renderPage("completed", {
      summary: "A big reveal happened.",
      lore_generation_status: "ready",
    });

    const link = await screen.findByRole("link", { name: /review suggestions/i });
    expect(link).toHaveAttribute("href", "/campaigns/campaign-1/wiki/proposals");
  });

  it("offers another look for wiki updates when the last run failed", async () => {
    await renderPage("completed", {
      summary: "A big reveal happened.",
      lore_generation_status: "failed",
    });

    expect(await screen.findByRole("button", { name: "Look for wiki updates again" })).toBeInTheDocument();
  });

  it("calls generateLoreProposals when the suggest-updates button is clicked", async () => {
    const user = userEvent.setup();
    sessionsApi.generateLoreProposals.mockResolvedValue({});
    sessionsApi.fetchSession.mockResolvedValue(
      buildSession("completed", { summary: "Big reveal.", lore_generation_status: null })
    );

    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
    ]);
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([]);

    await act(async () => {
      render(<MemoryRouter><SessionDetail /></MemoryRouter>);
    });

    const btn = await screen.findByRole("button", { name: "Suggest wiki updates" });
    await user.click(btn);

    expect(sessionsApi.generateLoreProposals).toHaveBeenCalledWith("session-1");
  });

  // ── Player-vs-GM permission differences ───────────────────────────────────

  it("hides Complete Session button for players", async () => {
    mockUser = { id: "player-2", display_name: "Player", is_admin: false };
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-2", role: "player", display_name: "Player" },
    ]);
    sessionsApi.fetchSession.mockResolvedValue(buildSession("confirmed"));
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([]);

    await act(async () => {
      render(<MemoryRouter><SessionDetail /></MemoryRouter>);
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: "Complete Session" })).not.toBeInTheDocument();
  });

  it("hides the suggest-updates button from players even when a summary exists", async () => {
    mockUser = { id: "player-2", display_name: "Player", is_admin: false };
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-2", role: "player", display_name: "Player" },
    ]);
    sessionsApi.fetchSession.mockResolvedValue(
      buildSession("completed", { summary: "A big reveal." })
    );
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([]);

    await act(async () => {
      render(<MemoryRouter><SessionDetail /></MemoryRouter>);
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: /suggest wiki updates|look for wiki updates again/i })).not.toBeInTheDocument();
  });

  // ── Loot & XP this session (#112) ──────────────────────────────────────────

  it("hides the loot & XP section when nothing was recorded this session", async () => {
    lootApi.fetchSessionLoot.mockResolvedValue([]);
    lootApi.fetchSessionXp.mockResolvedValue([]);
    lootApi.fetchSessionGold.mockResolvedValue([]);
    await renderPage("completed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByText("Loot & XP this session")).not.toBeInTheDocument();
  });

  it("shows loot, XP, and gold recorded for this session, read-only", async () => {
    lootApi.fetchSessionLoot.mockResolvedValue([
      { id: "loot-1", name: "Gem of Testing", qty: 1, est_value: "50", currency: "gp", holder_user_id: null, notes: null },
    ]);
    lootApi.fetchSessionXp.mockResolvedValue([
      { id: "xp-1", amount: 300, scope: "party", member_user_id: null, note: null },
    ]);
    lootApi.fetchSessionGold.mockResolvedValue([
      { id: "gold-1", amount: "-25", currency: "gp", description: "Bought rope", member_user_id: null },
    ]);
    await renderPage("completed");

    expect(await screen.findByText("Loot & XP this session")).toBeInTheDocument();
    expect(screen.getByText("Gem of Testing")).toBeInTheDocument();
    expect(screen.getByText(/50 gp/)).toBeInTheDocument();
    expect(screen.getByText("Party")).toBeInTheDocument();
    expect(screen.getByText("300 XP")).toBeInTheDocument();
    expect(screen.getByText("Bought rope")).toBeInTheDocument();
    expect(screen.getByText(/-25 gp/)).toBeInTheDocument();
  });

  // #377 — the panel is conditional on there being something to show, so a
  // failed read used to render as "nothing was awarded this session".
  it("says when the loot & XP read failed, and retries it", async () => {
    const user = userEvent.setup();
    lootApi.fetchSessionLoot.mockRejectedValue(new Error("boom"));
    lootApi.fetchSessionXp.mockResolvedValue([]);
    lootApi.fetchSessionGold.mockResolvedValue([]);
    await renderPage("completed");

    expect(
      await screen.findByText("Couldn't load this session's loot and XP."),
    ).toBeInTheDocument();

    lootApi.fetchSessionLoot.mockResolvedValue([
      { id: "loot-1", name: "Gem of Testing", qty: 1, est_value: null, currency: null, holder_user_id: null, notes: null },
    ]);
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Gem of Testing")).toBeInTheDocument();
    expect(
      screen.queryByText("Couldn't load this session's loot and XP."),
    ).not.toBeInTheDocument();
  });

  // ── Attendance auto-fill banner (#114) ─────────────────────────────────────

  it("shows no attendance auto-fill banner when there are no proposals", async () => {
    await renderPage("completed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByText("Attendance auto-fill")).not.toBeInTheDocument();
  });

  it("does not fetch attendance proposals for non-GM users", async () => {
    mockUser = { id: "player-2", display_name: "Player", is_admin: false };
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-2", role: "player", display_name: "Player" },
    ]);
    await renderPage("completed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(sessionsApi.fetchAttendanceProposals).not.toHaveBeenCalled();
  });

  it("shows the auto-fill banner with proposals, sources, and unmatched speakers", async () => {
    sessionsApi.fetchAttendanceProposals.mockResolvedValue({
      proposals: [
        { user_id: "user-2", display_name: "Player Two", source: "spoke" },
        { user_id: "user-3", display_name: "Player Three", source: "in_channel_silent" },
      ],
      unmatched_speakers: ["Random Guest"],
    });
    await renderPage("completed");

    expect(await screen.findByText(/Recording detected 2 attendees/)).toBeInTheDocument();
    expect(screen.getByText("Player Two")).toBeInTheDocument();
    expect(screen.getByText("Player Three")).toBeInTheDocument();
    expect(screen.getByText("spoke")).toBeInTheDocument();
    expect(screen.getByText("in channel, silent")).toBeInTheDocument();
    expect(screen.getByText(/Unmatched speakers.*Random Guest/)).toBeInTheDocument();
  });

  it("applies proposals, shows the result, and refreshes the attendance list", async () => {
    const user = userEvent.setup();
    sessionsApi.fetchAttendanceProposals.mockResolvedValue({
      proposals: [{ user_id: "user-2", display_name: "Player Two", source: "spoke" }],
      unmatched_speakers: [],
    });
    sessionsApi.applyAttendanceProposals.mockResolvedValue({ applied: 1, skipped_existing: 0 });
    sessionsApi.fetchAttendance
      .mockResolvedValueOnce([]) // initial load
      .mockResolvedValueOnce([{ user_id: "user-2", attended: true }]); // post-apply refresh
    await renderPage("completed");

    expect(await screen.findByText(/Recording detected 1 attendee/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Apply" }));

    expect(sessionsApi.applyAttendanceProposals).toHaveBeenCalledWith("session-1");
    expect(await screen.findByText("Applied 1, skipped 0 already-set")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
    expect(sessionsApi.fetchAttendance).toHaveBeenCalledTimes(2);
  });

  it("dismisses proposals and clears the banner", async () => {
    const user = userEvent.setup();
    sessionsApi.fetchAttendanceProposals.mockResolvedValue({
      proposals: [{ user_id: "user-2", display_name: "Player Two", source: "in_channel_silent" }],
      unmatched_speakers: ["Ghost Voice"],
    });
    sessionsApi.dismissAttendanceProposals.mockResolvedValue(null);
    await renderPage("completed");

    expect(await screen.findByText("Attendance auto-fill")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Dismiss" }));

    expect(sessionsApi.dismissAttendanceProposals).toHaveBeenCalledWith("session-1");
    await waitFor(() => expect(screen.queryByText("Attendance auto-fill")).not.toBeInTheDocument());
  });

  // #377 — the auto-fill banner only exists when there are proposals, so a
  // failed read looked like a recording that recognised nobody.
  it("says when the attendance proposals could not be read, and retries them", async () => {
    const user = userEvent.setup();
    sessionsApi.fetchAttendanceProposals.mockRejectedValueOnce(new Error("boom"));
    await renderPage("completed");

    expect(
      await screen.findByText("Couldn't check the recording for who was here."),
    ).toBeInTheDocument();

    sessionsApi.fetchAttendanceProposals.mockResolvedValueOnce({
      proposals: [{ user_id: "user-2", display_name: "Player Two", source: "spoke" }],
      unmatched_speakers: [],
    });
    await user.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText(/Recording detected 1 attendee/)).toBeInTheDocument();
    expect(
      screen.queryByText("Couldn't check the recording for who was here."),
    ).not.toBeInTheDocument();
  });

  // ── Erasure notices (#118) ──────────────────────────────────────────────────

  it("renders nothing when erasure_notes is null", async () => {
    await renderPage("completed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByText("Recordings erased")).not.toBeInTheDocument();
  });

  it("renders nothing when erasure_notes is an empty array", async () => {
    await renderPage("completed", { erasure_notes: [] });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByText("Recordings erased")).not.toBeInTheDocument();
  });

  it("shows a notice with each erasure note and its date, visible to all members", async () => {
    mockUser = { id: "player-2", display_name: "Player", is_admin: false };
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-2", role: "player", display_name: "Player" },
    ]);
    sessionsApi.fetchSession.mockResolvedValue(
      buildSession("completed", {
        erasure_notes: [
          { note: "Recordings for Departed Player were erased by the GM.", member_user_id: "user-3", erased_at: "2026-05-01T12:00:00Z" },
        ],
      })
    );
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([]);

    await act(async () => {
      render(<MemoryRouter><SessionDetail /></MemoryRouter>);
    });

    expect(await screen.findByText("Recordings erased")).toBeInTheDocument();
    expect(screen.getByText(/Recordings for Departed Player were erased by the GM\./)).toBeInTheDocument();
  });

  // ── Content approval, decoupled from audio retention state ────────────────

  it("shows the approve-summary button when a summary exists and content isn't approved yet, even though audio_processing_status is 'approved' (regression: default retention no longer hides Approve)", async () => {
    await renderPage("completed", {
      summary: "A great session happened.",
      audio_processing_status: "approved",
      content_approved_at: null,
    });

    expect(await screen.findByRole("button", { name: "Approve summary" })).toBeInTheDocument();
  });

  it("hides the approve-summary button and shows the approved indicator once content_approved_at is set", async () => {
    await renderPage("completed", {
      summary: "A great session happened.",
      audio_processing_status: "approved",
      content_approved_at: "2026-05-02T15:30:00Z",
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: "Approve summary" })).not.toBeInTheDocument();
    expect(screen.getByText(/✓ Approved/)).toBeInTheDocument();
  });

  it("does not show a withdraw-approval action when content isn't approved yet", async () => {
    await renderPage("completed", {
      summary: "A great session happened.",
      content_approved_at: null,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: "Withdraw approval" })).not.toBeInTheDocument();
  });

  it("withdraws approval via the API and refreshes the session", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    sessionsApi.unapproveSessionContent.mockResolvedValue({ detail: "Approval withdrawn" });
    await renderPage("completed", {
      summary: "A great session happened.",
      content_approved_at: "2026-05-02T15:30:00Z",
    });

    await user.click(await screen.findByRole("button", { name: "Withdraw approval" }));

    expect(sessionsApi.unapproveSessionContent).toHaveBeenCalledWith("session-1");
    await waitFor(() => expect(sessionsApi.fetchSession).toHaveBeenCalledTimes(2));
  });

  // ── The deletion countdown (#402) ───────────────────────────────────────────

  it("shows when a trashed recording will be permanently deleted", async () => {
    await renderPage("completed", {
      audio_processing_status: "trashed",
      audio_permanent_deletion_at: "2026-05-09T15:30:00Z",
    });

    expect(
      await screen.findByText(/permanently deleted on/i)
    ).toBeInTheDocument();
  });

  it("says the recording is the only copy when transcription failed", async () => {
    await renderPage("completed", {
      audio_processing_status: "trashed",
      audio_processing_error: "Whisper endpoint unreachable.",
      audio_permanent_deletion_at: "2026-05-09T15:30:00Z",
    });

    expect(await screen.findByText(/only copy of it/i)).toBeInTheDocument();
  });

  it("shows no countdown when nothing is pending deletion", async () => {
    await renderPage("completed", {
      audio_processing_status: "ready",
      audio_permanent_deletion_at: null,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByText(/permanently deleted on/i)).not.toBeInTheDocument();
  });

  // ── A stalled lore run stops hiding its own retry (#416) ────────────────────

  it("hides the lore re-run action while a run is still making progress", async () => {
    await renderPage("completed", {
      summary: "A great session happened.",
      lore_generation_status: "extracting",
      lore_generation_progress_at: new Date(Date.now() - 60 * 1000).toISOString(),
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(
      screen.queryByRole("button", { name: /wiki updates|looks stuck/i })
    ).not.toBeInTheDocument();
  });

  it("offers to run the wiki suggestions again once a run has stalled", async () => {
    const user = userEvent.setup();
    await renderPage("completed", {
      summary: "A great session happened.",
      lore_generation_status: "extracting",
      lore_generation_progress_at: new Date(Date.now() - 90 * 60 * 1000).toISOString(),
    });

    await user.click(
      await screen.findByRole("button", { name: "Looks stuck — run again" })
    );

    expect(sessionsApi.generateLoreProposals).toHaveBeenCalledWith("session-1");
  });

  it("treats a run with no progress stamp as still running, matching the backend", async () => {
    await renderPage("completed", {
      summary: "A great session happened.",
      lore_generation_status: "extracting",
      lore_generation_progress_at: null,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(
      screen.queryByRole("button", { name: /wiki updates|looks stuck/i })
    ).not.toBeInTheDocument();
  });

  it("keeps the transcript Edit control available when audio_processing_status is 'approved' and content isn't approved yet", async () => {
    const user = userEvent.setup();
    await renderPage("completed", {
      transcript: "Full transcript text here.",
      audio_processing_status: "approved",
      content_approved_at: null,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    // Only the session-header "Edit" button exists until the transcript panel opens.
    expect(screen.getAllByRole("button", { name: "Edit" })).toHaveLength(1);

    // The toggle's accessible name includes the ▸/▾ arrow span, so match loosely.
    await user.click(screen.getByRole("button", { name: /Show full transcript/ }));

    await waitFor(() => expect(screen.getAllByRole("button", { name: "Edit" })).toHaveLength(2));
  });

  // ── Title suggestions on the GM edit form (#23 follow-up: series occurrences
  // never go through the new-session form, so this is their only titling path) ──

  it("renders title suggestion chips in the GM edit form and populates the title field on click", async () => {
    const user = userEvent.setup();
    await renderPage("confirmed");
    campaignsApi.fetchSessionTitleSuggestions.mockResolvedValue({
      suggestions: [{ title: "The Shattered Crown", description: "A tense confrontation." }],
      generated_at: "2026-07-01T00:00:00Z",
    });

    await user.click(await screen.findByRole("button", { name: "Edit" }));

    const chip = await screen.findByRole("button", { name: "The Shattered Crown" });
    await user.click(chip);

    expect(screen.getByPlaceholderText("Session title (optional)")).toHaveValue("The Shattered Crown");
  });

  // ── Conditional writes (#403) ───────────────────────────────────────────────
  // A stale save must not silently clobber content written elsewhere in the
  // meantime — see app/concurrency.py on the backend for the full scenario.

  it("sends the loaded note's updated_at as expected_updated_at when saving a note", async () => {
    const user = userEvent.setup();
    sessionsApi.upsertMyNote.mockResolvedValue({
      visibility: "private",
      content: "Updated from the laptop.",
      updated_at: "2026-05-02T12:00:00Z",
    });
    await renderPage("confirmed", {}, [
      { visibility: "private", content: "Original note.", updated_at: "2026-05-01T10:00:00Z" },
    ]);

    const notesSection = (await screen.findByRole("heading", { name: /My Notes/ })).closest("section");
    await user.click(within(notesSection).getByRole("button", { name: "Edit" }));
    const textarea = within(notesSection).getByPlaceholderText("Your private notes for this session…");
    await user.clear(textarea);
    await user.type(textarea, "Updated from the laptop.");
    await user.click(within(notesSection).getByRole("button", { name: "Save" }));

    await waitFor(() => expect(sessionsApi.upsertMyNote).toHaveBeenCalledWith(
      "session-1", "Updated from the laptop.", "private", "2026-05-01T10:00:00Z"
    ));
  });

  it("shows the conflict message on a 409 note save and keeps the user's unsaved text", async () => {
    const user = userEvent.setup();
    const err = new Error(
      "This note was changed somewhere else since you opened it. Reload to see the current version before saving."
    );
    err.status = 409;
    sessionsApi.upsertMyNote.mockRejectedValue(err);
    await renderPage("confirmed", {}, [
      { visibility: "private", content: "Original note.", updated_at: "2026-05-01T10:00:00Z" },
    ]);

    const notesSection = (await screen.findByRole("heading", { name: /My Notes/ })).closest("section");
    await user.click(within(notesSection).getByRole("button", { name: "Edit" }));
    const textarea = within(notesSection).getByPlaceholderText("Your private notes for this session…");
    await user.clear(textarea);
    await user.type(textarea, "Typed from the phone tonight.");
    await user.click(within(notesSection).getByRole("button", { name: "Save" }));

    expect(await within(notesSection).findByText(/changed somewhere else/)).toBeInTheDocument();
    // The unsaved text must still be there — a 409 must never silently discard it.
    expect(textarea).toHaveValue("Typed from the phone tonight.");
    // An explicit Reload control, not an automatic reload that would erase it.
    expect(within(notesSection).getByRole("button", { name: /Reload/ })).toBeInTheDocument();
  });

  it("sends the session's updated_at as expected_updated_at when saving an edited summary", async () => {
    const user = userEvent.setup();
    sessionsApi.updateSession.mockResolvedValue({});
    await renderPage("completed", {
      summary: "Original summary.",
      updated_at: "2026-05-02T08:00:00Z",
    });

    const summaryHeading = await screen.findByText("Session Summary");
    await user.click(within(summaryHeading.closest("div")).getByRole("button", { name: "Edit" }));
    const textarea = screen.getByPlaceholderText("Write a summary of what happened this session…");
    await user.clear(textarea);
    await user.type(textarea, "Edited summary.");
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(sessionsApi.updateSession).toHaveBeenCalledWith(
      "session-1",
      { summary: "Edited summary.", expected_updated_at: "2026-05-02T08:00:00Z" }
    ));
  });

  // ── Capability provenance on a summary (#358) ────────────────────────────

  it("marks a summary written under provider limitations, naming each one", async () => {
    sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
      id: "run-1",
      capability_gaps: [
        {
          code: "llm_schema_not_enforced",
          severity: "high",
          title: "The model is not held to the format Quest Board asks for",
          consequence: "Events can be dropped with nothing failing.",
        },
        {
          code: "asr_no_word_timestamps",
          severity: "medium",
          title: "Quote timings are estimated rather than measured",
          consequence: "Jumping to a quote lands within a few seconds of it.",
        },
      ],
    });

    await renderPage("completed", { summary: "The party crossed the bridge." });

    const note = await screen.findByText(/Summarised under a limited configuration/);
    expect(note).toBeInTheDocument();
    // Both gaps named — a note that says "limited" without saying how is the
    // silent degradation this replaces, with extra steps.
    expect(note.parentElement).toHaveTextContent(
      "The model is not held to the format Quest Board asks for"
    );
    expect(note.parentElement).toHaveTextContent(
      "Quote timings are estimated rather than measured"
    );
  });

  it("shows no provenance note when the run recorded no gaps", async () => {
    sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
      id: "run-1",
      capability_gaps: [],
    });

    await renderPage("completed", { summary: "The party crossed the bridge." });

    await screen.findByText("The party crossed the bridge.");
    expect(
      screen.queryByText(/Summarised under a limited configuration/)
    ).not.toBeInTheDocument();
  });

  it("shows no provenance note for a session with no recorded run", async () => {
    // Every session summarised before runs were persisted 404s here. That is
    // "no record", not "no gaps", and must not put anything on the page.
    sessionsApi.fetchLatestSummarisationRun.mockRejectedValue(
      Object.assign(new Error("Not found"), { status: 404 })
    );

    await renderPage("completed", { summary: "The party crossed the bridge." });

    await screen.findByText("The party crossed the bridge.");
    expect(
      screen.queryByText(/Summarised under a limited configuration/)
    ).not.toBeInTheDocument();
  });

  // ── Everything that happened, under the summary (#568) ───────────────────
  //
  // The summary is composed from at most 30 events so that "3-6 paragraphs" and
  // #423's "represent every event" stop contradicting each other. That trade is
  // only acceptable because the rest of them are here, so these tests are about
  // the log being present, complete and scannable — and about it not appearing
  // where the summary it belongs to does not.

  const EVENT_LOG = {
    run_id: "run-1",
    created_at: "2026-05-02T08:00:00Z",
    events: [
      {
        timestamp: "00:00:25",
        range_label: "00:00:25-00:00:40",
        kind: "reveal",
        actors: ["Kira"],
        summary: "The amphora turned out to be a mimic",
      },
      {
        timestamp: "00:12:03",
        range_label: "00:12:03-00:12:03",
        kind: "travel",
        actors: ["Kira", "Bramble"],
        summary: "The party rode north to Halloway Reach",
      },
    ],
  };

  it("keeps the event log collapsed until it is asked for", async () => {
    sessionsApi.fetchSessionEventLog.mockResolvedValue(EVENT_LOG);

    await renderPage("completed", { summary: "The party crossed the bridge." });

    // Named with the count, so a GM can tell at a glance whether it is worth
    // opening — and so a summary that reads thin next to 59 events says so.
    expect(
      await screen.findByRole("button", { name: /Everything that happened \(2 events\)/ })
    ).toBeInTheDocument();
    expect(
      screen.queryByText("The amphora turned out to be a mimic")
    ).not.toBeInTheDocument();
  });

  it("expands to the timestamped rows, each with the time and who", async () => {
    sessionsApi.fetchSessionEventLog.mockResolvedValue(EVENT_LOG);

    await renderPage("completed", { summary: "The party crossed the bridge." });

    const toggle = await screen.findByRole("button", {
      name: /Everything that happened/,
    });
    // A real button, so this is the keyboard path as well as the mouse one.
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(toggle);

    expect(toggle).toHaveAttribute("aria-expanded", "true");
    const row = (await screen.findByText(/The amphora turned out to be a mimic/)).closest("li");
    expect(row).toHaveTextContent("00:00:25");
    expect(row).toHaveTextContent("Kira");
    expect(
      screen.getByText(/The party rode north to Halloway Reach/).closest("li")
    ).toHaveTextContent("Kira, Bramble");
  });

  it("shows nothing at all when the session has no verified events", async () => {
    // A session summarised before beats were persisted, or one whose every beat
    // failed validation. An empty heading would be worse than no heading: it
    // invites a click that leads nowhere.
    sessionsApi.fetchSessionEventLog.mockResolvedValue({
      run_id: null,
      created_at: null,
      events: [],
    });

    await renderPage("completed", { summary: "The party crossed the bridge." });

    await screen.findByText("The party crossed the bridge.");
    expect(
      screen.queryByRole("button", { name: /Everything that happened/ })
    ).not.toBeInTheDocument();
  });

  // ── Table notes, folded (#596, #603) ───────────────────────────────────────
  //
  // The GM running the table — a rules call, a token dragged on the map — is
  // verified like any event, because it was really said, but it is not what the
  // session was about. Folded behind one quiet line rather than dropped, so a
  // line the extractor mislabelled is one click away instead of gone.

  const LOG_WITH_TABLE_ADMIN = {
    run_id: "run-1",
    created_at: "2026-05-02T08:00:00Z",
    events: [
      {
        timestamp: "00:00:25",
        range_label: "00:00:25-00:00:40",
        kind: "reveal",
        actors: ["Kira"],
        summary: "The amphora turned out to be a mimic",
      },
      {
        timestamp: "00:03:10",
        range_label: "00:03:10-00:03:10",
        kind: "table_admin",
        actors: ["GM"],
        summary: "The GM said the climb needs an Athletics check",
      },
      {
        timestamp: "00:05:00",
        range_label: "00:05:00-00:05:00",
        kind: "table_admin",
        actors: ["GM"],
        summary: "The GM moved Bramble's token to the upper floor",
      },
      {
        // A kind this build has never heard of must still be an ordinary row.
        timestamp: "00:12:03",
        range_label: "00:12:03-00:12:03",
        kind: "a_kind_from_a_newer_backend",
        actors: ["Bramble"],
        summary: "Bramble bargained with the ferryman",
      },
    ],
  };

  it("folds table notes behind one quiet line that opens them in place", async () => {
    sessionsApi.fetchSessionEventLog.mockResolvedValue(LOG_WITH_TABLE_ADMIN);

    await renderPage("completed", { summary: "The party crossed the bridge." });

    // The count is of the story, not of the notes.
    const toggle = await screen.findByRole("button", {
      name: /Everything that happened \(2 events\)/,
    });
    await userEvent.click(toggle);

    const list = (await screen.findByText(/The amphora turned out to be a mimic/)).closest("ol");
    expect(within(list).getByText(/Bramble bargained with the ferryman/)).toBeInTheDocument();
    expect(screen.queryByText(/Athletics check/)).not.toBeInTheDocument();
    expect(screen.queryByText(/Bramble's token/)).not.toBeInTheDocument();

    const fold = screen.getByRole("button", { name: /2 table notes/ });
    expect(fold).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(fold);
    expect(fold).toHaveAttribute("aria-expanded", "true");

    // In place: each note back at its own point in the timeline, and marked.
    const rows = within(list).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      expect.stringContaining("The amphora turned out to be a mimic"),
      expect.stringContaining("The GM said the climb needs an Athletics check"),
      expect.stringContaining("The GM moved Bramble's token to the upper floor"),
      expect.stringContaining("Bramble bargained with the ferryman"),
    ]);
    // The tag is its own element; the row's text runs together without spaces
    // ("00:03:10tableGM — …"), so match the element, not a word in the text.
    expect(within(rows[1]).getByText(/^table$/i)).toBeInTheDocument();
    expect(within(rows[3]).queryByText(/^table$/i)).not.toBeInTheDocument();

    // And folds away again.
    await userEvent.click(fold);
    expect(screen.queryByText(/Athletics check/)).not.toBeInTheDocument();
  });

  it("shows no table-notes line when the log has none", async () => {
    sessionsApi.fetchSessionEventLog.mockResolvedValue(EVENT_LOG);

    await renderPage("completed", { summary: "The party crossed the bridge." });

    await userEvent.click(
      await screen.findByRole("button", { name: /Everything that happened/ })
    );
    await screen.findByText(/The amphora turned out to be a mimic/);
    expect(
      screen.queryByRole("button", { name: /table notes?/ })
    ).not.toBeInTheDocument();
  });

  it("never asks for a log a viewer has no summary to read it against", async () => {
    // The visibility rule is the summary's: every campaign member can read it,
    // and nobody else can reach this page at all. So the viewer who must not see
    // the log is the one with no summary on the page — and for them the request
    // is not made, rather than made and its result discarded.
    sessionsApi.fetchSessionEventLog.mockResolvedValue(EVENT_LOG);

    await renderPage("completed", { summary: null });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(sessionsApi.fetchSessionEventLog).not.toHaveBeenCalled();
    expect(
      screen.queryByRole("button", { name: /Everything that happened/ })
    ).not.toBeInTheDocument();
  });

  it("shows the log to a player, because the summary is shown to a player", async () => {
    // Mirrored, not invented: `build_session_response` returns `summary` to
    // every member ungated, unlike `transcript` and `beat_notes`. Gating the log
    // on GM role would show a player the prose about an event and withhold the
    // line saying when it happened.
    mockUser = { id: "player-2", display_name: "Player", is_admin: false };
    campaignsApi.fetchMembers.mockResolvedValue([
      { user_id: "user-1", role: "gm", display_name: "GM" },
      { user_id: "player-2", role: "player", display_name: "Player" },
    ]);
    sessionsApi.fetchSessionEventLog.mockResolvedValue(EVENT_LOG);

    await renderPage("completed", { summary: "The party crossed the bridge." });

    await userEvent.click(
      await screen.findByRole("button", { name: /Everything that happened/ })
    );
    expect(
      screen.getByText(/The amphora turned out to be a mimic/)
    ).toBeInTheDocument();
    // And the GM-only run detail is still not fetched for them (#358).
    expect(sessionsApi.fetchLatestSummarisationRun).not.toHaveBeenCalled();
  });

  // ── Correcting the events behind the summary (#424) ────────────────────────
  //
  // Some summary errors are true to the transcript — the GM said "you're in
  // Ironroot Hold" meaning "you were" — so the GM corrects the event and asks
  // for the summary again. Corrections are held on screen until then; the
  // regenerate is a job the page polls; players never get a control.

  describe("correcting the events behind the summary (#424)", () => {
    const IDLE = { status: null, error: null, requested_at: null, run_id: null, stale: false };
    const PENDING = {
      status: "pending",
      error: null,
      requested_at: "2026-09-11T12:00:00Z",
      run_id: null,
      stale: false,
    };
    const CORRECTABLE_LOG = {
      run_id: "run-1",
      created_at: "2026-05-02T08:00:00Z",
      events: [
        {
          beat_id: "beat-1",
          timestamp: "00:00:25",
          range_label: "00:00:25-00:00:40",
          kind: "reveal",
          actors: ["GM"],
          summary: "The party is in Ironroot Hold",
          gm_action: null,
          original_summary: null,
        },
        {
          beat_id: "beat-2",
          timestamp: "00:12:03",
          range_label: "00:12:03-00:12:30",
          kind: "combat",
          actors: ["Kira"],
          summary: "A dragon attacked the shrine",
          gm_action: null,
          original_summary: null,
        },
        {
          beat_id: "beat-3",
          timestamp: "00:20:00",
          range_label: "00:20:00-00:20:10",
          kind: "decision",
          actors: ["Kira"],
          summary: "Kira disarmed the rune trap",
          gm_action: null,
          original_summary: null,
        },
      ],
    };

    beforeEach(() => {
      sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue(IDLE);
      sessionsApi.fetchSessionEventLog.mockResolvedValue(CORRECTABLE_LOG);
    });

    afterEach(() => {
      vi.useRealTimers();
      sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue(IDLE);
      sessionsApi.fetchSessionEventLog.mockResolvedValue({
        run_id: null,
        created_at: null,
        events: [],
      });
      sessionsApi.fetchLatestSummarisationRun.mockResolvedValue(null);
    });

    async function openLog(user) {
      await user.click(await screen.findByRole("button", { name: /Everything that happened/ }));
    }

    async function strikeTheDragon(user) {
      await user.click(screen.getByRole("button", { name: "Strike the event at 00:12:03" }));
    }

    it("holds strikes and corrections on screen and regenerates with exactly those", async () => {
      const user = userEvent.setup();
      const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.recomposeSummary.mockResolvedValue(PENDING);

      await renderPage("completed", { summary: "The party is in Ironroot Hold." });
      await openLog(user);

      await strikeTheDragon(user);
      expect(screen.getByText("A dragon attacked the shrine")).toHaveClass("line-through");
      expect(
        screen.getByRole("button", { name: "Regenerate summary (1 correction)" })
      ).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Correct the event at 00:00:25" }));
      const box = screen.getByRole("textbox", {
        name: "Corrected text for the event at 00:00:25",
      });
      expect(box).toHaveValue("The party is in Ironroot Hold");
      await user.clear(box);
      await user.type(box, "The party had left Ironroot Hold");
      await user.click(screen.getByRole("button", { name: "Save correction" }));

      expect(
        screen.getByText("The party had left Ironroot Hold").closest("li")
      ).toHaveTextContent(/edited/i);
      // Nothing has been sent yet: corrections are held until the GM asks.
      expect(sessionsApi.recomposeSummary).not.toHaveBeenCalled();

      await user.click(
        screen.getByRole("button", { name: "Regenerate summary (2 corrections)" })
      );

      const message = confirmSpy.mock.calls.at(-1)[0];
      expect(message).toMatch(/replaces the current summary, including any edits made by hand/);
      expect(message).toMatch(/you can restore it/);
      expect(message).not.toMatch(/Withdraw approval/);
      const [sessionId, runId, sent] = sessionsApi.recomposeSummary.mock.calls[0];
      expect(sessionId).toBe("session-1");
      expect(runId).toBe("run-1");
      expect(sent).toHaveLength(2);
      expect(sent).toEqual(
        expect.arrayContaining([
          { beat_id: "beat-2", action: "strike" },
          {
            beat_id: "beat-1",
            action: "rewrite",
            summary: "The party had left Ironroot Hold",
          },
        ])
      );
      expect(
        await screen.findByText(/Regenerating the summary from the corrected events/)
      ).toBeInTheDocument();
      // One job at a time: the per-event actions step aside while it runs.
      expect(
        screen.queryByRole("button", { name: "Correct the event at 00:20:00" })
      ).not.toBeInTheDocument();
    });

    it("undoes a pending correction", async () => {
      const user = userEvent.setup();
      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      await strikeTheDragon(user);
      await user.click(screen.getByRole("button", { name: "Undo the strike at 00:12:03" }));

      expect(screen.getByText("A dragon attacked the shrine")).not.toHaveClass("line-through");
      expect(
        screen.queryByRole("button", { name: /Regenerate summary/ })
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Strike the event at 00:12:03" })
      ).toBeInTheDocument();
    });

    it("cancels a correction from the keyboard, leaving the event as it was", async () => {
      const user = userEvent.setup();
      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      await user.click(screen.getByRole("button", { name: "Correct the event at 00:20:00" }));
      await user.type(
        screen.getByRole("textbox", { name: "Corrected text for the event at 00:20:00" }),
        " quietly{Escape}"
      );

      expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
      expect(screen.getByText("Kira disarmed the rune trap")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /Regenerate summary/ })
      ).not.toBeInTheDocument();
    });

    it("sends nothing when the confirmation is declined, and keeps the corrections", async () => {
      const user = userEvent.setup();
      vi.spyOn(window, "confirm").mockReturnValue(false);
      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      await strikeTheDragon(user);
      await user.click(screen.getByRole("button", { name: "Regenerate summary (1 correction)" }));

      expect(sessionsApi.recomposeSummary).not.toHaveBeenCalled();
      expect(
        screen.getByRole("button", { name: "Regenerate summary (1 correction)" })
      ).toBeInTheDocument();
    });

    it("tells the GM of an approved summary how to repost it", async () => {
      const user = userEvent.setup();
      const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
      await renderPage("completed", {
        summary: "A summary.",
        content_approved_at: "2026-05-02T15:30:00Z",
      });
      await openLog(user);

      await strikeTheDragon(user);
      await user.click(screen.getByRole("button", { name: "Regenerate summary (1 correction)" }));

      // Not blocked — an approved summary can be edited by hand too — but the
      // Discord copy will not follow, and the way to repost is named.
      expect(confirmSpy.mock.calls.at(-1)[0]).toMatch(/Withdraw approval/);
      expect(screen.getByRole("button", { name: "Withdraw approval" })).toBeInTheDocument();
    });

    it("polls a running regenerate until it is done, then reads the new summary and log", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.recomposeSummary.mockResolvedValue(PENDING);
      await renderPage("completed", { summary: "The old summary." });
      await openLog(user);

      await strikeTheDragon(user);
      await user.click(screen.getByRole("button", { name: "Regenerate summary (1 correction)" }));
      await screen.findByText(/Regenerating the summary from the corrected events/);
      const sessionReads = sessionsApi.fetchSession.mock.calls.length;
      const logReads = sessionsApi.fetchSessionEventLog.mock.calls.length;

      sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({
        ...PENDING,
        status: "done",
        run_id: "run-2",
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3000);
      });

      await waitFor(() =>
        expect(sessionsApi.fetchSession.mock.calls.length).toBeGreaterThan(sessionReads)
      );
      await waitFor(() =>
        expect(sessionsApi.fetchSessionEventLog.mock.calls.length).toBeGreaterThan(logReads)
      );
      // The corrections are spent, and the job is over.
      expect(
        screen.queryByRole("button", { name: /Regenerate summary/ })
      ).not.toBeInTheDocument();
      expect(
        screen.queryByText(/Regenerating the summary from the corrected events/)
      ).not.toBeInTheDocument();
    });

    it("shows a failed regenerate and keeps the corrections to try again", async () => {
      vi.useFakeTimers({ shouldAdvanceTime: true });
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.recomposeSummary.mockResolvedValue(PENDING);
      await renderPage("completed", { summary: "The old summary." });
      await openLog(user);

      await strikeTheDragon(user);
      await user.click(screen.getByRole("button", { name: "Regenerate summary (1 correction)" }));
      await screen.findByText(/Regenerating the summary from the corrected events/);
      const sessionReads = sessionsApi.fetchSession.mock.calls.length;

      sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({
        ...PENDING,
        status: "failed",
        error: "llama.cpp returned 500: model crashed",
      });
      await act(async () => {
        await vi.advanceTimersByTimeAsync(3000);
      });

      expect(
        await screen.findByText(/Regenerating the summary failed: llama.cpp returned 500: model crashed/)
      ).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Regenerate summary (1 correction)" })
      ).toBeEnabled();
      expect(screen.getByText("A dragon attacked the shrine")).toHaveClass("line-through");
      // The summary was not touched, so there is nothing to read again.
      expect(sessionsApi.fetchSession).toHaveBeenCalledTimes(sessionReads);
    });

    it("marks what a GM corrected on a recomposed run, and offers the summary from before", async () => {
      const user = userEvent.setup();
      vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.restorePreviousSummary.mockResolvedValue({ detail: "Restored." });
      sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
        id: "run-2",
        recomposed_from_run_id: "run-1",
        previous_summary: "The old summary.",
        capability_gaps: null,
      });
      sessionsApi.fetchSessionEventLog.mockResolvedValue({
        run_id: "run-2",
        created_at: "2026-09-11T12:05:00Z",
        events: [
          {
            ...CORRECTABLE_LOG.events[0],
            beat_id: "beat-a",
            summary: "The party had left Ironroot Hold",
            gm_action: "rewritten",
            original_summary: "The party is in Ironroot Hold",
          },
          { ...CORRECTABLE_LOG.events[1], beat_id: "beat-b", gm_action: "struck" },
          { ...CORRECTABLE_LOG.events[2], beat_id: "beat-c" },
        ],
      });

      await renderPage("completed", { summary: "The new summary." });

      // Shown to its GM, but no longer counted among the session's events.
      await user.click(
        await screen.findByRole("button", { name: /Everything that happened \(2 events\)/ })
      );
      const struckRow = screen.getByText("A dragon attacked the shrine").closest("li");
      expect(screen.getByText("A dragon attacked the shrine")).toHaveClass("line-through");
      expect(struckRow).toHaveTextContent(/struck by GM/i);
      const corrected = screen.getByText("The party had left Ironroot Hold").closest("li");
      expect(within(corrected).getByText("Corrected by GM")).toBeInTheDocument();
      expect(corrected).toHaveTextContent("Originally: The party is in Ironroot Hold");

      await user.click(
        await screen.findByRole("button", { name: "Restore the summary from before" })
      );

      expect(sessionsApi.restorePreviousSummary).toHaveBeenCalledWith("session-1", "run-2");
      await waitFor(() => expect(sessionsApi.fetchSession).toHaveBeenCalledTimes(2));
    });

    it("offers no restore once the summary from before is already back", async () => {
      sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
        id: "run-2",
        recomposed_from_run_id: "run-1",
        previous_summary: "The old summary.",
        capability_gaps: null,
      });

      await renderPage("completed", { summary: "The old summary." });

      await screen.findByRole("button", { name: /Everything that happened/ });
      expect(
        screen.queryByRole("button", { name: "Restore the summary from before" })
      ).not.toBeInTheDocument();
    });

    it("gives a player the log and none of the controls", async () => {
      const user = userEvent.setup();
      mockUser = { id: "player-2", display_name: "Player", is_admin: false };

      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      expect(screen.getByText("A dragon attacked the shrine")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /^Strike the event/ })
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /^Correct the event/ })
      ).not.toBeInTheDocument();
      expect(sessionsApi.fetchSummaryRecomposeStatus).not.toHaveBeenCalled();
    });

    // ── Relabel and emphasise (#607) ─────────────────────────────────────────
    //
    // Two more corrections: an event is story or a table note, and the GM can
    // switch it; and the GM can mark an event the summary must include. Held on
    // screen like the others, several on one event if they go together.

    const RELABEL_LOG = {
      ...CORRECTABLE_LOG,
      events: [
        ...CORRECTABLE_LOG.events,
        {
          beat_id: "beat-4",
          timestamp: "00:30:00",
          range_label: "00:30:00-00:30:05",
          kind: "table_admin",
          actors: ["GM"],
          summary: "The GM explained how pressure plates work",
          gm_action: null,
          original_summary: null,
          original_kind: null,
          emphasised: false,
        },
      ],
    };

    // A recomposed run: one event emphasised, one relabelled each way.
    const RECOMPOSED_LOG = {
      run_id: "run-2",
      created_at: "2026-09-11T12:05:00Z",
      events: [
        { ...CORRECTABLE_LOG.events[0], beat_id: "beat-a", emphasised: true, original_kind: null },
        {
          ...CORRECTABLE_LOG.events[1],
          beat_id: "beat-b",
          kind: "table_admin",
          original_kind: "combat",
          emphasised: false,
        },
        {
          ...CORRECTABLE_LOG.events[2],
          beat_id: "beat-c",
          kind: "reveal",
          original_kind: "table_admin",
          emphasised: false,
        },
      ],
    };

    it("relabels and emphasises events, counts every pending correction, and sends them all", async () => {
      const user = userEvent.setup();
      vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.recomposeSummary.mockResolvedValue(PENDING);
      sessionsApi.fetchSessionEventLog.mockResolvedValue(RELABEL_LOG);

      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      await user.click(
        await screen.findByRole("button", { name: "Mark the event at 00:12:03 as a table note" })
      );
      expect(screen.getByText("A dragon attacked the shrine").closest("li")).toHaveTextContent(
        "→ table note"
      );
      // A table note is never narrated, so it cannot be emphasised.
      expect(
        screen.queryByRole("button", { name: "Emphasise the event at 00:12:03" })
      ).not.toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Emphasise the event at 00:20:00" }));
      expect(screen.getByText("Kira disarmed the rune trap").closest("li")).toHaveTextContent(
        "→ emphasised"
      );
      await user.click(screen.getByRole("button", { name: "Emphasise the event at 00:00:25" }));

      // A table note, opened from its fold, brought into the story as a reveal.
      await user.click(screen.getByRole("button", { name: /1 table note/ }));
      expect(
        screen.queryByRole("button", { name: "Strike the event at 00:30:00" })
      ).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: "Mark the event at 00:30:00 as story" }));
      const picker = screen.getByRole("combobox", { name: "Story kind for the event at 00:30:00" });
      expect(picker).toHaveValue("other");
      await user.selectOptions(picker, "reveal");
      await user.click(
        screen.getByRole("button", { name: "Apply the story kind for the event at 00:30:00" })
      );
      expect(
        screen.getByText("The GM explained how pressure plates work").closest("li")
      ).toHaveTextContent("→ story: reveal");
      // Now story, it can be emphasised too.
      expect(
        screen.getByRole("button", { name: "Emphasise the event at 00:30:00" })
      ).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Regenerate summary (4 corrections)" }));

      await waitFor(() => expect(sessionsApi.recomposeSummary).toHaveBeenCalledTimes(1));
      const [sessionId, runId, sent] = sessionsApi.recomposeSummary.mock.calls[0];
      expect([sessionId, runId]).toEqual(["session-1", "run-1"]);
      expect(sent).toHaveLength(4);
      expect(sent).toEqual(
        expect.arrayContaining([
          { beat_id: "beat-2", action: "relabel", kind: "table_admin" },
          { beat_id: "beat-3", action: "emphasise" },
          { beat_id: "beat-1", action: "emphasise" },
          { beat_id: "beat-4", action: "relabel", kind: "reveal" },
        ])
      );
    });

    it("undoes each correction on an event by itself, and never pairs emphasis with a table note", async () => {
      const user = userEvent.setup();
      await renderPage("completed", { summary: "A summary." });
      await openLog(user);

      await user.click(screen.getByRole("button", { name: "Correct the event at 00:20:00" }));
      const box = screen.getByRole("textbox", { name: "Corrected text for the event at 00:20:00" });
      await user.clear(box);
      await user.type(box, "Kira disarmed the rune trap with a hairpin");
      await user.click(screen.getByRole("button", { name: "Save correction" }));
      await user.click(screen.getByRole("button", { name: "Emphasise the event at 00:20:00" }));
      expect(
        screen.getByRole("button", { name: "Regenerate summary (2 corrections)" })
      ).toBeInTheDocument();

      // Marking it a table note takes the pending emphasis with it.
      await user.click(
        screen.getByRole("button", { name: "Mark the event at 00:20:00 as a table note" })
      );
      expect(
        screen.getByRole("button", { name: "Regenerate summary (2 corrections)" })
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Undo the emphasis at 00:20:00" })
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: "Emphasise the event at 00:20:00" })
      ).not.toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Undo the relabel at 00:20:00" }));
      expect(
        screen.getByRole("button", { name: "Regenerate summary (1 correction)" })
      ).toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Emphasise the event at 00:20:00" })
      ).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: "Undo the correction at 00:20:00" }));
      expect(screen.getByText("Kira disarmed the rune trap")).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /Regenerate summary/ })
      ).not.toBeInTheDocument();
    });

    it("opens the story-kind picker with focus in it, and closes it from the keyboard", async () => {
      const user = userEvent.setup();
      sessionsApi.fetchSessionEventLog.mockResolvedValue(RELABEL_LOG);
      await renderPage("completed", { summary: "A summary." });
      await openLog(user);
      await user.click(await screen.findByRole("button", { name: /1 table note/ }));

      await user.click(screen.getByRole("button", { name: "Mark the event at 00:30:00 as story" }));
      const picker = screen.getByRole("combobox", { name: "Story kind for the event at 00:30:00" });
      await waitFor(() => expect(picker).toHaveFocus());
      await user.keyboard("{Escape}");

      expect(
        screen.queryByRole("combobox", { name: "Story kind for the event at 00:30:00" })
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole("button", { name: "Mark the event at 00:30:00 as story" })
      ).toBeInTheDocument();
      expect(
        screen.queryByRole("button", { name: /Regenerate summary/ })
      ).not.toBeInTheDocument();
    });

    it("marks relabelled and emphasised events on a recomposed run, and can take an emphasis off", async () => {
      const user = userEvent.setup();
      vi.spyOn(window, "confirm").mockReturnValue(true);
      sessionsApi.recomposeSummary.mockResolvedValue(PENDING);
      sessionsApi.fetchSessionEventLog.mockResolvedValue(RECOMPOSED_LOG);

      await renderPage("completed", { summary: "The new summary." });
      await user.click(
        await screen.findByRole("button", { name: /Everything that happened \(2 events\)/ })
      );

      const starred = screen.getByText("The party is in Ironroot Hold").closest("li");
      expect(within(starred).getByText("Emphasised by GM")).toBeInTheDocument();
      const story = screen.getByText("Kira disarmed the rune trap").closest("li");
      expect(within(story).getByText("was: table note")).toBeInTheDocument();
      // Relabelled as a table note, it is folded like any other and says what it was.
      expect(screen.queryByText("A dragon attacked the shrine")).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: /1 table note/ }));
      const note = screen.getByText("A dragon attacked the shrine").closest("li");
      expect(within(note).getByText("was: combat")).toBeInTheDocument();
      expect(
        within(note).getByRole("button", { name: "Mark the event at 00:12:03 as story" })
      ).toBeInTheDocument();

      await user.click(
        within(starred).getByRole("button", { name: "Un-emphasise the event at 00:00:25" })
      );
      expect(starred).toHaveTextContent("→ not emphasised");
      await user.click(screen.getByRole("button", { name: "Regenerate summary (1 correction)" }));

      await waitFor(() => expect(sessionsApi.recomposeSummary).toHaveBeenCalledTimes(1));
      expect(sessionsApi.recomposeSummary.mock.calls[0]).toEqual([
        "session-1",
        "run-2",
        [{ beat_id: "beat-a", action: "unemphasise" }],
      ]);
    });

    it("gives a player the result of a relabel and none of the markers or controls", async () => {
      const user = userEvent.setup();
      mockUser = { id: "player-2", display_name: "Player", is_admin: false };
      // The backend never sends a player the markers; even if a payload did,
      // the page would not draw them.
      sessionsApi.fetchSessionEventLog.mockResolvedValue(RECOMPOSED_LOG);

      await renderPage("completed", { summary: "A summary." });
      await user.click(
        await screen.findByRole("button", { name: /Everything that happened \(2 events\)/ })
      );

      // A relabelled table note is folded like any table note.
      expect(screen.queryByText("A dragon attacked the shrine")).not.toBeInTheDocument();
      await user.click(screen.getByRole("button", { name: /1 table note/ }));
      expect(await screen.findByText("A dragon attacked the shrine")).toBeInTheDocument();
      expect(screen.getByText("Kira disarmed the rune trap")).toBeInTheDocument();

      expect(screen.queryByText("Emphasised by GM")).not.toBeInTheDocument();
      expect(screen.queryByText(/^was:/)).not.toBeInTheDocument();
      for (const name of [
        /^Mark the event/,
        /^Emphasise the event/,
        /^Un-emphasise the event/,
        /^Strike the event/,
        /^Correct the event/,
      ]) {
        expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
      }
    });
  });

  // ── Editing a live slate one slot at a time (#371) ─────────────────────────
  //
  // `addTimeslot` / `removeTimeslot` existed in the API client and were called
  // from nowhere. The only way to change the options on an open vote was
  // "Reopen for voting", which replaces the slate and deletes every vote
  // already cast — so a GM who wanted to offer one more evening had to ask the
  // whole table to vote again.

  const VOTE_SLOTS = [
    { id: "slot-1", proposed_time: "2026-04-21T20:00:00Z" },
    { id: "slot-2", proposed_time: "2026-04-22T20:00:00Z" },
    { id: "slot-3", proposed_time: "2026-04-23T20:00:00Z" },
  ];

  it("offers a GM a way to add one time option to an open vote", async () => {
    const user = userEvent.setup();
    sessionsApi.addTimeslot.mockResolvedValue({ id: "slot-4" });
    await renderPage("proposed", {
      scheduling_mode: "vote",
      confirmed_time: null,
      time_slots: VOTE_SLOTS,
    });

    await user.click(
      await screen.findByRole("button", { name: "+ Add another time option" })
    );
    await user.type(screen.getByLabelText("date-time-picker"), "2026-04-24T20:00");
    await user.click(screen.getByRole("button", { name: "Add" }));

    await waitFor(() => expect(sessionsApi.addTimeslot).toHaveBeenCalled());
    expect(sessionsApi.addTimeslot.mock.calls[0][0]).toBe("session-1");
    // The slate is re-read afterwards, because the backend also tells the bot
    // to rebuild the Discord poll and the page must agree with the channel.
    expect(sessionsApi.fetchSession).toHaveBeenCalledTimes(2);
  });

  it("removes a single slot and says how many votes that discards", async () => {
    const user = userEvent.setup();
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    sessionsApi.removeTimeslot.mockResolvedValue(undefined);
    await renderPage(
      "proposed",
      { scheduling_mode: "vote", confirmed_time: null, time_slots: VOTE_SLOTS },
      [],
      [
        { id: "v1", time_slot_id: "slot-2", user_id: "user-2", availability: "yes" },
        { id: "v2", time_slot_id: "slot-2", user_id: "user-3", availability: "yes" },
      ],
    );

    const buttons = await screen.findAllByRole("button", { name: /^Remove / });
    await user.click(buttons[1]);

    // "Are you sure?" does not tell a GM what they are about to throw away.
    expect(confirmSpy.mock.calls[0][0]).toContain("2 votes");
    await waitFor(() => expect(sessionsApi.removeTimeslot).toHaveBeenCalled());
    expect(sessionsApi.removeTimeslot.mock.calls[0][1]).toBe("slot-2");
    confirmSpy.mockRestore();
  });

  it("does not offer to remove the second-to-last option", async () => {
    // A vote with one time is not a vote; the GM who wants that should be
    // confirming the slot instead.
    await renderPage("proposed", {
      scheduling_mode: "vote",
      confirmed_time: null,
      time_slots: VOTE_SLOTS.slice(0, 2),
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(screen.queryByRole("button", { name: /^Remove / })).not.toBeInTheDocument();
  });

  it("hides the slate controls once the session is confirmed", async () => {
    await renderPage("confirmed", {
      scheduling_mode: "vote",
      time_slots: VOTE_SLOTS,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(
      screen.queryByRole("button", { name: "+ Add another time option" })
    ).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove / })).not.toBeInTheDocument();
  });

  it("hides the slate controls from players", async () => {
    mockUser = { id: "user-9", display_name: "Player", is_admin: false };
    await renderPage("proposed", {
      scheduling_mode: "vote",
      confirmed_time: null,
      time_slots: VOTE_SLOTS,
    });

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(
      screen.queryByRole("button", { name: "+ Add another time option" })
    ).not.toBeInTheDocument();
  });

  it("shows the backend's reason when a slate edit is refused", async () => {
    const user = userEvent.setup();
    sessionsApi.addTimeslot.mockRejectedValue(
      new Error("Vote-mode sessions support at most 5 time slots")
    );
    await renderPage("proposed", {
      scheduling_mode: "vote",
      confirmed_time: null,
      time_slots: VOTE_SLOTS,
    });

    await user.click(
      await screen.findByRole("button", { name: "+ Add another time option" })
    );
    await user.type(screen.getByLabelText("date-time-picker"), "2026-04-24T20:00");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(
      await screen.findByText("Vote-mode sessions support at most 5 time slots")
    ).toBeInTheDocument();
  });

  it("gives the GM a way into Prep that carries this session with it (#374)", async () => {
    await renderPage("confirmed");

    // Prep was reachable only from the campaign page and the nav bar, and
    // landed on a picker that had already defaulted to some other session.
    expect(screen.getByRole("link", { name: "Prep this session" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/planning?tool=session_prep&session=session-1",
    );
  });

  it("does not offer Prep to players", async () => {
    mockUser = { id: "user-9", display_name: "Player", is_admin: false };
    await renderPage("confirmed");

    await screen.findByRole("heading", { level: 2, name: "Session One" });
    expect(
      screen.queryByRole("link", { name: "Prep this session" })
    ).not.toBeInTheDocument();
  });

  it("puts a clock and a typical duration on 'Processing…' (#381)", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-09-05T12:00:00Z"));

    await renderPage("completed", {
      audio_processing_status: "processing",
      updated_at: "2026-09-05T11:58:00Z",
    });

    // A spinner with no clock is indistinguishable from a hang, and the
    // elapsed number only means something next to what normal looks like.
    const timer = screen.getByTestId("elapsed-timer");
    expect(timer).toHaveTextContent("Elapsed 2m 00s");
    expect(timer).toHaveTextContent("usually 2–5 minutes for a 3-hour session");

    vi.useRealTimers();
  });

  it("times processing from the hand-off, not the last edit (#534)", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-09-05T12:00:00Z"));

    // A GM renamed the session a minute ago, mid-pipeline. That edit moved
    // updated_at; it must not restart a clock that has been running for 25m.
    await renderPage("completed", {
      audio_processing_status: "processing",
      audio_processing_started_at: "2026-09-05T11:35:00Z",
      updated_at: "2026-09-05T11:59:00Z",
    });

    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent("Elapsed 25m 00s");

    vi.useRealTimers();
  });

  it("shows no clock once processing has finished", async () => {
    await renderPage("completed", { audio_processing_status: "ready" });

    expect(screen.queryByTestId("elapsed-timer")).not.toBeInTheDocument();
  });

  // ── Add to Calendar (#389) ─────────────────────────────────────────────
  //
  // Google was the only option offered, which is a hard stop for anyone on
  // Apple Calendar, Outlook or Thunderbird.
  describe("add to calendar", () => {
    it("offers an .ics download next to the Google link", async () => {
      await renderPage("confirmed");

      const google = screen.getByRole("link", { name: /Google Calendar/ });
      const ics = screen.getByRole("link", { name: "Download .ics" });
      expect(google).toBeInTheDocument();
      // Same section, and the download comes from the backend rather than a
      // blob built here, so the times are computed once, server-side.
      expect(ics).toHaveAttribute("href", "/api/sessions/session-1/calendar.ics");
      expect(ics).toHaveAttribute("download");
      expect(ics.closest("section")).toBe(google.closest("section"));
    });

    it("offers neither until the session has a time", async () => {
      await renderPage("proposed", { confirmed_time: null });

      expect(screen.queryByRole("link", { name: "Download .ics" })).not.toBeInTheDocument();
      expect(screen.queryByRole("link", { name: /Google Calendar/ })).not.toBeInTheDocument();
    });
  });

  // ── Cold open for every member (#388) ──────────────────────────────────
  //
  // The recap used to be reachable only from the GM's shelf. These assert the
  // shared ColdOpenPanel is what mounts here — `fetchShelfColdOpen` for this
  // session is the only read that component makes — not a second copy of it.
  describe("previously on", () => {
    const RECAP = {
      previously_on: {
        session_id: "s0",
        title: "The Drowned Cove",
        confirmed_time: "2026-04-14T20:00:00Z",
        summary: "The party burned the smuggler's ledger.",
        truncated: false,
      },
      open_loops: [],
      carried_count: 0,
    };

    function asPlayer() {
      mockUser = { id: "player-9", display_name: "Player", is_admin: false };
    }

    it("shows the recap to a player on a confirmed session", async () => {
      asPlayer();
      shelfApi.fetchShelfColdOpen.mockResolvedValue(RECAP);
      await renderPage("confirmed");

      expect(screen.getByText("Previously on")).toBeInTheDocument();
      expect(
        screen.getByText("The party burned the smuggler's ledger."),
      ).toBeInTheDocument();
      expect(shelfApi.fetchShelfColdOpen).toHaveBeenCalledWith("session-1");
    });

    it("shows it during play too", async () => {
      asPlayer();
      shelfApi.fetchShelfColdOpen.mockResolvedValue(RECAP);
      await renderPage("in_progress");

      expect(screen.getByText("Previously on")).toBeInTheDocument();
    });

    it("folds away and stays folded for this session", async () => {
      asPlayer();
      shelfApi.fetchShelfColdOpen.mockResolvedValue(RECAP);
      await renderPage("confirmed");

      await userEvent.click(screen.getByRole("button", { name: "Hide" }));
      expect(screen.queryByText("Previously on")).not.toBeInTheDocument();

      cleanup();
      await renderPage("confirmed");
      expect(
        screen.getByRole("button", { name: "Previously on — show" }),
      ).toBeInTheDocument();
    });

    it("stays out of the way once the session is over", async () => {
      asPlayer();
      shelfApi.fetchShelfColdOpen.mockResolvedValue(RECAP);
      await renderPage("completed");

      expect(screen.queryByText("Previously on")).not.toBeInTheDocument();
      expect(shelfApi.fetchShelfColdOpen).not.toHaveBeenCalled();
    });
  });

});

/* ── Inside the Review tab (`only`, #730) ─────────────────────────────────── */
// The GM's new Review tab draws still to do, the recording and the summary
// itself, and hands this page the three sections the next page PR draws. Here:
// those three and nothing else, under the tab's headings, with the tab told
// what changed and what is held unsaved.

describe("SessionDetail inside the Review tab", () => {
  const LOG = {
    run_id: "run-1",
    created_at: "2026-05-02T08:00:00Z",
    events: [
      {
        beat_id: "beat-1",
        timestamp: "00:12:03",
        range_label: "00:12:03-00:12:30",
        kind: "combat",
        actors: ["Kira"],
        summary: "A dragon attacked the shrine",
        gm_action: null,
        original_summary: null,
      },
    ],
  };

  async function renderOnly(props = {}) {
    campaignsApi.fetchMembers.mockResolvedValue([{ user_id: "user-1", role: "gm", display_name: "GM" }]);
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", timezone: "America/Chicago" });
    sessionsApi.fetchSession.mockResolvedValue(
      buildSession("completed", {
        summary: "The party is in Ironroot Hold.",
        transcript: "[00:00:01] GM: Hello.",
        audio_processing_status: "ready",
      }),
    );
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([
      { user_id: "user-1", display_name: "GM", attended: true },
    ]);
    sessionsApi.fetchSessionEventLog.mockResolvedValue(LOG);
    sessionsApi.setAttendance.mockResolvedValue({ user_id: "user-1", attended: false });
    highlightsApi.fetchSessionHighlights.mockResolvedValue([]);
    shelfApi.fetchShelfColdOpen.mockResolvedValue(COLD_OPEN_EMPTY);
    await act(async () => {
      render(
        <MemoryRouter>
          <SessionDetail only={["events", "who", "highlights"]} {...props} />
        </MemoryRouter>,
      );
    });
  }

  beforeEach(() => {
    mockUser = { id: "user-1", display_name: "GM", is_admin: false };
    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: null, stale: false });
    sessionsApi.fetchAttendanceProposals.mockResolvedValue({ proposals: [], unmatched_speakers: [] });
    sessionsApi.fetchLatestSummarisationRun.mockResolvedValue(null);
  });

  afterEach(() => {
    vi.clearAllMocks();
    sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: null, created_at: null, events: [] });
  });

  it("draws the three sections, under the tab's headings, and nothing else", async () => {
    await renderOnly();

    expect(await screen.findByRole("heading", { level: 2, name: "The events it was built from" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Who was there" }).closest("section")).toHaveAttribute("id", "who");
    expect(screen.getByRole("heading", { level: 2, name: "Highlights" }).closest("section")).toHaveAttribute(
      "id",
      "highlights",
    );
    // The events are the work there, so they are open (SE-069).
    expect(await screen.findByText("A dragon attacked the shrine")).toBeInTheDocument();
    // What the tab draws itself is not drawn twice.
    expect(screen.queryByRole("heading", { name: "Session One" })).not.toBeInTheDocument();
    expect(screen.queryByText("Transcript & Summary")).not.toBeInTheDocument();
    expect(screen.queryByText("Post-session processing")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve summary" })).not.toBeInTheDocument();
    expect(screen.queryByText("Session Notes")).not.toBeInTheDocument();
  });

  it("hands up a correction it is holding, instead of guarding the page itself", async () => {
    const user = userEvent.setup();
    const onUnsaved = vi.fn();
    await renderOnly({ onUnsaved });

    await user.click(await screen.findByRole("button", { name: "Strike the event at 00:12:03" }));

    await waitFor(() => expect(onUnsaved).toHaveBeenLastCalledWith("the corrections"));
  });

  it("tells the tab when who was there changed", async () => {
    const user = userEvent.setup();
    const onChanged = vi.fn();
    await renderOnly({ onChanged });
    const who = screen.getByRole("heading", { level: 2, name: "Who was there" }).closest("section");

    await user.click(await within(who).findByRole("button", { name: "Present" }));

    await waitFor(() => expect(onChanged).toHaveBeenCalled());
  });

  it("says so, without taking the page with it, when it would not load", async () => {
    const user = userEvent.setup();
    campaignsApi.fetchMembers.mockResolvedValue([]);
    sessionsApi.fetchSession.mockRejectedValueOnce(new Error("offline"));
    await act(async () => {
      render(
        <MemoryRouter>
          <SessionDetail only={["events", "who", "highlights"]} />
        </MemoryRouter>,
      );
    });

    expect(
      await screen.findByText("The events, who was there and the highlights would not load"),
    ).toBeInTheDocument();
    expect(screen.getByText("The rest of the page is fine.")).toBeInTheDocument();

    sessionsApi.fetchSession.mockResolvedValue(buildSession("completed", { summary: "Back." }));
    sessionsApi.fetchVotes.mockResolvedValue([]);
    sessionsApi.fetchMyNotes.mockResolvedValue([]);
    sessionsApi.fetchAttendance.mockResolvedValue([]);
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Who was there" })).toBeInTheDocument();
  });
});

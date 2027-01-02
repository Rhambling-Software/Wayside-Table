/**
 * The GM's Review tab (SESS-4; #730): still to do, the recording, the summary
 * — with the one approval (D95), the table's tally (D96), the saved
 * corrections (D31, D104), rewrites and versions (D51) — the events and their
 * corrections, who was there and as whom, the highlights, and the leave guard
 * (D22).
 *
 * The fiction is the prototype's (`testData.js`): Dana Whitlock reviews
 * Session 13, "The Drowned Halls". The reader is in Chicago; "now" is
 * Thursday noon. Only `Date` is faked — never the timers (#803): the page's
 * polls are driven by hand through a stand-in for `usePoll`.
 */

import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter } from "react-router";
import SessionPage from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as shelfApi from "../../api/shelf.js";
import * as highlightsApi from "../../api/highlights.js";
import * as feedbackApi from "../../api/feedback.js";
import { ApiError } from "../../api/client.js";
import { RECOMPOSE_POLL_MS } from "./ReviewView.jsx";
import {
  ATTENDANCE,
  DRAFT_HIGHLIGHTS,
  HIGHLIGHTS,
  GM_EVENTS,
  LATER,
  MEMBERS,
  NO_ATTENDANCE,
  NO_PENDING,
  NO_PROPOSALS,
  PENDING,
  PINS,
  PROPOSALS,
  RUN,
  SHELF,
  SPEAKERS,
  VERSIONS,
  reviewSession,
} from "./testData.js";

process.env.TZ = "America/Chicago";

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "u-dana", display_name: "Dana Whitlock" } }),
}));
vi.mock("../../api/sessions.js", () => ({
  fetchSession: vi.fn(),
  fetchAttendance: vi.fn(),
  fetchSessionEventLog: vi.fn(),
  fetchSessionPlay: vi.fn(),
  fetchPendingCorrections: vi.fn(),
  fetchEventPeople: vi.fn(),
  discardPendingCorrections: vi.fn(),
  fetchSummaryVersions: vi.fn(),
  putBackSummaryVersion: vi.fn(),
  fetchTranscriptVersions: vi.fn(),
  putBackTranscriptVersion: vi.fn(),
  fetchProcessAgain: vi.fn(),
  processAgain: vi.fn(),
  fetchNewSummary: vi.fn(),
  summarizeAgain: vi.fn(),
  fetchSummaryRecomposeStatus: vi.fn(),
  recomposeSummary: vi.fn(),
  recomposeFromSaved: vi.fn(),
  fetchSpeakerStats: vi.fn(),
  approveSessionContent: vi.fn(),
  unapproveSessionContent: vi.fn(),
  updateSession: vi.fn(),
  retryAudio: vi.fn(),
  restoreTranscript: vi.fn(),
  generateLoreProposals: vi.fn(),
  fetchLatestSummarisationRun: vi.fn(),
  savePendingCorrections: vi.fn(),
  fetchAttendanceProposals: vi.fn(),
  applyAttendanceProposals: vi.fn(),
  dismissAttendanceProposals: vi.fn(),
  setAttendance: vi.fn(),
  fetchCharacterPins: vi.fn(),
  pinCharacter: vi.fn(),
  // The page reads it for a canceled session's notes; Review never does.
  fetchSessionNotes: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  fetchShelfColdOpen: vi.fn(),
  fetchSessionReveals: vi.fn(),
}));
vi.mock("../../api/highlights.js", () => ({
  fetchSessionHighlights: vi.fn(),
  fetchLineOfTheNight: vi.fn(async () => null),
  createHighlight: vi.fn(),
  updateHighlight: vi.fn(),
  deleteHighlight: vi.fn(),
}));
vi.mock("../../api/feedback.js", () => ({ fetchSessionFeedback: vi.fn() }));
vi.mock("../../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(),
  fetchSessionXp: vi.fn(),
  fetchSessionGold: vi.fn(),
}));

/* The polls, by hand: the latest function each clock would call. */
const polls = vi.hoisted(() => new Map());
vi.mock("./usePoll.js", () => ({
  usePoll: (active, fn, ms) => {
    if (active) polls.set(ms, fn);
    else polls.delete(ms);
  },
}));
const tick = (ms = RECOMPOSE_POLL_MS) =>
  act(async () => {
    await polls.get(ms)?.();
  });

function renderReview(path = "/sessions/s-13/review") {
  const router = createMemoryRouter(
    [
      { path: "/sessions/:id", element: <SessionPage /> },
      { path: "/sessions/:id/review", element: <SessionPage tab="review" /> },
      { path: "/campaigns/:id/wiki/proposals", element: <div>The wiki suggestions</div> },
      { path: "/sessions/:id/table", element: <div>The shelf</div> },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

const withSession = (o) => sessionsApi.fetchSession.mockResolvedValue(reviewSession(o));
const section = async (name) =>
  (await screen.findByRole("heading", { level: 2, name })).closest("section");
const dialog = () => screen.findByRole("dialog");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(LATER);
  vi.clearAllMocks();
  polls.clear();
  withSession();
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  sessionsApi.fetchAttendance.mockResolvedValue(ATTENDANCE);
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "run-2", created_at: null, events: GM_EVENTS });
  sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
  sessionsApi.fetchEventPeople.mockImplementation(async (_s, q) => ({
    people: [
      { name: "Wren Halloway", kind: "character", detail: "played by Dana" },
      { name: "Ossian Vale", kind: "character", detail: "played by Sam" },
      { name: "Mara Voss", kind: "npc", detail: "NPC page" },
    ].filter((p) => p.name.toLowerCase().includes(String(q).toLowerCase())),
  }));
  sessionsApi.fetchSummaryVersions.mockResolvedValue(VERSIONS);
  sessionsApi.fetchTranscriptVersions.mockResolvedValue([]);
  sessionsApi.putBackTranscriptVersion.mockResolvedValue({ changed: true });
  sessionsApi.fetchProcessAgain.mockResolvedValue({
    allowed: false,
    reason: "This session is approved. Withdraw the approval first.",
    estimate_minutes: null,
  });
  sessionsApi.processAgain.mockResolvedValue({ detail: "Audio processing re-queued." });
  sessionsApi.fetchNewSummary.mockResolvedValue({ allowed: false, reason: null, transcript_edited: false });
  sessionsApi.summarizeAgain.mockResolvedValue({ detail: "New summary queued." });
  sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: null, stale: false });
  sessionsApi.fetchSpeakerStats.mockResolvedValue(SPEAKERS);
  sessionsApi.approveSessionContent.mockResolvedValue({ detail: "Session content approved." });
  sessionsApi.unapproveSessionContent.mockResolvedValue({ detail: "Session content approval withdrawn." });
  sessionsApi.updateSession.mockResolvedValue(reviewSession());
  sessionsApi.retryAudio.mockResolvedValue({});
  sessionsApi.restoreTranscript.mockResolvedValue({ returns_to_bin: false });
  sessionsApi.generateLoreProposals.mockResolvedValue({});
  sessionsApi.discardPendingCorrections.mockResolvedValue(undefined);
  sessionsApi.recomposeSummary.mockResolvedValue({ status: "pending" });
  sessionsApi.recomposeFromSaved.mockResolvedValue({ status: "pending" });
  sessionsApi.putBackSummaryVersion.mockResolvedValue({ changed: true });
  sessionsApi.fetchLatestSummarisationRun.mockResolvedValue(RUN);
  // The server's saved set: each PUT replaces one event's, and answers the whole.
  const saved = {};
  sessionsApi.savePendingCorrections.mockImplementation(async (_s, beatId, corrections) => {
    saved[beatId] = corrections;
    return {
      base_run_id: "run-2",
      stale: false,
      updated_at: "2026-09-10T17:00:00Z",
      corrections: Object.entries(saved).flatMap(([beat, list]) =>
        list.map((c) => ({
          beat_id: beat,
          summary: null,
          kind: null,
          ...c,
          created_by: { id: "u-dana", name: "Dana Whitlock" },
          created_at: "2026-09-10T17:00:00Z",
          updated_at: "2026-09-10T17:00:00Z",
        })),
      ),
    };
  });
  sessionsApi.fetchAttendanceProposals.mockResolvedValue(NO_PROPOSALS);
  sessionsApi.applyAttendanceProposals.mockResolvedValue({ applied: 4, skipped_existing: 0 });
  sessionsApi.dismissAttendanceProposals.mockResolvedValue(undefined);
  sessionsApi.setAttendance.mockResolvedValue({});
  sessionsApi.fetchCharacterPins.mockResolvedValue(PINS);
  sessionsApi.pinCharacter.mockResolvedValue(undefined);
  shelfApi.fetchShelf.mockResolvedValue(SHELF);
  highlightsApi.fetchSessionHighlights.mockResolvedValue(DRAFT_HIGHLIGHTS);
  feedbackApi.fetchSessionFeedback.mockResolvedValue({ items: [], count: 0 });
  highlightsApi.createHighlight.mockResolvedValue({});
  highlightsApi.updateHighlight.mockResolvedValue({});
  highlightsApi.deleteHighlight.mockResolvedValue(undefined);
});

afterEach(() => {
  vi.useRealTimers();
});

/* ── The page ─────────────────────────────────────────────────────────────── */

describe("the Review tab", () => {
  it("draws every section of the review, in the drawing's order", async () => {
    renderReview();
    expect(await section("Still to do")).toBeInTheDocument();
    expect(await section("The recording")).toBeInTheDocument();
    expect(await section("The summary")).toBeInTheDocument();
    expect(await section("The events it was built from")).toBeInTheDocument();
    expect(await section("Who was there")).toBeInTheDocument();
    expect(await section("Highlights")).toBeInTheDocument();
    expect(await section("Stars and wishes")).toBeInTheDocument();
    expect(screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent.trim())).toEqual([
      "Still to do",
      "The recording",
      "The summary",
      "The events it was built from",
      "Who was there",
      "Highlights",
      "Stars and wishes",
    ]);
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Review" })).toHaveAttribute("aria-current", "page");
    // The lead counts who was there, from Review's own read.
    expect(await screen.findByText(/4 of 5 there/)).toBeInTheDocument();
    // Read's sections are Read's.
    expect(screen.queryByRole("heading", { level: 2, name: "What happened" })).not.toBeInTheDocument();
  });
});

/* ── Still to do (D28) ────────────────────────────────────────────────────── */

describe("still to do", () => {
  it("says each row's note and word, and what can be done about the wiki", async () => {
    renderReview();
    const todo = await section("Still to do");
    const row = (label) => within(todo).getByText(label).closest("li");

    expect(row("Transcript & summary")).toHaveTextContent("Ready for you to look over");
    expect(row("Transcript & summary")).toHaveTextContent("Waiting for you");
    expect(row("Suggested wiki updates")).toHaveTextContent("3 suggested wiki updates ready");
    expect(within(row("Suggested wiki updates")).getByRole("link", { name: /Review the updates/ })).toHaveAttribute(
      "href",
      "/campaigns/c-1/wiki/proposals",
    );
    expect(row("Campaign storyline")).toHaveTextContent("Updated September 8");
    expect(row("Next-session titles")).toHaveTextContent("Queued");
    expect(row("Recap email")).toHaveTextContent("To 4 people, September 8");
    expect(row("Recap email")).toHaveTextContent("Sent");
    // No journal row (D47, D98).
    expect(within(todo).queryByText(/journal/i)).not.toBeInTheDocument();
  });

  it("points at the cards the night left on the shelf", async () => {
    renderReview();
    const todo = await section("Still to do");
    expect(await within(todo).findByText(/6 cards from this session are still on the shelf\./)).toBeInTheDocument();
    expect(within(todo).getByRole("link", { name: /Sweep the shelf/ })).toHaveAttribute(
      "href",
      "/sessions/s-13/table?sweep=1",
    );
  });

  it("looks for wiki updates again when asked, and reads the session again", async () => {
    withSession({ lore_generation_status: "failed", lore_generation_error: "The model did not answer" });
    renderReview();
    const todo = await section("Still to do");
    expect(within(todo).getByText("The model did not answer.")).toBeInTheDocument();
    const reads = sessionsApi.fetchSession.mock.calls.length;

    await userEvent.click(within(todo).getByRole("button", { name: "Look for wiki updates again" }));

    expect(sessionsApi.generateLoreProposals).toHaveBeenCalledWith("s-13");
    await waitFor(() => expect(sessionsApi.fetchSession.mock.calls.length).toBeGreaterThan(reads));
  });

  it("says so when the wiki run would not start, with the server's reason", async () => {
    withSession({ lore_generation_status: null });
    sessionsApi.generateLoreProposals.mockRejectedValue(
      new ApiError("Wiki suggestions are already being generated for this session.", 409),
    );
    renderReview();
    const todo = await section("Still to do");
    await userEvent.click(within(todo).getByRole("button", { name: "Suggest wiki updates" }));

    expect(await within(todo).findByText("Wayside Table couldn’t look for wiki updates")).toBeInTheDocument();
    expect(within(todo).getByText("Wiki suggestions are already being generated for this session.")).toBeInTheDocument();
  });
});

/* ── The recording, and the one approval (D95) ────────────────────────────── */

describe("the recording", () => {
  it("says where it is, and what the table said before approval (D96)", async () => {
    renderReview();
    const rec = await section("The recording");
    expect(within(rec).getByText("Ready for you to look over")).toBeInTheDocument();
    const tally = within(rec).getByText("From the table:").closest("p");
    expect(tally).toHaveTextContent("From the table:3 say it looks right·1 flagged a problem");
  });

  it("holds the one Approve while approving will bin the audio", async () => {
    renderReview();
    const rec = await section("The recording");
    expect(within(rec).getByRole("button", { name: "Approve session…" })).toBeInTheDocument();
    const summary = await section("The summary");
    expect(within(summary).queryByRole("button", { name: "Approve session…" })).not.toBeInTheDocument();
  });

  it("asks once, naming every consequence in the session's own numbers", async () => {
    renderReview();
    const rec = await section("The recording");
    await waitFor(() => expect(highlightsApi.fetchSessionHighlights).toHaveBeenCalled());
    await userEvent.click(within(rec).getByRole("button", { name: "Approve session…" }));

    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Approve this session?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent(
      "The audio moves to the trash. You can restore it for 7 days, then Wayside Table deletes it permanently. The transcript and the summary stay.",
    );
    expect(ask).toHaveTextContent(
      "The summary is posted to Discord and its 3 highlights are published to the players.",
    );
    expect(ask).toHaveTextContent("Players are no longer asked whether it looks right.");

    withSession({ content_approved_at: "2026-09-10T17:00:00Z", content_approved_by_id: "u-dana", audio_processing_status: "trashed" });
    await userEvent.click(within(ask).getByRole("button", { name: "Approve and post" }));

    expect(sessionsApi.approveSessionContent).toHaveBeenCalledTimes(1);
    expect(sessionsApi.approveSessionContent).toHaveBeenCalledWith("s-13");
    const summary = await section("The summary");
    expect(await within(summary).findByRole("button", { name: "Withdraw approval" })).toBeInTheDocument();
    // The highlights are read again: approving published them.
    await waitFor(() => expect(highlightsApi.fetchSessionHighlights.mock.calls.length).toBeGreaterThan(1));
  });

  it("says an approval that did not go through where it was asked, with nothing moved (SE-050)", async () => {
    sessionsApi.approveSessionContent.mockRejectedValue(new Error("offline"));
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(within(rec).getByRole("button", { name: "Approve session…" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Approve and post" }));

    expect(await within(rec).findByText("Wayside Table couldn’t approve the session")).toBeInTheDocument();
    expect(
      within(rec).getByText("The transcript is still waiting for you, and Wayside Table hasn’t moved anything to the trash."),
    ).toBeInTheDocument();

    sessionsApi.approveSessionContent.mockResolvedValue({});
    await userEvent.click(within(rec).getByRole("button", { name: "Try again" }));
    expect(sessionsApi.approveSessionContent).toHaveBeenCalledTimes(2);
  });

  it("offers Try again for a recording that could not be transcribed", async () => {
    withSession({ audio_processing_status: "failed", audio_processing_error: "Whisper endpoint unreachable", summary: null });
    renderReview();
    const rec = await section("The recording");
    expect(within(rec).getByText("Wayside Table couldn’t transcribe the recording")).toBeInTheDocument();
    expect(within(rec).queryByRole("button", { name: "Approve session…" })).not.toBeInTheDocument();

    await userEvent.click(within(rec).getByRole("button", { name: "Try again" }));
    expect(sessionsApi.retryAudio).toHaveBeenCalledWith("s-13");
  });

  it("folds who the recording heard, and says which voice looks thin (API-025)", async () => {
    renderReview();
    const rec = await section("The recording");
    const fold = (await within(rec).findByText("Who the recording heard")).closest("details");
    expect(fold).toHaveTextContent("6 voices · 1 looks thin");
    const table = within(fold).getByRole("table");
    const ines = within(table).getByRole("rowheader", { name: "Ines she/her" }).closest("tr");
    expect(ines).toHaveTextContent("41 m");
    expect(ines).toHaveTextContent(
      "12 far fewer than their talking time suggests: their track may not have transcribed well",
    );
    expect(within(table).getByRole("rowheader", { name: "Dana she/her" })).toBeInTheDocument();
  });

  it("folds the full transcript, line by line, with pronouns and the rest to show", async () => {
    renderReview();
    const rec = await section("The recording");
    const fold = within(rec).getByText("The full transcript").closest("details");
    expect(fold).toHaveTextContent("60 lines");
    const first = within(fold).getAllByRole("listitem")[0];
    expect(first).toHaveTextContent("00:38:12Priya she/herOkay, I rope myself to Wren and I go for the ledge.");
    // The speaker labels are read-only: naming a voice waits for #542 (D103).
    expect(within(fold).queryByRole("combobox")).not.toBeInTheDocument();
    expect(within(fold).getByText(/… and 10 more lines/)).toBeInTheDocument();

    await userEvent.click(within(fold).getByRole("button", { name: "Show them" }));
    expect(within(fold).getAllByRole("listitem")).toHaveLength(60);
  });

  it("edits the transcript before approval, with the session's token, and keeps the edit on a conflict", async () => {
    sessionsApi.updateSession.mockRejectedValueOnce(
      new ApiError("This session was changed somewhere else since you opened it.", 409),
    );
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(within(rec).getByRole("button", { name: "Edit the transcript" }));
    const box = within(rec).getByRole("textbox", { name: "The transcript" });
    await userEvent.type(box, "!");
    await userEvent.click(within(rec).getByRole("button", { name: "Save the transcript" }));

    expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-13", {
      transcript: `${reviewSession().transcript}!`,
      expected_updated_at: "2026-09-10T15:00:00Z",
    });
    expect(await within(rec).findByText("The session changed while you were editing")).toBeInTheDocument();
    expect(within(rec).getByRole("textbox", { name: "The transcript" })).toHaveValue(`${reviewSession().transcript}!`);

    withSession({ updated_at: "2026-09-10T16:00:00Z" });
    await userEvent.click(within(rec).getByRole("button", { name: "Save mine anyway" }));
    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenLastCalledWith("s-13", {
        transcript: `${reviewSession().transcript}!`,
        expected_updated_at: "2026-09-10T16:00:00Z",
      }),
    );
    await waitFor(() => expect(within(rec).queryByRole("textbox")).not.toBeInTheDocument());
  });

  it("offers no transcript edit once it is approved", async () => {
    withSession({ content_approved_at: "2026-09-09T14:00:00Z", audio_processing_status: "trashed" });
    renderReview();
    const rec = await section("The recording");
    expect(within(rec).getByText("The full transcript")).toBeInTheDocument();
    expect(within(rec).queryByRole("button", { name: "Edit the transcript" })).not.toBeInTheDocument();
    // …and no tally: the question closed when it was approved.
    expect(within(rec).queryByText("From the table:")).not.toBeInTheDocument();
  });
});

/* ── A transcript in the bin (#680) ───────────────────────────────────────── */

describe("a transcript in the bin", () => {
  // What the server sends for one: no words, the stamp, and the day it goes.
  const BINNED = {
    transcript: null,
    transcript_trashed_at: "2026-09-09T05:00:00Z",
    transcript_permanent_deletion_at: "2026-09-16T05:00:00Z",
  };

  it("says it is there and until when, in place of the transcript", async () => {
    withSession(BINNED);
    renderReview();
    const rec = await section("The recording");

    const bin = within(rec).getByText("The transcript is in the trash").closest(".banner");
    expect(bin).toHaveTextContent(
      "Wayside Table deletes it permanently on Wed, Sep 16. Until then nobody can read or search it.",
    );
    // A state, not an alarm: it is there on every visit until it is restored.
    expect(bin).toHaveAttribute("role", "status");
    expect(within(bin).getByRole("button", { name: "Restore the transcript" })).toBeInTheDocument();
    // None of its words are on the page, and nothing asks for its speakers.
    expect(within(rec).queryByText("The full transcript")).not.toBeInTheDocument();
    expect(within(rec).queryByText("Who the recording heard")).not.toBeInTheDocument();
    expect(sessionsApi.fetchSpeakerStats).not.toHaveBeenCalled();
  });

  it("says nothing about a bin for a transcript that is not in one", async () => {
    renderReview();
    const rec = await section("The recording");
    expect(await within(rec).findByText("The full transcript")).toBeInTheDocument();
    expect(within(rec).queryByText("The transcript is in the trash")).not.toBeInTheDocument();
    expect(within(rec).queryByRole("button", { name: "Restore the transcript" })).not.toBeInTheDocument();
  });

  it("restores it, and the transcript is back", async () => {
    withSession(BINNED);
    renderReview();
    const rec = await section("The recording");
    // The page reads the session again once it is restored.
    withSession();

    await userEvent.click(within(rec).getByRole("button", { name: "Restore the transcript" }));

    expect(sessionsApi.restoreTranscript).toHaveBeenCalledWith("s-13");
    const done = (await within(rec).findByText("The transcript is restored")).closest(".banner");
    // The window was lengthened, so there is nothing more to say.
    expect(done).toHaveTextContent(/^The transcript is restored$/);
    expect(within(rec).queryByText("The transcript is in the trash")).not.toBeInTheDocument();
    expect(await within(rec).findByText("The full transcript")).toBeInTheDocument();
  });

  it("says so when the window has not changed and it will be binned again", async () => {
    withSession(BINNED);
    sessionsApi.restoreTranscript.mockResolvedValue({ returns_to_bin: true });
    renderReview();
    const rec = await section("The recording");
    withSession();

    await userEvent.click(within(rec).getByRole("button", { name: "Restore the transcript" }));

    const done = (await within(rec).findByText("The transcript is restored")).closest(".banner");
    expect(done).toHaveTextContent(
      "It’s older than this campaign keeps transcripts, so Wayside Table’s nightly clean-up puts it back in the trash unless the campaign keeps them for longer.",
    );
  });

  it("catches up, without an error, when it was restored somewhere else", async () => {
    withSession(BINNED);
    sessionsApi.restoreTranscript.mockRejectedValue(new ApiError("Not in the bin", 409));
    renderReview();
    const rec = await section("The recording");
    withSession();

    await userEvent.click(within(rec).getByRole("button", { name: "Restore the transcript" }));

    expect(await within(rec).findByText("The full transcript")).toBeInTheDocument();
    expect(within(rec).queryByText("Wayside Table couldn’t restore the transcript")).not.toBeInTheDocument();
  });

  it("says a restore that failed, with the transcript still in the bin", async () => {
    withSession(BINNED);
    sessionsApi.restoreTranscript.mockRejectedValue(new Error("offline"));
    renderReview();
    const rec = await section("The recording");

    await userEvent.click(within(rec).getByRole("button", { name: "Restore the transcript" }));

    const failed = (await within(rec).findByText("Wayside Table couldn’t restore the transcript")).closest(".banner");
    expect(failed).toHaveTextContent("It’s still in the trash. Try again.");
    expect(within(rec).getByText("The transcript is in the trash")).toBeInTheDocument();

    sessionsApi.restoreTranscript.mockResolvedValue({ returns_to_bin: false });
    withSession();
    await userEvent.click(within(failed).getByRole("button", { name: "Try again" }));
    expect(await within(rec).findByText("The transcript is restored")).toBeInTheDocument();
  });
});

/* ── The summary ──────────────────────────────────────────────────────────── */

describe("the summary", () => {
  it("holds the one Approve once approving would not bin the audio, and says a failure there", async () => {
    withSession({ audio_processing_status: "trashed", audio_permanent_deletion_at: "2026-09-15T05:00:00Z" });
    sessionsApi.approveSessionContent.mockRejectedValue(new Error("offline"));
    renderReview();
    const summary = await section("The summary");
    const rec = await section("The recording");
    expect(within(rec).queryByRole("button", { name: "Approve session…" })).not.toBeInTheDocument();

    await userEvent.click(within(summary).getByRole("button", { name: "Approve…" }));
    const ask = await dialog();
    expect(ask).not.toHaveTextContent("The audio moves to the bin");
    await userEvent.click(within(ask).getByRole("button", { name: "Approve and post" }));

    expect(await within(summary).findByText("Wayside Table couldn’t approve the session")).toBeInTheDocument();
    expect(
      within(summary).getByText("The summary is still waiting for you, and Wayside Table hasn’t posted or published anything."),
    ).toBeInTheDocument();
  });

  it("withdraws approval, after its question", async () => {
    withSession({ content_approved_at: "2026-09-09T14:00:00Z", content_approved_by_id: "u-dana", audio_processing_status: "trashed" });
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Withdraw approval" }));
    const ask = await dialog();
    expect(ask).toHaveTextContent(
      "So you can correct the summary. The highlights are hidden from the players until you approve it again.",
    );
    await userEvent.click(within(ask).getByRole("button", { name: "Withdraw approval" }));
    expect(sessionsApi.unapproveSessionContent).toHaveBeenCalledWith("s-13");
  });

  it("is edited by hand, and saved with the session's token", async () => {
    renderReview();
    const summary = await section("The summary");
    expect(within(summary).getByText(/The party woke to find the marked passage flooded/)).toBeInTheDocument();
    await userEvent.click(within(summary).getByRole("button", { name: "Edit it yourself" }));
    const box = within(summary).getByRole("textbox", { name: "The summary" });
    await userEvent.clear(box);
    await userEvent.type(box, "The tide took the ledge.");
    await userEvent.click(within(summary).getByRole("button", { name: "Save the summary" }));

    expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-13", {
      summary: "The tide took the ledge.",
      expected_updated_at: "2026-09-10T15:00:00Z",
    });
    await waitFor(() => expect(within(summary).queryByRole("textbox")).not.toBeInTheDocument());
  });

  it("will not approve what is being edited, and says why", async () => {
    withSession({ audio_processing_status: "trashed" });
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Edit it yourself" }));
    // The row of actions gives way to Save and Cancel while editing.
    expect(within(summary).queryByRole("button", { name: "Approve session…" })).not.toBeInTheDocument();
    const rec = await section("The recording");
    expect(within(rec).queryByRole("button", { name: "Approve session…" })).not.toBeInTheDocument();
  });

  it("rewrites from the events, and says where the rewrite is until it is done", async () => {
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Rewrite from the events" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Rewrite the summary from the events?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("Wayside Table rewrites it from the same events. The summary you have now is kept in Versions.");
    // Not approved yet, so nothing about Discord.
    expect(ask).not.toHaveTextContent("already approved");

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({
      status: "pending",
      stale: false,
      requested_at: "2026-09-10T16:59:12Z",
    });
    await userEvent.click(within(ask).getByRole("button", { name: "Rewrite it" }));
    expect(sessionsApi.recomposeSummary).toHaveBeenCalledWith("s-13", "run-2", []);
    // Eleven: the table note and the struck moment are not composed from.
    expect(await within(summary).findByText("Rewriting from 11 events")).toBeInTheDocument();
    // The three buttons a rewrite holds say why once, not three times side by
    // side — and each still carries its reason for a screen reader.
    expect(
      within(summary).getByText("A rewrite is running. Editing, rewriting and approving wait for it."),
    ).toBeInTheDocument();
    const again = within(summary).getByRole("button", { name: "Rewrite from the events" });
    expect(again).toHaveAttribute("aria-disabled", "true");
    expect(again).toHaveAccessibleDescription("A rewrite is already running.");
    expect(within(summary).getByRole("button", { name: "Edit it yourself" })).toHaveAccessibleDescription(
      "Not while the summary is being rewritten.",
    );
    // The events wait too, and say so once.
    const events = await section("The events it was built from");
    expect(
      within(events).getByText("A rewrite is running. Events can be corrected once it finishes."),
    ).toBeInTheDocument();
    expect(within(events).queryByRole("button", { name: /Strike the event/ })).not.toBeInTheDocument();

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "done", stale: false, run_id: "run-3" });
    const reads = sessionsApi.fetchSummaryVersions.mock.calls.length;
    await tick();
    expect(await within(summary).findByText("Rewritten from the events")).toBeInTheDocument();
    expect(within(summary).getByText("The earlier version is in Versions, and you can restore it.")).toBeInTheDocument();
    await waitFor(() => expect(sessionsApi.fetchSummaryVersions.mock.calls.length).toBeGreaterThan(reads));
  });

  it("says the Discord post stays as it is when rewriting an approved summary", async () => {
    withSession({ content_approved_at: "2026-09-09T14:00:00Z", audio_processing_status: "trashed" });
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Rewrite from the events" }));
    expect(await dialog()).toHaveTextContent(
      "It’s already approved and posted. The Discord post won’t change unless you withdraw approval and approve again.",
    );
  });

  it("says a rewrite that has shown nothing for too long, and starts it again", async () => {
    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({
      status: "pending",
      stale: true,
      requested_at: "2026-09-10T16:26:00Z",
    });
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("This rewrite has shown nothing for 34 minutes")).toBeInTheDocument();
    expect(within(summary).getByText("The summary hasn’t changed. You can start the rewrite again.")).toBeInTheDocument();
    await userEvent.click(within(summary).getByRole("button", { name: "Start it again" }));
    expect(sessionsApi.recomposeSummary).toHaveBeenCalledWith("s-13", "run-2", []);
  });

  it("says a rewrite that failed, with the model's error, and that nothing changed", async () => {
    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({
      status: "failed",
      stale: false,
      error: "the session was too long for it in one piece",
    });
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("The rewrite failed")).toBeInTheDocument();
    expect(
      within(summary).getByText(
        "The model answered with an error: the session was too long for it in one piece. The summary didn’t change.",
      ),
    ).toBeInTheDocument();
    expect(within(summary).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

/* ── Versions (D51) ───────────────────────────────────────────────────────── */

describe("what the summary was written with (#1869)", () => {
  const ran = (over) =>
    sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
      ...RUN,
      summary_length: "standard",
      summary_instructions: null,
      summary_settings_changed: false,
      ...over,
    });
  const CHANGED = "This campaign’s summary settings have changed";

  it("is said under the summary", async () => {
    ran();
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("Standard length, no instructions")).toBeInTheDocument();
    expect(within(summary).queryByText(CHANGED)).not.toBeInTheDocument();
  });

  it("quotes the instructions, and offers a rewrite once the settings have changed", async () => {
    ran({ summary_length: "short", summary_instructions: "Dry.", summary_settings_changed: true });
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("Short. “Dry.”")).toBeInTheDocument();
    const banner = within(summary).getByText(CHANGED).closest(".banner");
    await userEvent.click(within(banner).getByRole("button", { name: "Rewrite from the events" }));
    expect(await dialog()).toBeInTheDocument();
    expect(sessionsApi.recomposeSummary).not.toHaveBeenCalled();
  });

  it("doesn’t ask for a rewrite of an approved summary", async () => {
    withSession({ content_approved_at: "2026-09-09T14:00:00Z", content_approved_by_id: "u-dana" });
    ran({ summary_settings_changed: true });
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("Standard length, no instructions")).toBeInTheDocument();
    expect(within(summary).queryByText(CHANGED)).not.toBeInTheDocument();
  });

  it("says nothing about a summary somebody edited or restored", async () => {
    ran({ summary_settings_changed: true });
    sessionsApi.fetchSummaryVersions.mockResolvedValue(
      VERSIONS.map((v) => (v.showing ? { ...v, source: "gm_edit" } : v)),
    );
    renderReview();
    const summary = await section("The summary");
    expect(await within(summary).findByText("Versions")).toBeInTheDocument();
    expect(within(summary).queryByText("Standard length, no instructions")).not.toBeInTheDocument();
    expect(within(summary).queryByText(CHANGED)).not.toBeInTheDocument();
  });
});

describe("versions", () => {
  it("lists every one by what made it, and puts one back after asking", async () => {
    renderReview();
    const summary = await section("The summary");
    const fold = (await within(summary).findByText("Versions")).closest("details");
    expect(fold).toHaveTextContent("3 · any can be restored");
    const rows = within(fold).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Rewritten after 2 corrections");
    expect(rows[0]).toHaveTextContent("Showing");
    expect(rows[1]).toHaveTextContent("Your edit");
    expect(rows[2]).toHaveTextContent("From the recording");

    await userEvent.click(within(rows[1]).getByRole("button", { name: "Restore this version" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Restore your edit from Wednesday?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("It replaces the summary you have now, which stays in Versions.");
    await userEvent.click(within(ask).getByRole("button", { name: "Restore" }));

    expect(sessionsApi.putBackSummaryVersion).toHaveBeenCalledWith("s-13", "v-2", "2026-09-10T15:00:00Z");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("keeps the question open, and reads again, when the summary changed meanwhile", async () => {
    sessionsApi.putBackSummaryVersion.mockRejectedValue(
      new ApiError("This session was changed somewhere else since you opened it.", 409),
    );
    renderReview();
    const summary = await section("The summary");
    const fold = (await within(summary).findByText("Versions")).closest("details");
    await userEvent.click(within(fold).getAllByRole("button", { name: "Restore this version" })[0]);
    const reads = sessionsApi.fetchSession.mock.calls.length;
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Restore" }));

    expect(await within(await dialog()).findByText("Wayside Table couldn’t restore it")).toBeInTheDocument();
    await waitFor(() => expect(sessionsApi.fetchSession.mock.calls.length).toBeGreaterThan(reads));
  });
});

/* ── Transcribe the recording again and the transcript's versions (#1491) ───────────────────── */

const TRANSCRIPT_VERSIONS = [
  {
    id: "tv-2",
    source: "pipeline",
    created_at: "2026-09-10T15:00:00Z",
    created_by: null,
    restored_from_id: null,
    showing: true,
    preview: "[00:00:01] Dana: The passage is flooded.",
  },
  {
    id: "tv-1",
    source: "gm_edit",
    created_at: "2026-09-09T20:00:00Z", // Wed 9 Sep, 3:00 PM CDT
    created_by: { id: "u-dana", name: "Dana Whitlock" },
    restored_from_id: null,
    showing: false,
    preview: "[00:00:01] Dana: The passage is dry.",
  },
];

describe("speech missing from the transcript (#1609)", () => {
  const lost = (clips, seconds) =>
    sessionsApi.fetchLatestSummarisationRun.mockResolvedValue({
      ...RUN,
      transcription_losses: { clips, seconds, speech_seconds: 9000, spans: [[10, 20]] },
    });

  it("says how much, and that processing again may get it back", async () => {
    lost(3, 95);
    sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: true, reason: null, estimate_minutes: 40 });
    renderReview();
    const rec = await section("The recording");
    expect(await within(rec).findByText("Some speech is missing from the transcript")).toBeInTheDocument();
    expect(rec).toHaveTextContent("Wayside Table couldn’t transcribe 3 clips of the recording, 1 m 35 s in all.");
    await waitFor(() => expect(rec).toHaveTextContent("Transcribe the recording again to try to recover the missing speech."));
  });

  it("doesn’t suggest it when the recording can’t be processed again", async () => {
    lost(1, 12);
    renderReview();
    const rec = await section("The recording");
    await within(rec).findByText("Some speech is missing from the transcript");
    expect(rec).toHaveTextContent("couldn’t transcribe 1 clip of the recording, 12 s in all.");
    expect(rec).not.toHaveTextContent("to try to recover");
  });

  it("says nothing when nothing was lost", async () => {
    renderReview();
    const rec = await section("The recording");
    await waitFor(() => expect(sessionsApi.fetchLatestSummarisationRun).toHaveBeenCalled());
    expect(rec).not.toHaveTextContent("Some speech is missing");
  });
});

describe("process again", () => {
  it("is not offered when the server says it cannot be", async () => {
    renderReview();
    const rec = await section("The recording");
    await waitFor(() => expect(sessionsApi.fetchProcessAgain).toHaveBeenCalledWith("s-13"));
    expect(within(rec).queryByRole("button", { name: "Transcribe the recording again…" })).not.toBeInTheDocument();
  });

  it("asks first, saying what is replaced, what is kept and how long it takes", async () => {
    sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: true, reason: null, estimate_minutes: 40 });
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(await within(rec).findByRole("button", { name: "Transcribe the recording again…" }));

    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Transcribe the recording again?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent(
      "It makes a new transcript and summary from the recording, and replaces any edits you made to the transcript. The current transcript and summary are kept as versions you can restore.",
    );
    expect(ask).toHaveTextContent("It takes about 40 minutes.");
    await userEvent.click(within(ask).getByRole("button", { name: "Transcribe the recording again" }));

    expect(sessionsApi.processAgain).toHaveBeenCalledWith("s-13");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("says roughly how long when there is no estimate", async () => {
    sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: true, reason: null, estimate_minutes: null });
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(await within(rec).findByRole("button", { name: "Transcribe the recording again…" }));
    expect(await dialog()).toHaveTextContent("It can take a while: about half as long as the recording.");
  });

  it("says why when it is refused", async () => {
    sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: true, reason: null, estimate_minutes: 40 });
    sessionsApi.processAgain.mockRejectedValue(
      new ApiError("This recording is already being processed.", 409),
    );
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(await within(rec).findByRole("button", { name: "Transcribe the recording again…" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Transcribe the recording again" }));

    const ask = await dialog();
    expect(await within(ask).findByText("Wayside Table couldn’t start transcribing the recording")).toBeInTheDocument();
    expect(ask).toHaveTextContent("This recording is already being processed.");
  });
});

describe("summarize the transcript again (#1868)", () => {
  const AGAIN = "Summarize the transcript again…";
  const EDITED = "The transcript was edited after this summary’s events were made";
  const may = (more = {}) =>
    sessionsApi.fetchNewSummary.mockResolvedValue({
      allowed: true,
      reason: null,
      transcript_edited: false,
      ...more,
    });

  it("sits beside transcribing again, and says what it replaces first", async () => {
    may();
    sessionsApi.fetchProcessAgain.mockResolvedValue({ allowed: true, reason: null, estimate_minutes: 40 });
    renderReview();
    const rec = await section("The recording");
    expect(await within(rec).findByRole("button", { name: "Transcribe the recording again…" })).toBeInTheDocument();
    await userEvent.click(await within(rec).findByRole("button", { name: AGAIN }));

    const ask = await dialog();
    expect(ask).toHaveTextContent("The transcript doesn’t change.");
    expect(ask).toHaveTextContent("This replaces the events and every correction made to them.");
    expect(sessionsApi.summarizeAgain).not.toHaveBeenCalled();
    await userEvent.click(within(ask).getByRole("button", { name: "Summarize the transcript again" }));
    expect(sessionsApi.summarizeAgain).toHaveBeenCalledWith("s-13");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("is offered by the summary when the transcript was edited since", async () => {
    may({ transcript_edited: true });
    renderReview();
    const sum = await section("The summary");
    expect(await within(sum).findByText(EDITED)).toBeInTheDocument();
    await userEvent.click(within(sum).getByRole("button", { name: AGAIN }));
    expect(within(await dialog()).getByRole("heading", { name: "Summarize the transcript again?" })).toBeInTheDocument();
  });

  it("says nothing about the transcript when nobody edited it", async () => {
    may();
    renderReview();
    await within(await section("The recording")).findByRole("button", { name: AGAIN });
    expect(screen.queryByText(EDITED)).not.toBeInTheDocument();
  });

  it("says why it can’t be done", async () => {
    may({ allowed: false, reason: "The recording is no longer on this server.", transcript_edited: true });
    renderReview();
    const sum = await section("The summary");
    await within(sum).findByText(EDITED);
    expect(sum).toHaveTextContent("The recording is no longer on this server.");
    expect(screen.queryByRole("button", { name: AGAIN })).not.toBeInTheDocument();
  });

  it("says why when it is refused", async () => {
    may();
    sessionsApi.summarizeAgain.mockRejectedValue(
      new ApiError("This recording is already being processed.", 409),
    );
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(await within(rec).findByRole("button", { name: AGAIN }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Summarize the transcript again" }));
    const ask = await dialog();
    expect(await within(ask).findByText("Wayside Table couldn’t start the new summary")).toBeInTheDocument();
    expect(ask).toHaveTextContent("This recording is already being processed.");
  });
});

describe("the transcript's versions", () => {
  it("lists them beside the transcript, and puts one back after asking", async () => {
    sessionsApi.fetchTranscriptVersions.mockResolvedValue(TRANSCRIPT_VERSIONS);
    renderReview();
    const rec = await section("The recording");
    const fold = (await within(rec).findByText("Transcript versions")).closest("details");
    expect(fold).toHaveTextContent("2 · any can be restored");
    const rows = within(fold).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("From the recording");
    expect(rows[0]).toHaveTextContent("Showing");
    expect(rows[1]).toHaveTextContent("Your edit");

    await userEvent.click(within(rows[1]).getByRole("button", { name: "Restore this version" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Restore your edit from Wednesday?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("It replaces the transcript you have now, which stays in Versions.");
    await userEvent.click(within(ask).getByRole("button", { name: "Restore" }));

    expect(sessionsApi.putBackTranscriptVersion).toHaveBeenCalledWith("s-13", "tv-1", "2026-09-10T15:00:00Z");
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
  });

  it("names a version an erasure wrote", async () => {
    sessionsApi.fetchTranscriptVersions.mockResolvedValue([
      { ...TRANSCRIPT_VERSIONS[0], source: "erasure" },
      TRANSCRIPT_VERSIONS[1],
    ]);
    renderReview();
    const rec = await section("The recording");
    const fold = (await within(rec).findByText("Transcript versions")).closest("details");
    expect(within(fold).getAllByRole("listitem")[0]).toHaveTextContent("A member’s lines removed");
  });
});

/* ── Saved corrections (D31, D104) ────────────────────────────────────────── */

describe("the saved corrections", () => {
  it("say how many are waiting and when they were made, at the top", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("3 changes waiting to be applied")).closest(".banner");
    expect(banner).toHaveTextContent("Made this morning. Nothing changes in the summary until you rewrite it.");
    expect(within(banner).getByRole("button", { name: "Rewrite the summary" })).toBeInTheDocument();
    expect(within(banner).getByRole("button", { name: "Discard the 3" })).toBeInTheDocument();
  });

  it("are applied by a rewrite, and say so when it is done", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("3 changes waiting to be applied")).closest(".banner");
    await userEvent.click(within(banner).getByRole("button", { name: "Rewrite the summary" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Rewrite the summary from the corrected events?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("Your 3 changes are applied. The summary you have now is kept in Versions.");

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "pending", stale: false, requested_at: "2026-09-10T16:59:00Z" });
    await userEvent.click(within(ask).getByRole("button", { name: "Rewrite it" }));
    expect(sessionsApi.recomposeFromSaved).toHaveBeenCalledWith("s-13", "run-2");
    expect(sessionsApi.recomposeSummary).not.toHaveBeenCalled();

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "done", stale: false });
    sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
    await tick();
    const applied = (await screen.findByText("3 changes applied")).closest(".banner");
    expect(applied).toHaveTextContent("Wayside Table rewrote the summary from them. The version before is in Versions.");
    const summary = await section("The summary");
    expect(within(summary).getByText("Rewritten from the corrected events")).toBeInTheDocument();
  });

  it("are discarded after asking", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("3 changes waiting to be applied")).closest(".banner");
    await userEvent.click(within(banner).getByRole("button", { name: "Discard the 3" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Discard the 3 changes?" })).toBeInTheDocument();

    sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
    await userEvent.click(within(ask).getByRole("button", { name: "Discard them" }));
    expect(sessionsApi.discardPendingCorrections).toHaveBeenCalledWith("s-13");
    await waitFor(() =>
      expect(screen.queryByText("3 changes waiting to be applied")).not.toBeInTheDocument(),
    );
  });

  it("made against an older summary can only be discarded", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue({ ...PENDING, stale: true });
    renderReview();
    const banner = (await screen.findByText("3 changes were made to an older summary")).closest(".banner");
    expect(banner).toHaveTextContent("The summary was rewritten since then, so they can no longer be applied.");
    expect(within(banner).queryByRole("button", { name: "Rewrite the summary" })).not.toBeInTheDocument();
    expect(within(banner).getByRole("button", { name: "Discard the 3" })).toBeInTheDocument();
  });

  it("are no banner at all when there are none", async () => {
    renderReview();
    await section("Still to do");
    await waitFor(() => expect(sessionsApi.fetchPendingCorrections).toHaveBeenCalled());
    expect(screen.queryByText(/waiting to be applied/)).not.toBeInTheDocument();
  });
});

/* ── The events it was built from (D31, D104) ─────────────────────────────── */

describe("the events", () => {
  const rowOf = (el, text) => within(el).getByText(text).closest("li");

  it("lists each event — time, who, what — with the one that did not check out, and folds the table notes", async () => {
    renderReview();
    const events = await section("The events it was built from");
    expect(
      await within(events).findByText("14 events checked against the transcript · 1 didn’t match the transcript"),
    ).toBeInTheDocument();
    const ossian = rowOf(events, "Roped to Wren, tried the ledge and fell in.");
    expect(ossian).toHaveTextContent("0:38");
    expect(ossian).toHaveTextContent("Ossian Vale");
    // Somebody the recording could not attach to it (SE-071).
    expect(rowOf(events, "Someone asked whether the ledge had ever held anyone.")).toHaveTextContent("Unclear");
    // IS-240: listed where it falls, marked, with the reason.
    const quill = rowOf(events, "Sister Quill named the assay office's clerk.");
    expect(quill).toHaveTextContent("Didn’t pass the check: Sister Quill was not at the table; nobody said this.");
    expect(within(quill).getByRole("button", { name: "At 1:09:12 in the transcript" })).toBeInTheDocument();
    // What the last rewrite struck, for its GM (SE-085).
    expect(rowOf(events, "Would not say where she had been.")).toHaveTextContent("struck by a GM · only GMs see it");

    const fold = within(events).getByText("1 table note").closest("details");
    expect(fold).toHaveTextContent("rules calls, dice and snacks, kept out of the story");
    expect(within(fold).getByText("Moved the tokens onto the stair.")).toBeInTheDocument();
    expect(within(fold).getByRole("button", { name: "Make it story" })).toBeInTheDocument();
  });

  it("strikes one at once — saved, counted in the banner — and Undo saves what remains", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Strike the event at 0:38:12" }));

    expect(sessionsApi.savePendingCorrections).toHaveBeenCalledWith("s-13", "b-00:38:12", [{ action: "strike" }]);
    const row = rowOf(events, "Roped to Wren, tried the ledge and fell in.");
    expect(await within(row).findByText("Struck")).toBeInTheDocument();
    const banner = (await screen.findByText("1 change waiting to be applied")).closest(".banner");
    expect(banner).toHaveTextContent(
      "Saved as you made it. It’ll still be here if you close this. Nothing changes in the summary until you rewrite it.",
    );

    await userEvent.click(within(row).getByRole("button", { name: "Undo the strike, at 0:38:12" }));
    expect(sessionsApi.savePendingCorrections).toHaveBeenLastCalledWith("s-13", "b-00:38:12", []);
    await waitFor(() => expect(screen.queryByText("1 change waiting to be applied")).not.toBeInTheDocument());
  });

  it("saves one correction at a time, so an older answer can't undo a newer one (#1734)", async () => {
    let fail;
    sessionsApi.savePendingCorrections.mockImplementationOnce(() => new Promise((_, reject) => (fail = reject)));
    renderReview();
    const events = await section("The events it was built from");
    const strikes = await within(events).findAllByRole("button", { name: /^Strike the event/ });
    await userEvent.click(strikes[0]);
    await userEvent.click(strikes[1]);
    expect(sessionsApi.savePendingCorrections).toHaveBeenCalledTimes(1);
    // The second goes once the first has answered, even with a refusal.
    await act(async () => fail(new ApiError("Boom", 500)));
    await waitFor(() => expect(sessionsApi.savePendingCorrections).toHaveBeenCalledTimes(2));
  });

  it("rewords one in up to 500 characters, and keeps what it said behind “Corrected by you”", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Reword the event at 0:38:12" }));
    const box = within(events).getByRole("textbox", { name: "The event at 0:38:12, reworded" });
    expect(box).toHaveFocus();
    expect(box).toHaveAttribute("maxlength", "500");
    expect(within(events).getByText("43 of 500")).toBeInTheDocument();

    await userEvent.clear(box);
    await userEvent.type(box, "Roped himself to Wren, tried the ledge, and went in.");
    expect(within(events).getByText("52 of 500")).toBeInTheDocument();
    await userEvent.click(within(events).getByRole("button", { name: "Save the correction" }));

    expect(sessionsApi.savePendingCorrections).toHaveBeenCalledWith("s-13", "b-00:38:12", [
      { action: "rewrite", summary: "Roped himself to Wren, tried the ledge, and went in." },
    ]);
    const row = (await within(events).findByText("Roped himself to Wren, tried the ledge, and went in.")).closest("li");
    expect(within(row).getByText("Reworded")).toBeInTheDocument();
    const was = within(row).getByText("Corrected by you").closest("details");
    expect(was).toHaveTextContent("Roped to Wren, tried the ledge and fell in.");
  });

  describe("who was involved (#1190)", () => {
    const openReword = async () => {
      const events = await section("The events it was built from");
      await userEvent.click(await within(events).findByRole("button", { name: "Reword the event at 0:38:12" }));
      return events;
    };
    const rowOf = async (events) =>
      (await within(events).findByText("Roped to Wren, tried the ledge and fell in.")).closest("li");
    const comboOf = (events) => within(events).getByRole("combobox", { name: "Add someone to the event at 0:38:12" });

    it("shows the event's people as chips, each removable by name, and sends none when they are left alone", async () => {
      renderReview();
      const events = await openReword();
      expect(within(events).getByRole("list", { name: "People in the event at 0:38:12" })).toHaveTextContent("Ossian Vale");
      expect(within(events).getByRole("button", { name: "Remove Ossian Vale" })).toBeInTheDocument();
      const box = within(events).getByRole("textbox", { name: "The event at 0:38:12, reworded" });
      await userEvent.type(box, " Twice.");
      await userEvent.click(within(events).getByRole("button", { name: "Save the correction" }));
      const items = sessionsApi.savePendingCorrections.mock.calls.at(-1)[2];
      expect(items).toEqual([{ action: "rewrite", summary: "Roped to Wren, tried the ledge and fell in. Twice." }]);
      expect(items[0]).not.toHaveProperty("actors");
    });

    it("adds someone from the list with Enter, with who plays them, and saves it with the reword", async () => {
      renderReview();
      const events = await openReword();
      const combo = comboOf(events);
      await userEvent.type(combo, "wr");
      const option = await within(events).findByRole("option", { name: /Wren Halloway/ });
      expect(option).toHaveTextContent("played by Dana");
      expect(combo).toHaveAttribute("aria-activedescendant", option.id);
      await userEvent.keyboard("{Enter}");
      expect(within(events).getByRole("button", { name: "Remove Wren Halloway" })).toBeInTheDocument();
      expect(combo).toHaveValue("");
      await userEvent.click(within(events).getByRole("button", { name: "Save the correction" }));

      expect(sessionsApi.savePendingCorrections).toHaveBeenLastCalledWith("s-13", "b-00:38:12", [
        { action: "rewrite", summary: "Roped to Wren, tried the ledge and fell in.", actors: ["Ossian Vale", "Wren Halloway"] },
      ]);
      const row = await rowOf(events);
      expect(within(row).getByText("People changed")).toBeInTheDocument();
      expect(row).toHaveTextContent("Ossian Vale, Wren Halloway");
      // What the model said stays behind the same fold a reworded summary does.
      expect(within(row).getByText("Corrected by you").closest("details")).toHaveTextContent("People were: Ossian Vale");
    });

    it("offers a name nothing matches as a free name, and Enter adds it", async () => {
      renderReview();
      const events = await openReword();
      await userEvent.type(comboOf(events), "Hob");
      expect(await within(events).findByRole("option", { name: "Add “Hob”" })).toBeInTheDocument();
      await userEvent.keyboard("{Enter}");
      await userEvent.click(within(events).getByRole("button", { name: "Save the correction" }));
      expect(sessionsApi.savePendingCorrections.mock.calls.at(-1)[2][0].actors).toEqual(["Ossian Vale", "Hob"]);
    });

    it("allows nobody: the box says so plainly, and [] is saved and shown", async () => {
      renderReview();
      const events = await openReword();
      await userEvent.click(within(events).getByRole("button", { name: "Remove Ossian Vale" }));
      expect(within(events).getByText("No one in particular")).toBeInTheDocument();
      // Focus went to the combobox, not off the page.
      expect(comboOf(events)).toHaveFocus();
      await userEvent.click(within(events).getByRole("button", { name: "Save the correction" }));
      expect(sessionsApi.savePendingCorrections).toHaveBeenLastCalledWith("s-13", "b-00:38:12", [
        { action: "rewrite", summary: "Roped to Wren, tried the ledge and fell in.", actors: [] },
      ]);
      const row = await rowOf(events);
      expect(row).toHaveTextContent("No one in particular");
      expect(within(row).getByText("People were: Ossian Vale")).toBeInTheDocument();
    });

    it("closes the list with Escape first, and cancels the reword with the next", async () => {
      renderReview();
      const events = await openReword();
      const combo = comboOf(events);
      await userEvent.type(combo, "wr");
      await within(events).findByRole("option", { name: /Wren Halloway/ });
      await userEvent.keyboard("{Escape}");
      expect(combo).toHaveAttribute("aria-expanded", "false");
      expect(within(events).getByRole("textbox")).toBeInTheDocument();
      await userEvent.keyboard("{Escape}");
      expect(within(events).queryByRole("textbox")).not.toBeInTheDocument();
      expect(sessionsApi.savePendingCorrections).not.toHaveBeenCalled();
    });

    it("shows the GM the people the model named, on an event whose people they already changed", async () => {
      sessionsApi.fetchSessionEventLog.mockResolvedValue({
        run_id: "run-2",
        created_at: null,
        events: GM_EVENTS.map((e) =>
          e.beat_id === "b-00:38:12" ? { ...e, actors: ["Wren Halloway"], original_actors: ["Ossian Vale"] } : e,
        ),
      });
      renderReview();
      const events = await section("The events it was built from");
      const row = await rowOf(events);
      expect(row).toHaveTextContent("Wren Halloway");
      expect(within(row).getByText("Corrected by you").closest("details")).toHaveTextContent("People were: Ossian Vale");
    });
  });

  it("holds the other events' Reword while one is being typed, and gives the keyboard back (#1733, #1735)", async () => {
    renderReview();
    const events = await section("The events it was built from");
    const reword = await within(events).findByRole("button", { name: "Reword the event at 0:38:12" });
    const other = () => within(events).getAllByRole("button", { name: /^Reword the event/ }).find((b) => !b.getAttribute("aria-label").endsWith("0:38:12"));
    expect(other()).not.toHaveAttribute("aria-disabled", "true");
    await userEvent.click(reword);
    await userEvent.type(within(events).getByRole("textbox"), " Twice.");
    expect(other()).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(within(events).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(within(events).getByRole("button", { name: "Reword the event at 0:38:12" })).toHaveFocus());
    expect(other()).not.toHaveAttribute("aria-disabled", "true");
  });

  it("cancels a rewording with Escape, saving nothing (SE-155)", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Reword the event at 0:38:12" }));
    await userEvent.type(within(events).getByRole("textbox"), " Twice.{Escape}");
    expect(within(events).queryByRole("textbox")).not.toBeInTheDocument();
    expect(sessionsApi.savePendingCorrections).not.toHaveBeenCalled();
  });

  it("changes a kind from ⋯ More, with a picker that opens ready to choose, and emphasises another", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "More for the event at 0:38:12" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Change what kind it is…" }));
    const pick = within(events).getByRole("combobox", { name: "What kind of event, at 0:38:12" });
    expect(pick).toHaveFocus();
    // Every story kind but the one it has.
    expect(within(pick).getAllByRole("option").map((o) => o.value)).toEqual([
      "combat",
      "decision",
      "reveal",
      "travel",
      "social",
    ]);
    await userEvent.selectOptions(pick, "reveal");
    await userEvent.click(within(events).getByRole("button", { name: "Apply" }));
    expect(sessionsApi.savePendingCorrections).toHaveBeenCalledWith("s-13", "b-00:38:12", [
      { action: "relabel", kind: "reveal" },
    ]);
    expect(await within(events).findByText("→ story: reveal")).toBeInTheDocument();

    await userEvent.click(within(events).getByRole("button", { name: "More for the event at 1:03:44" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Emphasize" }));
    expect(sessionsApi.savePendingCorrections).toHaveBeenLastCalledWith("s-13", "b-01:03:44", [
      { action: "emphasise" },
    ]);
    expect(await within(events).findByText("→ emphasized")).toBeInTheDocument();
  });

  it("closes the kind picker with Escape (SE-156)", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "More for the event at 0:38:12" }));
    await userEvent.click(screen.getByRole("menuitem", { name: "Change what kind it is…" }));
    await userEvent.keyboard("{Escape}");
    expect(within(events).queryByRole("combobox")).not.toBeInTheDocument();
    expect(sessionsApi.savePendingCorrections).not.toHaveBeenCalled();
  });

  it("brings a table note into the story, as the kind chosen", async () => {
    renderReview();
    const events = await section("The events it was built from");
    const fold = (await within(events).findByText("1 table note")).closest("details");
    await userEvent.click(within(fold).getByRole("button", { name: "Make it story" }));
    await userEvent.selectOptions(within(fold).getByRole("combobox"), "travel");
    await userEvent.click(within(fold).getByRole("button", { name: "Apply" }));
    expect(sessionsApi.savePendingCorrections).toHaveBeenCalledWith("s-13", "b-00:58:20", [
      { action: "relabel", kind: "travel" },
    ]);
    expect(await within(fold).findByText("→ story: travel")).toBeInTheDocument();
  });

  it("says a refusal beside the row, in the server's words", async () => {
    sessionsApi.savePendingCorrections.mockRejectedValue(
      new ApiError("That event is already struck.", 422),
    );
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Strike the event at 0:38:12" }));
    const row = rowOf(events, "Roped to Wren, tried the ledge and fell in.");
    expect(await within(row).findByRole("alert")).toHaveTextContent("That event is already struck.");
    expect(within(row).queryByText("Struck")).not.toBeInTheDocument();
  });

  it("shows the corrections already saved, on their rows", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const events = await section("The events it was built from");
    const row = (await within(events).findAllByText("Corrected."))[0].closest("li");
    expect(within(row).getByText("Reworded")).toBeInTheDocument();
    expect(within(row).getByText("Corrected by you").closest("details")).toHaveTextContent(
      "Roped to Wren, tried the ledge and fell in.",
    );
  });

  it("cites the transcript by its time, and opens it at that line (D104)", async () => {
    renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "At 0:38:12 in the transcript" }));
    const rec = await section("The recording");
    const fold = within(rec).getByText("The full transcript").closest("details");
    expect(fold).toHaveAttribute("open");
    await waitFor(() => expect(within(fold).getAllByRole("listitem")[0]).toHaveFocus());
  });
});

/* ── Stars and wishes (IS-214) ────────────────────────────────────────────── */

describe("stars and wishes", () => {
  it("says so when nobody has answered", async () => {
    renderReview();
    const sec = await section("Stars and wishes");
    expect(await within(sec).findByText("No stars or wishes yet.")).toBeInTheDocument();
  });

  it("names an author only where the server sent a name", async () => {
    feedbackApi.fetchSessionFeedback.mockResolvedValue({
      count: 2,
      items: [
        { star: "The bridge", wish: "Fewer maps", signed_by: "Priya Raghunathan", created_at: "2026-09-10T17:00:00Z" },
        { star: "The ferry", wish: null, signed_by: null, created_at: "2026-09-10T18:00:00Z" },
      ],
    });
    renderReview();
    const sec = await section("Stars and wishes");
    expect(await within(sec).findByText("The bridge")).toBeInTheDocument();
    expect(within(sec).getByText("Fewer maps")).toBeInTheDocument();
    expect(within(sec).getByText("Priya Raghunathan")).toBeInTheDocument();
    expect(within(sec).getByText("The ferry")).toBeInTheDocument();
    expect(within(sec).getAllByRole("listitem")).toHaveLength(2);
    expect(within(sec).queryByText("Wish", { selector: ".faint" })).toBeInTheDocument();
  });
});

/* ── Who was there, and as whom ───────────────────────────────────────────── */

describe("who was there", () => {
  it("says who the recording heard or saw, and the voice it matched to nobody (SE-142)", async () => {
    sessionsApi.fetchAttendanceProposals.mockResolvedValue(PROPOSALS);
    renderReview();
    const who = await section("Who was there");
    const banner = (await within(who).findByText("Worked out from the recording")).closest(".banner");
    expect(banner).toHaveTextContent(
      "5 were heard or seen. 1 more voice spoke for about 90 seconds and matched nobody. It’s usually someone on a guest’s account.",
    );
    const row = (name) => within(who).getAllByRole("listitem").find((li) => li.textContent.includes(name));
    expect(row("Ossian Vale")).toHaveTextContent("spoke");
    expect(row("Nix Tallow")).toHaveTextContent("in channel, silent");
    expect(row("Sister Quill")).toHaveTextContent("not heard");
    expect(row("Speaker A")).toHaveTextContent("not matched to anyone");
    expect(row("Speaker A")).toHaveTextContent("spoke, 1 m 30 s");

    sessionsApi.fetchAttendanceProposals.mockResolvedValue(NO_PROPOSALS);
    await userEvent.click(within(banner).getByRole("button", { name: "Use these" }));
    expect(sessionsApi.applyAttendanceProposals).toHaveBeenCalledWith("s-13");
    const filled = (await within(who).findByText("Filled in from the recording")).closest(".banner");
    expect(filled).toHaveTextContent("4 there and 1 not. Change anyone below.");
    expect(within(who).getByRole("radiogroup", { name: "Priya Raghunathan" })).toBeInTheDocument();
  });

  it("leaves them, when asked", async () => {
    sessionsApi.fetchAttendanceProposals.mockResolvedValue(PROPOSALS);
    renderReview();
    const who = await section("Who was there");
    await userEvent.click(await within(who).findByRole("button", { name: "Leave it" }));
    expect(sessionsApi.dismissAttendanceProposals).toHaveBeenCalledWith("s-13");
  });

  it("says it could not read the channel, which is not nobody being there (SE-146)", async () => {
    sessionsApi.fetchAttendanceProposals.mockRejectedValue(new Error("offline"));
    renderReview();
    const who = await section("Who was there");
    const banner = (await within(who).findByText("Wayside Table couldn’t read who was in the channel")).closest(".banner");
    expect(banner).toHaveTextContent("That isn’t the same as nobody being there. Try again.");
    // The list is still there, to mark by hand.
    expect(within(who).getByRole("radiogroup", { name: "Marcus" })).toBeInTheDocument();
  });

  it("marks each player There or Not there, from nothing yet (SE-145)", async () => {
    sessionsApi.fetchAttendance.mockResolvedValue(NO_ATTENDANCE);
    renderReview();
    const who = await section("Who was there");
    expect(await within(who).findByText("No attendance yet.")).toBeInTheDocument();
    const priya = within(who).getByRole("radiogroup", { name: "Priya Raghunathan" });
    expect(within(priya).getByRole("radio", { name: "There" })).not.toBeChecked();
    expect(within(priya).getByRole("radio", { name: "Not there" })).not.toBeChecked();
    // The GM ran it, and is not asked.
    expect(within(who).queryByRole("radiogroup", { name: "Dana Whitlock" })).not.toBeInTheDocument();

    sessionsApi.fetchAttendance.mockResolvedValue(
      NO_ATTENDANCE.map((r) => (r.user_id === "u-priya" ? { ...r, attended: true } : r)),
    );
    await userEvent.click(within(priya).getByRole("radio", { name: "There" }));
    expect(sessionsApi.setAttendance).toHaveBeenCalledWith("s-13", "u-priya", true);
    await waitFor(() =>
      expect(
        within(within(who).getByRole("radiogroup", { name: "Priya Raghunathan" })).getByRole("radio", {
          name: "There",
        }),
      ).toBeChecked(),
    );
  });

  it("says who played whom, and offers a choice only to a player with two characters (IS-236 to IS-238)", async () => {
    renderReview();
    const who = await section("Who was there");
    const marcus = await within(who).findByRole("combobox", { name: "Marcus played" });
    expect(within(marcus).getAllByRole("option").map((o) => o.textContent)).toEqual(["Wren Halloway", "Corvin Ash"]);
    const priya = within(who)
      .getAllByRole("listitem")
      .find((li) => li.textContent.includes("Priya Raghunathan"));
    expect(priya).toHaveTextContent("playing Ossian Vale");
    expect(within(who).getAllByRole("combobox")).toHaveLength(1);

    await userEvent.selectOptions(marcus, "c-corvin");
    expect(sessionsApi.pinCharacter).toHaveBeenCalledWith("s-13", "u-marcus", "c-corvin");
  });
});

/* ── Highlights ───────────────────────────────────────────────────────────── */

describe("the highlights", () => {
  it("say which are still drafts, each with Edit and Delete (SE-106, SE-107)", async () => {
    renderReview();
    const hl = await section("Highlights");
    expect(await within(hl).findByText("3 of these are still drafts.")).toBeInTheDocument();
    expect(within(hl).getAllByText("Draft: published when you approve the summary")).toHaveLength(3);
    expect(within(hl).getAllByRole("button", { name: /^Edit “/ })).toHaveLength(3);
    expect(within(hl).getAllByRole("button", { name: /^Delete “/ })).toHaveLength(3);
  });

  it("adds a quote, and will not add one with no line (SE-108)", async () => {
    renderReview();
    const hl = await section("Highlights");
    await userEvent.click(await within(hl).findByRole("button", { name: "Add a highlight" }));
    const form = within(hl).getByRole("form", { name: "A highlight" });
    expect(within(form).getByRole("radio", { name: "A quote" })).toBeChecked();

    await userEvent.click(within(form).getByRole("button", { name: "Add it" }));
    expect(within(form).getByText("Write the line itself.")).toBeInTheDocument();
    expect(highlightsApi.createHighlight).not.toHaveBeenCalled();

    await userEvent.type(within(form).getByRole("combobox", { name: "Who said it" }), "Nix Tallow");
    await userEvent.type(within(form).getByRole("textbox", { name: /When/ }), "1:09");
    await userEvent.type(within(form).getByRole("textbox", { name: "What was said" }), "A filing system.");
    await userEvent.click(within(form).getByRole("button", { name: "Add it" }));
    expect(highlightsApi.createHighlight).toHaveBeenCalledWith("s-13", {
      kind: "quote",
      speaker: "Nix Tallow",
      text: "A filing system.",
      timestamp_ref: "1:09",
    });
    await waitFor(() => expect(within(hl).queryByRole("form")).not.toBeInTheDocument());
  });

  it("edits one in place, with the same fields (SE-109)", async () => {
    renderReview();
    const hl = await section("Highlights");
    await userEvent.click(await within(hl).findByRole("button", { name: /^Edit “The rope was my idea/ }));
    const form = within(hl).getByRole("form", { name: "This highlight" });
    const said = within(form).getByRole("textbox", { name: "What was said" });
    await userEvent.clear(said);
    await userEvent.type(said, "The rope was my idea.");
    await userEvent.click(within(form).getByRole("button", { name: "Save the highlight" }));
    expect(highlightsApi.updateHighlight).toHaveBeenCalledWith("s-13", "h-2", {
      kind: "quote",
      speaker: "Ossian Vale",
      text: "The rope was my idea.",
      timestamp_ref: "00:38:40",
    });
  });

  it("deletes one after saying what it takes away (SE-110)", async () => {
    highlightsApi.fetchSessionHighlights.mockResolvedValue(HIGHLIGHTS);
    renderReview();
    const hl = await section("Highlights");
    await userEvent.click(await within(hl).findByRole("button", { name: /^Delete “The rope was my idea/ }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Delete this highlight?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent(
      "“The rope was my idea. The falling was collaborative.” is taken off this session and off Highlights. The players stop seeing it.",
    );
    await userEvent.click(within(ask).getByRole("button", { name: "Delete highlight" }));
    expect(highlightsApi.deleteHighlight).toHaveBeenCalledWith("s-13", "h-2");
  });

  it("says there are none yet, and offers one (SE-112)", async () => {
    highlightsApi.fetchSessionHighlights.mockResolvedValue([]);
    renderReview();
    const hl = await section("Highlights");
    expect(await within(hl).findByText("No highlights yet.")).toBeInTheDocument();
    expect(within(hl).getByRole("button", { name: "Add a highlight" })).toBeInTheDocument();
  });
});

/* ── Leaving with an unsaved edit (D22) ───────────────────────────────────── */

describe("leaving", () => {
  let confirmSpy;
  beforeEach(() => {
    confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
  });
  afterEach(() => confirmSpy.mockRestore());

  it("asks before an unsaved edit to the summary is left behind", async () => {
    const router = renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Edit it yourself" }));
    await userEvent.type(within(summary).getByRole("textbox", { name: "The summary" }), " More.");

    await userEvent.click(screen.getByRole("link", { name: "Read" }));

    expect(confirmSpy).toHaveBeenCalledWith("Leave without saving? Your changes to the summary are not saved.");
    expect(router.state.location.pathname).toBe("/sessions/s-13/review");
  });

  it("lets an opened but untouched edit go without asking", async () => {
    const router = renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Edit it yourself" }));
    await userEvent.click(screen.getByRole("link", { name: "Read" }));

    expect(confirmSpy).not.toHaveBeenCalled();
    await waitFor(() => expect(router.state.location.pathname).toBe("/sessions/s-13"));
  });

  it("guards a rewording still being typed, with the page's one guard", async () => {
    const router = renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Reword the event at 0:38:12" }));
    await userEvent.type(within(events).getByRole("textbox"), " Twice.");

    await userEvent.click(screen.getByRole("link", { name: "Read" }));

    expect(confirmSpy).toHaveBeenCalledWith("Leave without saving? Your changes to the correction are not saved.");
    expect(router.state.location.pathname).toBe("/sessions/s-13/review");
  });

  it("lets a saved correction go without asking: it is saved already (D31)", async () => {
    const router = renderReview();
    const events = await section("The events it was built from");
    await userEvent.click(await within(events).findByRole("button", { name: "Strike the event at 0:38:12" }));
    await waitFor(() => expect(sessionsApi.savePendingCorrections).toHaveBeenCalled());
    await within(events).findByText("Struck");

    await userEvent.click(screen.getByRole("link", { name: "Read" }));
    expect(confirmSpy).not.toHaveBeenCalled();
    await waitFor(() => expect(router.state.location.pathname).toBe("/sessions/s-13"));
  });
});

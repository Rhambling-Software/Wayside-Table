/**
 * The GM's Review tab, part one (SESS-4; #730): still to do, the recording,
 * the summary — with the one approval (D95), the table's tally (D96), the
 * saved corrections (D31, D104), rewrites and versions (D51) — the leave
 * guard (D22), and the old page's three sections below, filtered.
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
import { ApiError } from "../../api/client.js";
import { RECOMPOSE_POLL_MS } from "./ReviewView.jsx";
import {
  ATTENDANCE,
  DRAFT_HIGHLIGHTS,
  GM_EVENTS,
  LATER,
  MEMBERS,
  NO_PENDING,
  PENDING,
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
  fetchPendingCorrections: vi.fn(),
  discardPendingCorrections: vi.fn(),
  fetchSummaryVersions: vi.fn(),
  putBackSummaryVersion: vi.fn(),
  fetchSummaryRecomposeStatus: vi.fn(),
  recomposeSummary: vi.fn(),
  recomposeFromSaved: vi.fn(),
  fetchSpeakerStats: vi.fn(),
  approveSessionContent: vi.fn(),
  unapproveSessionContent: vi.fn(),
  updateSession: vi.fn(),
  retryAudio: vi.fn(),
  generateLoreProposals: vi.fn(),
  // The page reads it for a cancelled session's notes; Review never does.
  fetchSessionNotes: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({
  fetchShelf: vi.fn(),
  fetchShelfColdOpen: vi.fn(),
  fetchSessionReveals: vi.fn(),
}));
vi.mock("../../api/highlights.js", () => ({ fetchSessionHighlights: vi.fn() }));
vi.mock("../../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(),
  fetchSessionXp: vi.fn(),
  fetchSessionGold: vi.fn(),
}));

/* The old page, for the three sections the next page PR draws. It loads
   itself; here it only has to say what it was asked to draw. */
const legacy = vi.hoisted(() => ({ props: null }));
vi.mock("../SessionDetail.jsx", () => ({
  default: (props) => {
    legacy.props = props;
    return <div>The old page’s {props.only?.join(", ")}</div>;
  },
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

beforeAll(async () => {
  // Warm the lazily-loaded old page, so a test waits for data, not a chunk.
  await import("../SessionDetail.jsx");
});

function renderReview(path = "/sessions/s-13/review") {
  const router = createMemoryRouter(
    [
      { path: "/sessions/:id", element: <SessionPage /> },
      { path: "/sessions/:id/review", element: <SessionPage tab="review" /> },
      { path: "/campaigns/:id/wiki/proposals", element: <div>The wiki suggestions</div> },
      { path: "/sessions/:id/shelf", element: <div>The shelf</div> },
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
  legacy.props = null;
  withSession();
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  sessionsApi.fetchAttendance.mockResolvedValue(ATTENDANCE);
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "run-2", created_at: null, events: GM_EVENTS });
  sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
  sessionsApi.fetchSummaryVersions.mockResolvedValue(VERSIONS);
  sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: null, stale: false });
  sessionsApi.fetchSpeakerStats.mockResolvedValue(SPEAKERS);
  sessionsApi.approveSessionContent.mockResolvedValue({ detail: "Session content approved." });
  sessionsApi.unapproveSessionContent.mockResolvedValue({ detail: "Session content approval withdrawn." });
  sessionsApi.updateSession.mockResolvedValue(reviewSession());
  sessionsApi.retryAudio.mockResolvedValue({});
  sessionsApi.generateLoreProposals.mockResolvedValue({});
  sessionsApi.discardPendingCorrections.mockResolvedValue(undefined);
  sessionsApi.recomposeSummary.mockResolvedValue({ status: "pending" });
  sessionsApi.recomposeFromSaved.mockResolvedValue({ status: "pending" });
  sessionsApi.putBackSummaryVersion.mockResolvedValue({ changed: true });
  shelfApi.fetchShelf.mockResolvedValue(SHELF);
  highlightsApi.fetchSessionHighlights.mockResolvedValue(DRAFT_HIGHLIGHTS);
});

afterEach(() => {
  vi.useRealTimers();
});

/* ── The page ─────────────────────────────────────────────────────────────── */

describe("the Review tab", () => {
  it("draws still to do, the recording and the summary, and hands the rest to the old page", async () => {
    renderReview();
    expect(await section("Still to do")).toBeInTheDocument();
    expect(await section("The recording")).toBeInTheDocument();
    expect(await section("The summary")).toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Review" })).toHaveAttribute("aria-current", "page");
    // Only the events, who was there and the highlights, until the next page PR.
    expect(await screen.findByText("The old page’s events, who, highlights")).toBeInTheDocument();
    expect(legacy.props.only).toEqual(["events", "who", "highlights"]);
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
    expect(within(row("Suggested wiki updates")).getByRole("link", { name: /Review them/ })).toHaveAttribute(
      "href",
      "/campaigns/c-1/wiki/proposals",
    );
    expect(row("Campaign storyline")).toHaveTextContent("Updated September 8");
    expect(row("Next-session titles")).toHaveTextContent("Queued");
    expect(row("Recap email")).toHaveTextContent("To four people, September 8");
    expect(row("Recap email")).toHaveTextContent("Sent");
    // No journal row (D47, D98).
    expect(within(todo).queryByText(/journal/i)).not.toBeInTheDocument();
  });

  it("points at the cards the night left on the shelf", async () => {
    renderReview();
    const todo = await section("Still to do");
    expect(await within(todo).findByText(/Six cards from this session are still on the shelf\./)).toBeInTheDocument();
    expect(within(todo).getByRole("link", { name: /Sweep the shelf/ })).toHaveAttribute(
      "href",
      "/sessions/s-13/shelf",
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

    expect(await within(todo).findByText("Wiki updates were not looked for")).toBeInTheDocument();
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
    expect(within(rec).getByRole("button", { name: "Approve…" })).toBeInTheDocument();
    const summary = await section("The summary");
    expect(within(summary).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();
  });

  it("asks once, naming every consequence in the session's own numbers", async () => {
    renderReview();
    const rec = await section("The recording");
    await waitFor(() => expect(highlightsApi.fetchSessionHighlights).toHaveBeenCalled());
    await userEvent.click(within(rec).getByRole("button", { name: "Approve…" }));

    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Approve this session?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent(
      "The audio moves to the bin; it can be restored for seven days, then it is deleted for good. The transcript and the summary stay.",
    );
    expect(ask).toHaveTextContent(
      "The summary is posted to Discord and its three highlights are published to the players.",
    );
    expect(ask).toHaveTextContent("Players are no longer asked whether it looks right.");

    withSession({ content_approved_at: "2026-09-10T17:00:00Z", content_approved_by_id: "u-dana", audio_processing_status: "trashed" });
    await userEvent.click(within(ask).getByRole("button", { name: "Approve and post" }));

    expect(sessionsApi.approveSessionContent).toHaveBeenCalledTimes(1);
    expect(sessionsApi.approveSessionContent).toHaveBeenCalledWith("s-13");
    const summary = await section("The summary");
    expect(await within(summary).findByRole("button", { name: "Withdraw approval" })).toBeInTheDocument();
    // The old sections are told to read again: the highlights were published.
    await waitFor(() => expect(legacy.props.refreshKey).toBeGreaterThan(0));
  });

  it("says an approval that did not go through where it was asked, with nothing moved (SE-050)", async () => {
    sessionsApi.approveSessionContent.mockRejectedValue(new Error("offline"));
    renderReview();
    const rec = await section("The recording");
    await userEvent.click(within(rec).getByRole("button", { name: "Approve…" }));
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Approve and post" }));

    expect(await within(rec).findByText("The approval did not go through")).toBeInTheDocument();
    expect(
      within(rec).getByText("The transcript is still waiting for you, and nothing was moved to the bin."),
    ).toBeInTheDocument();

    sessionsApi.approveSessionContent.mockResolvedValue({});
    await userEvent.click(within(rec).getByRole("button", { name: "Try again" }));
    expect(sessionsApi.approveSessionContent).toHaveBeenCalledTimes(2);
  });

  it("offers Try again for a recording that could not be transcribed", async () => {
    withSession({ audio_processing_status: "failed", audio_processing_error: "Whisper endpoint unreachable", summary: null });
    renderReview();
    const rec = await section("The recording");
    expect(within(rec).getByText("Could not be transcribed")).toBeInTheDocument();
    expect(within(rec).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();

    await userEvent.click(within(rec).getByRole("button", { name: "Try again" }));
    expect(sessionsApi.retryAudio).toHaveBeenCalledWith("s-13");
  });

  it("folds who the recording heard, and says which voice looks thin (API-025)", async () => {
    renderReview();
    const rec = await section("The recording");
    const fold = (await within(rec).findByText("Who the recording heard")).closest("details");
    expect(fold).toHaveTextContent("6 voices · one looks thin");
    const table = within(fold).getByRole("table");
    const ines = within(table).getByRole("rowheader", { name: "Ines she/her" }).closest("tr");
    expect(ines).toHaveTextContent("41 m");
    expect(ines).toHaveTextContent(
      "12 far fewer than their talking suggests — their track may not have transcribed well",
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

/* ── The summary ──────────────────────────────────────────────────────────── */

describe("the summary", () => {
  it("holds the one Approve once approving would not bin the audio, and says a failure there", async () => {
    withSession({ audio_processing_status: "trashed", audio_permanent_deletion_at: "2026-09-15T05:00:00Z" });
    sessionsApi.approveSessionContent.mockRejectedValue(new Error("offline"));
    renderReview();
    const summary = await section("The summary");
    const rec = await section("The recording");
    expect(within(rec).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();

    await userEvent.click(within(summary).getByRole("button", { name: "Approve…" }));
    const ask = await dialog();
    expect(ask).not.toHaveTextContent("The audio moves to the bin");
    await userEvent.click(within(ask).getByRole("button", { name: "Approve and post" }));

    expect(await within(summary).findByText("The approval did not go through")).toBeInTheDocument();
    expect(
      within(summary).getByText("The summary is still waiting for you, and nothing was posted or published."),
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
    await userEvent.click(within(ask).getByRole("button", { name: "Withdraw" }));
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
    await userEvent.click(within(summary).getByRole("button", { name: "Save" }));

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
    expect(within(summary).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();
    const rec = await section("The recording");
    expect(within(rec).queryByRole("button", { name: "Approve…" })).not.toBeInTheDocument();
  });

  it("rewrites from the events, and says where the rewrite is until it is done", async () => {
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Rewrite from the events" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Rewrite the summary from the events?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("It is written again from the same events. The summary you have now is kept in Versions.");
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
    expect(within(summary).getByRole("button", { name: "Rewrite from the events" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "done", stale: false, run_id: "run-3" });
    const reads = sessionsApi.fetchSummaryVersions.mock.calls.length;
    await tick();
    expect(await within(summary).findByText("Rewritten from the events")).toBeInTheDocument();
    expect(within(summary).getByText("The version before is in Versions, and can be put back.")).toBeInTheDocument();
    await waitFor(() => expect(sessionsApi.fetchSummaryVersions.mock.calls.length).toBeGreaterThan(reads));
  });

  it("says the Discord post stays as it is when rewriting an approved summary", async () => {
    withSession({ content_approved_at: "2026-09-09T14:00:00Z", audio_processing_status: "trashed" });
    renderReview();
    const summary = await section("The summary");
    await userEvent.click(within(summary).getByRole("button", { name: "Rewrite from the events" }));
    expect(await dialog()).toHaveTextContent(
      "It is already approved and posted: the Discord post will not change unless you withdraw approval and approve again.",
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
    expect(within(summary).getByText("The summary has not changed. It can be started again.")).toBeInTheDocument();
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
        "The model answered with an error: the session was too long for it in one piece. The summary was not changed.",
      ),
    ).toBeInTheDocument();
    expect(within(summary).getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

/* ── Versions (D51) ───────────────────────────────────────────────────────── */

describe("versions", () => {
  it("lists every one by what made it, and puts one back after asking", async () => {
    renderReview();
    const summary = await section("The summary");
    const fold = (await within(summary).findByText("Versions")).closest("details");
    expect(fold).toHaveTextContent("3 · any can be put back");
    const rows = within(fold).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Rewritten after two corrections");
    expect(rows[0]).toHaveTextContent("Showing");
    expect(rows[1]).toHaveTextContent("Your edit");
    expect(rows[2]).toHaveTextContent("From the recording");

    await userEvent.click(within(rows[1]).getByRole("button", { name: "Put this one back" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Put back your edit from Wednesday?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("It replaces the summary you have now, which stays in Versions.");
    await userEvent.click(within(ask).getByRole("button", { name: "Put it back" }));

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
    await userEvent.click(within(fold).getAllByRole("button", { name: "Put this one back" })[0]);
    const reads = sessionsApi.fetchSession.mock.calls.length;
    await userEvent.click(within(await dialog()).getByRole("button", { name: "Put it back" }));

    expect(await within(await dialog()).findByText("It was not put back")).toBeInTheDocument();
    await waitFor(() => expect(sessionsApi.fetchSession.mock.calls.length).toBeGreaterThan(reads));
  });
});

/* ── Saved corrections (D31, D104) ────────────────────────────────────────── */

describe("the saved corrections", () => {
  it("say how many are waiting and when they were made, at the top", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("Three changes waiting to be applied")).closest(".banner");
    expect(banner).toHaveTextContent("Made this morning. Nothing changes in the summary until you rewrite it.");
    expect(within(banner).getByRole("button", { name: "Rewrite the summary" })).toBeInTheDocument();
    expect(within(banner).getByRole("button", { name: "Discard the three" })).toBeInTheDocument();
  });

  it("are applied by a rewrite, and say so when it is done", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("Three changes waiting to be applied")).closest(".banner");
    await userEvent.click(within(banner).getByRole("button", { name: "Rewrite the summary" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Rewrite the summary from the corrected events?" })).toBeInTheDocument();
    expect(ask).toHaveTextContent("Your three changes are applied. The summary you have now is kept in Versions.");

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "pending", stale: false, requested_at: "2026-09-10T16:59:00Z" });
    await userEvent.click(within(ask).getByRole("button", { name: "Rewrite it" }));
    expect(sessionsApi.recomposeFromSaved).toHaveBeenCalledWith("s-13", "run-2");
    expect(sessionsApi.recomposeSummary).not.toHaveBeenCalled();

    sessionsApi.fetchSummaryRecomposeStatus.mockResolvedValue({ status: "done", stale: false });
    sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
    await tick();
    const applied = (await screen.findByText("Three changes applied")).closest(".banner");
    expect(applied).toHaveTextContent("The summary was rewritten from them just now. The version before is in Versions.");
    const summary = await section("The summary");
    expect(within(summary).getByText("Rewritten from the corrected events")).toBeInTheDocument();
  });

  it("are discarded after asking", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue(PENDING);
    renderReview();
    const banner = (await screen.findByText("Three changes waiting to be applied")).closest(".banner");
    await userEvent.click(within(banner).getByRole("button", { name: "Discard the three" }));
    const ask = await dialog();
    expect(within(ask).getByRole("heading", { name: "Discard the three changes?" })).toBeInTheDocument();

    sessionsApi.fetchPendingCorrections.mockResolvedValue(NO_PENDING);
    await userEvent.click(within(ask).getByRole("button", { name: "Discard them" }));
    expect(sessionsApi.discardPendingCorrections).toHaveBeenCalledWith("s-13");
    await waitFor(() =>
      expect(screen.queryByText("Three changes waiting to be applied")).not.toBeInTheDocument(),
    );
  });

  it("made against an older summary can only be discarded", async () => {
    sessionsApi.fetchPendingCorrections.mockResolvedValue({ ...PENDING, stale: true });
    renderReview();
    const banner = (await screen.findByText("Three changes were made to an older summary")).closest(".banner");
    expect(banner).toHaveTextContent("The summary was written again since, so they can no longer be applied.");
    expect(within(banner).queryByRole("button", { name: "Rewrite the summary" })).not.toBeInTheDocument();
    expect(within(banner).getByRole("button", { name: "Discard the three" })).toBeInTheDocument();
  });

  it("are no banner at all when there are none", async () => {
    renderReview();
    await section("Still to do");
    await waitFor(() => expect(sessionsApi.fetchPendingCorrections).toHaveBeenCalled());
    expect(screen.queryByText(/waiting to be applied/)).not.toBeInTheDocument();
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

  it("guards what the old events section holds too, with the page's one guard", async () => {
    const router = renderReview();
    await screen.findByText("The old page’s events, who, highlights");
    act(() => legacy.props.onUnsaved("the corrections"));

    await userEvent.click(screen.getByRole("link", { name: "Read" }));

    expect(confirmSpy).toHaveBeenCalledWith("Leave without saving? Your changes to the corrections are not saved.");
    expect(router.state.location.pathname).toBe("/sessions/s-13/review");
  });
});

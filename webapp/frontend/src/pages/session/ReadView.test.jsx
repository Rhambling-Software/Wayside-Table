/**
 * After the session: what everybody reads (SESS-3, the Read tab; #730).
 *
 * The head and its lead, the GM's tabs and a player's none (D27), is it ready
 * (the nine states are `read.test.js`'s; here, that the page draws them and
 * what goes with each), the summary, the parts note, "Does this look
 * right?" (D96), the event log's filters and "… and N more", what was shown,
 * highlights (and their absence for a player with none approved, SE-113),
 * Loot & XP, who was there (attendance, not RSVPs), the notes, and what is
 * not here any more (the checklist, D28; the calendar, SE-147).
 *
 * The fiction is the prototype's (`testData.js`): Session 13, "The Drowned
 * Halls". The reader is in Chicago, which is the table's zone too. "Now" is
 * Thursday noon, three days after it was played — only `Date` is faked, never
 * the timers (#803).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as shelfApi from "../../api/shelf.js";
import * as highlightsApi from "../../api/highlights.js";
import * as lootApi from "../../api/loot.js";
import { ApiError } from "../../api/client.js";
import { FIRST } from "./EventLog.jsx";
import { PARTS_BODY, PARTS_TITLE, TRUNCATED_WARNING } from "./ReadView.jsx";
import { HOSTILE, expectInert } from "../../wiki/inert.js";
import {
  ATTENDANCE,
  EVENTS,
  GM_EVENTS,
  GOLD,
  HIGHLIGHTS,
  LATER,
  LOOT,
  MEMBERS,
  NOTES,
  NO_ATTENDANCE,
  REVEALS,
  XP,
  playedSession,
} from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  fetchAttendance: vi.fn(),
  fetchSessionEventLog: vi.fn(),
  fetchSessionPlay: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  setMyTranscriptFeedback: vi.fn(),
  clearMyTranscriptFeedback: vi.fn(),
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
}));
vi.mock("../../api/loot.js", () => ({
  fetchSessionLoot: vi.fn(),
  fetchSessionXp: vi.fn(),
  fetchSessionGold: vi.fn(),
}));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s-13"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
        <Route path="/sessions/:id/review" element={<SessionPage tab="review" />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = (o = {}) => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(playedSession({ my_role: "gm", ...o }));
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "run-1", created_at: null, events: GM_EVENTS });
};
const withSession = (o) => sessionsApi.fetchSession.mockResolvedValue(playedSession(o));

const section = async (name) =>
  (await screen.findByRole("heading", { level: 2, name })).closest("section");

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(LATER);
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(playedSession());
  sessionsApi.fetchAttendance.mockResolvedValue(ATTENDANCE);
  sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: "run-1", created_at: null, events: EVENTS });
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  shelfApi.fetchSessionReveals.mockResolvedValue(REVEALS);
  shelfApi.fetchShelf.mockResolvedValue([]);
  highlightsApi.fetchSessionHighlights.mockResolvedValue(HIGHLIGHTS);
  lootApi.fetchSessionLoot.mockResolvedValue(LOOT);
  lootApi.fetchSessionXp.mockResolvedValue(XP);
  lootApi.fetchSessionGold.mockResolvedValue(GOLD);
});

afterEach(() => {
  vi.useRealTimers();
});

/* ── The head, and the tabs ───────────────────────────────────────────────── */

describe("the head", () => {
  it("names it, says it was played, and leads with when, how long and who was there", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { level: 1, name: "The Drowned Halls" })).toBeInTheDocument();
    expect(screen.getByText("Session 13")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("Played");
    expect(
      await screen.findByText("Mon, Sep 7, 8:00 PM CDT · ran 3h 42m · four of five there."),
    ).toBeInTheDocument();
  });

  it("gives a player Read and Talk, and no Review (D27, IS-202)", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "The Drowned Halls" });
    expect(screen.queryByRole("link", { name: /^Review/ })).not.toBeInTheDocument();
    const tabs = screen.getByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Read the recap" })).toHaveAttribute("aria-current", "page");
    expect(within(tabs).getByRole("link", { name: /^Talk/ })).toHaveAttribute("href", "/sessions/s-13/talk");
  });

  it("gives the GM Read and Review, with what is still to do on Review", async () => {
    asGm({ content_approved_at: null, post_session_tasks: { recap_email: { status: "failed", error: "SMTP" } } });
    renderPage();
    const tabs = await screen.findByRole("navigation", { name: "This session" });
    expect(within(tabs).getByRole("link", { name: "Read the recap" })).toHaveAttribute("aria-current", "page");
    const review = within(tabs).getByRole("link", { name: /^Review/ });
    expect(review).toHaveAttribute("href", "/sessions/s-13/review");
    expect(review).toHaveAccessibleName("Review 2 to do");
    expect(review).not.toHaveAttribute("aria-current");
  });

  it("gives the GM the way back to the table, and to its sweep while the shelf has cards (IS-476)", async () => {
    asGm();
    shelfApi.fetchShelf.mockResolvedValue([{ id: "k1" }, { id: "k2" }]);
    renderPage();
    expect(await screen.findByText(/Two cards from this session are still on the shelf\./)).toBeInTheDocument();
    expect(shelfApi.fetchShelf).toHaveBeenCalledWith("s-13");
    expect(screen.getByRole("link", { name: /^Sweep the shelf/ })).toHaveAttribute(
      "href",
      "/sessions/s-13/table?sweep=1",
    );
    expect(screen.getByRole("link", { name: /^Open the table/ })).toHaveAttribute("href", "/sessions/s-13/table");
  });

  it("keeps Open the table, and offers no sweep, once nothing is left on the shelf", async () => {
    asGm();
    renderPage();
    expect(await screen.findByRole("link", { name: /^Open the table/ })).toHaveAttribute(
      "href",
      "/sessions/s-13/table",
    );
    await waitFor(() => expect(shelfApi.fetchShelf).toHaveBeenCalled());
    expect(screen.queryByRole("link", { name: /Sweep the shelf/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/still on the shelf/)).not.toBeInTheDocument();
  });

  it("gives a player neither: the shelf is the GM's, and is not asked for", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "The Drowned Halls" });
    expect(screen.queryByRole("link", { name: /Open the table/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Sweep the shelf/ })).not.toBeInTheDocument();
    expect(shelfApi.fetchShelf).not.toHaveBeenCalled();
  });

  it("offers no calendar for a session already played (SE-147)", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "The Drowned Halls" });
    expect(screen.queryByRole("button", { name: /Add to your calendar/ })).not.toBeInTheDocument();
  });
});

/* ── What happened ────────────────────────────────────────────────────────── */

describe("what happened", () => {
  it("says it is ready, then the summary, paragraph by paragraph", async () => {
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Ready")).toBeInTheDocument();
    expect(within(what).getByText("Approved by Dana on September 8.")).toBeInTheDocument();
    expect(
      within(what).getByText("The party woke to find the marked passage flooded and the chalk arrows gone."),
    ).toBeInTheDocument();
    expect(within(what).getByText(/Under a stone at the tideline/)).toBeInTheDocument();
  });

  it("reads wiki links in the summary as their words, never as [[ ]] (#1135)", async () => {
    withSession({
      summary:
        "The stair under [[The sea wall|the sea wall]] ended at the gate the [[The Tidewatch Ledger|ledger]] calls the first.",
    });
    renderPage();
    const what = await section("What happened");
    expect(
      await within(what).findByText(
        "The stair under the sea wall ended at the gate the ledger calls the first.",
      ),
    ).toBeInTheDocument();
    expect(what).not.toHaveTextContent("[[");
  });

  it("draws a link the server resolved for this reader, and bare words for the rest (D296)", async () => {
    withSession({
      summary: "Under [[The sea wall|the sea wall]] by [[The Hidden Place|a place]].",
      summary_links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
    });
    renderPage();
    const what = await section("What happened");
    const wall = await within(what).findByRole("link", { name: "the sea wall" });
    expect(wall).toHaveAttribute("href", "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11");
    expect(within(what).queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
    expect(what).toHaveTextContent("by a place.");
    expect(what).not.toHaveTextContent("[[");
  });

  it("draws nothing a member typed in a summary as an image or a link (D296)", async () => {
    withSession({ summary: HOSTILE, summary_links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }] });
    renderPage();
    const what = await section("What happened");
    await within(what).findByRole("link", { name: "the wall" });
    expectInert(what);
  });

  it("carries #recording for the old address and the shelf's link (SH-007)", async () => {
    renderPage();
    const what = await section("What happened");
    expect(what.querySelector("#recording")).toHaveTextContent("Ready");
  });

  it("says “No summary yet.” while it is still being worked on, with how long so far", async () => {
    withSession({
      audio_processing_status: "processing",
      audio_processing_started_at: "2026-09-10T16:54:00Z",
      content_approved_at: null,
    });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Still working")).toBeInTheDocument();
    expect(within(what).getByRole("status")).toHaveTextContent("Transcribing and summarizing");
    expect(within(what).getByText(/usually takes two to five minutes/)).toBeInTheDocument();
    expect(within(what).getByText("You can leave this page.")).toBeInTheDocument();
    expect(within(what).getByText("No summary yet.")).toBeInTheDocument();
    expect(within(what).queryByText(/marked passage flooded/)).not.toBeInTheDocument();
  });

  it("says where it is in the queue while it waits its turn", async () => {
    withSession({
      audio_processing_status: "processing",
      processing_wait: { kind: "asr", position: 3, estimated_seconds: 1500 },
      content_approved_at: null,
    });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Waiting its turn")).toBeInTheDocument();
    expect(
      within(what).getByText(
        "Queued behind two other sessions — about 25 minutes. Nothing is stuck; there is no need to try again.",
      ),
    ).toBeInTheDocument();
    expect(within(what).getByText("No summary yet.")).toBeInTheDocument();
  });

  it("tells a player why it could not be transcribed, and who can try again", async () => {
    withSession({
      audio_processing_status: "failed",
      audio_processing_error: "The transcriber refused four of Ade’s spans",
      summary: null,
      content_approved_at: null,
    });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Quest Board couldn’t transcribe the recording")).toBeInTheDocument();
    expect(
      within(what).getByText("The transcriber refused four of Ade’s spans. Dana can try again."),
    ).toBeInTheDocument();
  });

  it("says a deleted recording is gone for good, and what stays", async () => {
    withSession({
      audio_processing_status: "approved",
      audio_deleted_at: "2026-06-12T15:00:00Z",
      audio_retention_days: 90,
    });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Recording deleted")).toBeInTheDocument();
    expect(
      within(what).getByText(
        "Deleted on June 12, after the 90 days this campaign keeps recordings. The transcript and summary stay.",
      ),
    ).toBeInTheDocument();
  });

  it("tells the GM it is ready to look over, in words that say players read it now (L2)", async () => {
    asGm({ content_approved_at: null, content_approved_by_id: null });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText("Ready for you to look over")).toBeInTheDocument();
    expect(within(what).getByText(/Players can read it now; approving posts it to Discord/)).toBeInTheDocument();
    expect(within(what).queryByText(/once it is approved/)).not.toBeInTheDocument();
  });

  it("says, quietly and for everyone, when it was summarised in parts", async () => {
    withSession({ summary_note: { truncated: false, parts: 4 } });
    renderPage();
    const what = await section("What happened");
    const note = within(what).getByText(PARTS_TITLE).closest(".banner");
    expect(note).toHaveTextContent(PARTS_BODY);
    expect(note).toHaveAttribute("role", "status");
    expect(note.querySelector("svg, .icon")).toBeNull();
  });

  it("says it the same way for an older run with no window count", async () => {
    withSession({ summary_note: { truncated: false, parts: null } });
    renderPage();
    const what = await section("What happened");
    expect(within(what).getByText(PARTS_TITLE)).toBeInTheDocument();
  });

  it("warns plainly when the start of the transcript was cut off", async () => {
    withSession({ summary_note: { truncated: true, parts: 4 } });
    renderPage();
    const what = await section("What happened");
    const note = within(what).getByText(TRUNCATED_WARNING).closest(".banner");
    expect(note).toHaveClass("banner--warn");
    expect(note).toHaveAttribute("role", "alert");
    expect(within(what).queryByText(PARTS_TITLE)).not.toBeInTheDocument();
  });

  it("says nothing about the summary's setup when nothing applied", async () => {
    withSession({ summary_note: null });
    renderPage();
    const what = await section("What happened");
    expect(within(what).queryByText(PARTS_TITLE)).not.toBeInTheDocument();
    expect(within(what).queryByText(TRUNCATED_WARNING)).not.toBeInTheDocument();
    expect(within(what).queryByText(/limited setup/)).not.toBeInTheDocument();
  });

  it("says, for everyone, what was erased from it — naming nobody (#118)", async () => {
    withSession({
      erasure_notes: [
        {
          note: "Contributions from a former member were removed on 2026-09-02",
          erased_at: "2026-09-02T12:00:00Z",
        },
      ],
    });
    renderPage();
    const what = await section("What happened");
    const note = within(what).getByText("Some of this session was erased").closest(".banner");
    expect(note).toHaveTextContent("Contributions from a former member were removed on 2026-09-02.");
  });

  it("says nothing about erasure when nothing was erased", async () => {
    renderPage();
    const what = await section("What happened");
    expect(within(what).queryByText("Some of this session was erased")).not.toBeInTheDocument();
  });
});

/* ── Does this look right? (D96) ──────────────────────────────────────────── */

describe("does this look right?", () => {
  const unapproved = { content_approved_at: null, content_approved_by_id: null };

  it("asks a player while the GM has not approved it, and saves their answer", async () => {
    withSession(unapproved);
    sessionsApi.setMyTranscriptFeedback.mockResolvedValue({ rating: "accurate" });
    renderPage();
    const group = await screen.findByRole("group", { name: "Does this look right?" });
    await userEvent.click(within(group).getByRole("button", { name: "Accurate" }));
    expect(sessionsApi.setMyTranscriptFeedback).toHaveBeenCalledWith("s-13", "accurate");
    await waitFor(() =>
      expect(within(group).getByRole("button", { name: "Accurate" })).toHaveAttribute("aria-pressed", "true"),
    );
    expect(await screen.findByText(/Noted\. Dana sees it before approving\./)).toBeInTheDocument();
  });

  it("shows the answer already given, and takes it back when it is pressed again", async () => {
    withSession({ ...unapproved, my_feedback: "issues" });
    sessionsApi.clearMyTranscriptFeedback.mockResolvedValue(null);
    renderPage();
    const group = await screen.findByRole("group", { name: "Does this look right?" });
    const issues = within(group).getByRole("button", { name: "Some issues" });
    expect(issues).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(issues);
    expect(sessionsApi.clearMyTranscriptFeedback).toHaveBeenCalledWith("s-13");
    await waitFor(() => expect(issues).toHaveAttribute("aria-pressed", "false"));
  });

  it("says when an answer did not save, keeps the old one, and tries again", async () => {
    withSession({ ...unapproved, my_feedback: "accurate" });
    sessionsApi.setMyTranscriptFeedback
      .mockRejectedValueOnce(new ApiError("Server error", 500))
      .mockResolvedValueOnce({ rating: "wrong" });
    renderPage();
    const group = await screen.findByRole("group", { name: "Does this look right?" });
    await userEvent.click(within(group).getByRole("button", { name: "Wrong" }));
    const failed = await screen.findByText("Quest Board couldn’t save your answer");
    expect(failed.closest(".banner")).toHaveTextContent("It still says what it said before.");
    expect(within(group).getByRole("button", { name: "Accurate" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(within(failed.closest(".banner")).getByRole("button", { name: "Try again" }));
    await waitFor(() =>
      expect(within(group).getByRole("button", { name: "Wrong" })).toHaveAttribute("aria-pressed", "true"),
    );
  });

  it("reads the page again when the GM approved it meanwhile, which closes the question", async () => {
    withSession(unapproved);
    sessionsApi.setMyTranscriptFeedback.mockRejectedValue(
      new ApiError("The GM has already approved this summary.", 409),
    );
    renderPage();
    const group = await screen.findByRole("group", { name: "Does this look right?" });
    withSession({});
    await userEvent.click(within(group).getByRole("button", { name: "Wrong" }));
    await waitFor(() =>
      expect(screen.queryByRole("group", { name: "Does this look right?" })).not.toBeInTheDocument(),
    );
    expect(screen.queryByText("Quest Board couldn’t save your answer")).not.toBeInTheDocument();
  });

  it("is gone once the summary is approved", async () => {
    renderPage();
    await section("What happened");
    expect(screen.queryByText("Does this look right?")).not.toBeInTheDocument();
  });

  it("is not asked of the GM, who approves instead", async () => {
    asGm(unapproved);
    renderPage();
    await section("What happened");
    expect(screen.queryByText("Does this look right?")).not.toBeInTheDocument();
  });
});

/* ── Everything that happened ─────────────────────────────────────────────── */

describe("everything that happened", () => {
  const openLog = async () => {
    const what = await section("What happened");
    const summary = await within(what).findByText("Everything that happened");
    await userEvent.click(summary);
    return summary.closest("details");
  };

  it("counts the moments, leaving the table's own business out", async () => {
    renderPage();
    const log = await openLog();
    expect(log).toHaveTextContent("12 moments, in order, as the recording heard them");
    expect(log).not.toHaveTextContent("Moved the tokens onto the stair.");
  });

  it("lists time · who · what · kind, with a moment nobody could be attached to as Unclear", async () => {
    renderPage();
    const log = await openLog();
    const rows = within(log).getAllByRole("listitem");
    expect(rows[1]).toHaveTextContent("0:11Dana · The tide had turned overnight");
    expect(rows[1]).toHaveTextContent("Reveal");
    expect(within(rows[5]).getByText("Unclear")).toHaveClass("faint");
  });

  it("shows the first ten, then “… and N more”, and the rest when asked", async () => {
    renderPage();
    const log = await openLog();
    expect(within(log).getByText(/… and 2 more/)).toBeInTheDocument();
    expect(within(log).queryByText(/Would not say where she had been/)).not.toBeInTheDocument();
    await userEvent.click(within(log).getByRole("button", { name: "Show them" }));
    expect(within(log).getByText(/Would not say where she had been/)).toBeInTheDocument();
    expect(within(log).queryByText(/… and \d+ more/)).not.toBeInTheDocument();
    // Focus goes to the first row it brought, not to the top of the page.
    expect(document.activeElement).toBe(within(log).getAllByRole("listitem")[FIRST]);
  });

  it("filters to the reveals, and to the decisions", async () => {
    renderPage();
    const log = await openLog();
    const filters = within(log).getByRole("group", { name: "Show" });
    await userEvent.click(within(filters).getByRole("button", { name: "Reveals" }));
    expect(within(filters).getByRole("button", { name: "Reveals" })).toHaveAttribute("aria-pressed", "true");
    expect(within(filters).getByRole("button", { name: "All" })).toHaveAttribute("aria-pressed", "false");
    expect(within(log).getAllByRole("listitem")).toHaveLength(4);
    expect(within(log).queryByText(/Agreed nobody would enter the water/)).not.toBeInTheDocument();

    await userEvent.click(within(filters).getByRole("button", { name: "Decisions" }));
    const rows = within(log).getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Agreed nobody would enter the water.");
  });

  it("shows the GM what they struck, and that only they see it", async () => {
    asGm();
    renderPage();
    const log = await openLog();
    await userEvent.click(within(log).getByRole("button", { name: "Show them" }));
    const struck = within(log).getByText(/Would not say where she had been/).closest("li");
    expect(struck).toHaveTextContent("struck by you · only you see it");
    // A struck event is not one of the session's moments.
    expect(log).toHaveTextContent("11 moments");
  });

  it("is not there at all when nothing was recorded as events", async () => {
    sessionsApi.fetchSessionEventLog.mockResolvedValue({ run_id: null, created_at: null, events: [] });
    renderPage();
    await section("What happened");
    await waitFor(() => expect(sessionsApi.fetchSessionEventLog).toHaveBeenCalled());
    // Settled: the highlights, read after the log was asked for, have arrived.
    await within(await section("Highlights")).findByText(/The rope was my idea/);
    expect(screen.queryByText("Everything that happened")).not.toBeInTheDocument();
  });
});

/* ── Shown at the table, highlights, loot ─────────────────────────────────── */

describe("shown at the table", () => {
  it("lists what was shown, in order, at its time in the reader's zone", async () => {
    renderPage();
    const shown = await section("Shown at the table");
    const rows = within(shown).getAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("The ledger's coastal map");
    expect(rows[0]).toHaveTextContent("Shown to everyone at 9:41 PM CDT");
    expect(rows[1]).toHaveTextContent("The Tidewatch wren-and-key");
  });

  it("opens what the table was shown", async () => {
    renderPage();
    const shown = await section("Shown at the table");
    await userEvent.click(within(shown).getByRole("button", { name: "Open The ledger's coastal map" }));
    const dialog = await screen.findByRole("dialog", { name: "The ledger's coastal map" });
    expect(dialog).toHaveTextContent("A dozen unmarked landings along the coast.");
  });

  it("is not there when nothing was shown", async () => {
    shelfApi.fetchSessionReveals.mockResolvedValue([]);
    renderPage();
    // Settled: the loot, read beside the reveals, has arrived.
    await section("Loot & XP");
    expect(screen.queryByRole("heading", { level: 2, name: "Shown at the table" })).not.toBeInTheDocument();
  });
});

describe("highlights", () => {
  it("gives a quote its speaker, and a moment its time", async () => {
    renderPage();
    const hl = await section("Highlights");
    expect(within(hl).getByText(/The rope was my idea/).closest("blockquote")).toHaveTextContent(
      "— Ossian Vale",
    );
    expect(within(hl).getByText(/The whole table went quiet/)).toHaveTextContent("at 2:41");
  });

  it("says it is loading, and when they wouldn’t load, that the rest is fine", async () => {
    let fail;
    highlightsApi.fetchSessionHighlights.mockReturnValueOnce(
      new Promise((_, reject) => {
        fail = reject;
      }),
    );
    renderPage();
    const hl = await section("Highlights");
    expect(within(hl).getByText("Loading highlights…")).toBeInTheDocument();
    fail(new ApiError("Server error", 500));
    const banner = (await within(hl).findByText("Quest Board couldn’t load the highlights")).closest(".banner");
    expect(banner).toHaveTextContent("The rest of the page is fine.");
    await userEvent.click(within(banner).getByRole("button", { name: "Try again" }));
    expect(await within(hl).findByText(/The rope was my idea/)).toBeInTheDocument();
  });

  it("is not there, nor in the Contents, for a player with nothing approved (SE-113)", async () => {
    highlightsApi.fetchSessionHighlights.mockResolvedValue([]);
    renderPage();
    // Settled: what was shown, read beside the highlights, has arrived.
    await section("Shown at the table");
    await waitFor(() =>
      expect(screen.queryByRole("heading", { level: 2, name: "Highlights" })).not.toBeInTheDocument(),
    );
    expect(screen.queryByText("Loading highlights…")).not.toBeInTheDocument();
  });

  it("marks a GM's draft as one that publishes on approval", async () => {
    asGm({ content_approved_at: null });
    highlightsApi.fetchSessionHighlights.mockResolvedValue([
      ...HIGHLIGHTS.slice(0, 2),
      { ...HIGHLIGHTS[2], approved: false },
    ]);
    renderPage();
    const hl = await section("Highlights");
    expect(within(hl).getByText(/The whole table went quiet/)).toHaveTextContent(
      "Draft until a GM approves the summary",
    );
  });
});

describe("loot & XP", () => {
  it("itemises the loot, the experience and the coin, read-only, with signs as words", async () => {
    renderPage();
    const ledger = await section("Loot & XP");
    const [loot, xp, coin] = within(ledger).getAllByRole("table");
    expect(within(loot).getByRole("row", { name: /Blackfen antidote/ })).toHaveTextContent(
      "Blackfen antidote290 spParty pool",
    );
    expect(within(loot).getByRole("row", { name: /Brass split-key/ })).toHaveTextContent("Nix Tallow");
    expect(within(xp).getByRole("row", { name: /The party/ })).toHaveTextContent("480");
    expect(within(xp).getByRole("row", { name: /Ossian Vale/ })).toHaveTextContent("for the ledge40");
    expect(within(coin).getByRole("row", { name: /abandoned camp/ })).toHaveTextContent("+1,250 sp");
    expect(within(coin).getByRole("row", { name: /Rope/ })).toHaveTextContent("−12 sp");
    expect(within(ledger).queryByRole("button", { name: /Edit|Delete|Add/ })).not.toBeInTheDocument();
    expect(within(ledger).getByRole("link", { name: /Everything the party carries/ })).toHaveAttribute(
      "href",
      "/campaigns/c-1/wiki/party",
    );
  });

  it("is not there when the session brought nothing in", async () => {
    lootApi.fetchSessionLoot.mockResolvedValue([]);
    lootApi.fetchSessionXp.mockResolvedValue([]);
    lootApi.fetchSessionGold.mockResolvedValue([]);
    renderPage();
    // Settled: the highlights, read beside the loot, have arrived.
    await within(await section("Highlights")).findByText(/The rope was my idea/);
    await waitFor(() => expect(lootApi.fetchSessionGold).toHaveBeenCalled());
    expect(screen.queryByRole("heading", { level: 2, name: "Loot & XP" })).not.toBeInTheDocument();
  });
});

/* ── Who was there, and notes ─────────────────────────────────────────────── */

describe("who was there", () => {
  it("puts the GM first, then each character with their own pronouns, there or not", async () => {
    renderPage();
    const who = await section("Who was there");
    const rows = await within(who).findAllByRole("listitem");
    expect(rows[0]).toHaveTextContent("Dana Whitlock she/her");
    expect(rows[0]).toHaveTextContent("ran it");
    expect(rows[0]).toHaveTextContent("There");
    expect(rows[1]).toHaveTextContent("Ossian Vale he/him");
    expect(rows[1]).toHaveTextContent("Priya Raghunathan");
    expect(rows[1]).toHaveTextContent("There");
    expect(rows[5]).toHaveTextContent("Sister Quill");
    expect(rows[5]).toHaveTextContent("Not there");
  });

  it("reads attendance, not who said they would come", async () => {
    renderPage();
    await section("Who was there");
    // The section's heading draws before its fetch effect runs; asserting the
    // call synchronously raced under CI load (main, run 1402).
    await waitFor(() => expect(sessionsApi.fetchAttendance).toHaveBeenCalledWith("s-13"));
  });

  it("does not call everybody “not there” when attendance was never taken", async () => {
    sessionsApi.fetchAttendance.mockResolvedValue(NO_ATTENDANCE);
    renderPage();
    const who = await section("Who was there");
    expect(await within(who).findByText("Nobody has said who was there yet.")).toBeInTheDocument();
    expect(within(who).queryByText("Not there")).not.toBeInTheDocument();
    // Nor lists them under it, which read as the opposite (R1-6).
    expect(within(who).queryAllByRole("listitem")).toHaveLength(0);
    // And the lead does not count them either.
    expect(screen.getByText("Mon, Sep 7, 8:00 PM CDT · ran 3h 42m.")).toBeInTheDocument();
  });
});

describe("notes, and what is not here", () => {
  it("has the notes panel", async () => {
    renderPage();
    const notes = await section("Notes");
    expect(await within(notes).findByRole("textbox")).toHaveAttribute(
      "placeholder",
      "Anything to remember",
    );
  });

  it("draws no post-session checklist, for a player or the GM (D28)", async () => {
    asGm({ post_session_tasks: { recap_email: { status: "succeeded", error: null } } });
    renderPage();
    await section("What happened");
    expect(screen.queryByText("Recap email")).not.toBeInTheDocument();
    expect(screen.queryByText(/Journal/)).not.toBeInTheDocument();
  });
});

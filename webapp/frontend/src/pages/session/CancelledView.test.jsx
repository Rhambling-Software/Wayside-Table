/**
 * A cancelled session (SESS-5, D9, D101; #730): the title, when it would have
 * been, why, and somewhere for its notes to go — and nothing else. Moving the
 * notes is SESS-7's modal (CA-194 to CA-196).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import { ApiError } from "../../api/client.js";
import { cancelledBy, cancelledLead, cancelledSections } from "./CancelledView.jsx";
import { targetName } from "./MoveNotes.jsx";
import { MEMBERS, MON, NOTES, cancelledSession, confirmedSession } from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  // Read by a played session only; here it only has to exist (#730).
  fetchAttendance: vi.fn(),
  fetchSession: vi.fn(),
  fetchSessions: vi.fn(),
  uncancelSession: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  fetchRsvps: vi.fn(),
  fetchVotes: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/shelf.js", () => ({ fetchShelf: vi.fn(), fetchShelfColdOpen: vi.fn(), fetchSessionReveals: vi.fn() }));
vi.mock("./RecordingPanel.jsx", () => ({
  default: () => <div>The recording panel</div>,
}));

const TABLE_NOTE =
  "Dana wanted the Kettlebridge magistrate introduced here: a civil matter over the assay office’s seal.";

const withNote = (content, by = { id: "u-marcus", name: "Marcus" }) => ({
  ...NOTES,
  table: { content, updated_at: "2026-07-10T00:00:00Z", updated_by: by },
});

/* The campaign's other sessions: Session 14 to come, Session 13 played, and
   another evening that was called off. */
const SESSIONS = [
  { id: "s-13", number: 13, title: "The Drowned Halls", status: "completed", scheduling_mode: "vote", confirmed_time: "2026-09-08T01:00:00Z" },
  { id: "s-14", number: 14, title: null, status: "confirmed", scheduling_mode: "vote", confirmed_time: MON },
  { id: "s-10", number: 10, title: null, status: "cancelled", scheduling_mode: "direct", confirmed_time: "2026-07-22T01:00:00Z" },
  { id: "s-9", number: 9, title: "A Civil Matter", status: "cancelled", scheduling_mode: "direct", confirmed_time: "2026-07-14T01:00:00Z" },
];

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s-9"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const asGm = (o = {}) => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(cancelledSession({ my_role: "gm", ...o }));
};

const section = async (name) =>
  (await screen.findByRole("heading", { level: 2, name })).closest("section");

beforeEach(() => {
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(cancelledSession());
  sessionsApi.fetchSessionNotes.mockImplementation(async (id) =>
    id === "s-9" ? withNote(TABLE_NOTE) : NOTES,
  );
  sessionsApi.fetchSessions.mockResolvedValue(SESSIONS);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
});

/* ── What it says ─────────────────────────────────────────────────────────── */

it("heads it by number and title, says it is cancelled, and when it would have been", async () => {
  renderPage();
  const h1 = await screen.findByRole("heading", { level: 1, name: "A Civil Matter" });
  expect(h1.parentElement).toHaveTextContent("Canceled");
  expect(screen.getByText("Session 9")).toBeInTheDocument();
  expect(screen.getByText(/^Would have been Monday/)).toHaveTextContent(/8:00\s?PM \S+\.$/);
});

it("says why, then who called it off and when (D101)", async () => {
  renderPage();
  const why = await section("Why");
  expect(why).toHaveTextContent(
    "Called off the morning of — three of us were out and Dana was losing her voice.",
  );
  expect(why).toHaveTextContent(/Canceled by Dana, July 13\./);
});

it("with no reason, says only who called it off", async () => {
  sessionsApi.fetchSession.mockResolvedValue(cancelledSession({ cancel_reason: null }));
  renderPage();
  const why = await section("Why");
  expect(why.querySelectorAll("p")).toHaveLength(1);
  expect(why).toHaveTextContent("Canceled by Dana, July 13.");
});

it("has nothing that pretends it is still going to happen (D9, D10)", async () => {
  asGm();
  renderPage();
  await section("The notes from it");
  const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent.trim());
  expect(headings).toEqual(["Why", "The notes from it"]);
  expect(screen.queryByText("The recording panel")).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Add to your calendar/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
});

it("words its parts from whatever is known", () => {
  expect(cancelledBy({ cancelled_by: null, cancelled_at: null })).toBeNull();
  expect(cancelledBy({ cancelled_by: { id: "u", name: null }, cancelled_at: null })).toBeNull();
  expect(cancelledBy({ cancelled_by: { id: "u-dana", name: "Dana Whitlock" } })).toBe(
    "Canceled by Dana.",
  );
  expect(cancelledLead({ confirmed_time: null, time_slots: [{}, {}] })).toBe(
    "It was canceled before a time was agreed.",
  );
  expect(cancelledSections(cancelledSession(), true).map((s) => s.label)).toEqual([
    "Why",
    "The notes from it",
  ]);
  expect(
    cancelledSections(cancelledSession({ cancel_reason: null, cancelled_by: null, cancelled_at: null }), false),
  ).toEqual([]);
});

/* ── The notes from it ────────────────────────────────────────────────────── */

describe("the notes from it", () => {
  it("offers anyone a way to move them, and only the GM a way back to the calendar", async () => {
    renderPage();
    const notes = await section("The notes from it");
    expect(notes).toHaveTextContent("This session has notes from before it was canceled.");
    expect(
      within(notes).getByRole("button", { name: "Move these notes into another session…" }),
    ).toBeInTheDocument();
    expect(
      within(notes).queryByRole("button", { name: "Put it back on the calendar" }),
    ).not.toBeInTheDocument();
  });

  it("is not there when there is no table note", async () => {
    sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
    asGm();
    renderPage();
    await section("Why");
    await waitFor(() => expect(sessionsApi.fetchSessionNotes).toHaveBeenCalledWith("s-9"));
    expect(screen.queryByRole("heading", { name: "The notes from it" })).not.toBeInTheDocument();
    // The GM's way back is still there, under the lead.
    expect(screen.getByRole("button", { name: "Put it back on the calendar" })).toBeInTheDocument();
  });

  it("moves them into another session, replacing its table note, as the Sessions list does", async () => {
    sessionsApi.saveSessionNote.mockResolvedValue({});
    sessionsApi.fetchSessionNotes.mockImplementation(async (id) =>
      id === "s-9"
        ? withNote(TABLE_NOTE)
        : id === "s-14"
          ? { ...withNote("Bring the ledger."), table: { content: "Bring the ledger.", updated_at: "2026-09-15T00:00:00Z", updated_by: null } }
          : NOTES,
    );
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(
      within(notes).getByRole("button", { name: "Move these notes into another session…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Move the notes from Session 9" });

    // Each other session, by number, date and state — soonest first, then
    // what has been played; never another cancelled one.
    const into = await within(dialog).findByLabelText("Into");
    const options = within(into).getAllByRole("option").map((o) => o.textContent);
    expect(options).toHaveLength(2);
    expect(options[0]).toMatch(/^Session 14 · Mon, Sep 21 · confirmed$/);
    expect(options[1]).toMatch(/^Session 13 · The Drowned Halls · .* · played$/);

    const box = within(dialog).getByLabelText("The note, as it will read");
    expect(box).toHaveValue(TABLE_NOTE);
    expect(
      await within(dialog).findByText("This replaces the table note on Session 14."),
    ).toBeInTheDocument();
    expect(dialog).toHaveTextContent("It doesn’t add to it.");

    await userEvent.clear(box);
    await userEvent.type(box, "The magistrate, and the seal.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move the notes" }));

    await waitFor(() =>
      expect(sessionsApi.saveSessionNote).toHaveBeenCalledWith(
        "s-14",
        "table",
        "The magistrate, and the seal.",
        "2026-09-15T00:00:00Z",
        "moved",
      ),
    );
    expect(await screen.findByText("The notes are in Session 14 now")).toBeInTheDocument();
  });

  it("says a session with no table note has none yet, and will not move nothing", async () => {
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(
      within(notes).getByRole("button", { name: "Move these notes into another session…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Move the notes from Session 9" });
    expect(await within(dialog).findByText("Session 14 has no table note yet.")).toBeInTheDocument();

    const box = within(dialog).getByLabelText("The note, as it will read");
    await userEvent.clear(box);
    expect(box).toHaveAttribute(
      "placeholder",
      "Session 9 had no note for the table. Write one here, or cancel.",
    );
    const move = within(dialog).getByRole("button", { name: "Move the notes" });
    expect(move).toHaveAttribute("aria-disabled", "true");
    expect(dialog).toHaveTextContent("There’s nothing to move.");
    await userEvent.click(move);
    expect(sessionsApi.saveSessionNote).not.toHaveBeenCalled();
  });

  it("says the notes did not move, and nothing changed", async () => {
    sessionsApi.saveSessionNote.mockRejectedValue(new ApiError("Nope", 500));
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(
      within(notes).getByRole("button", { name: "Move these notes into another session…" }),
    );
    const dialog = screen.getByRole("dialog", { name: "Move the notes from Session 9" });
    await within(dialog).findByText("Session 14 has no table note yet.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move the notes" }));
    expect(
      await within(dialog).findByText(/Wayside Table couldn’t move the notes. Nothing changed/),
    ).toBeInTheDocument();
  });

  it("names a target by number, title, date and state", () => {
    expect(
      targetName({ number: 15, title: null, status: "proposed", scheduling_mode: "vote", confirmed_time: null }),
    ).toBe("Session 15 · finding a time");
    expect(
      targetName({ number: 15, title: null, status: "proposed", scheduling_mode: "tentative", confirmed_time: null }),
    ).toBe("Session 15 · penciled in");
  });
});

/* ── Putting it back (CA-150) ─────────────────────────────────────────────── */

describe("putting it back on the calendar", () => {
  it("says nobody is told when its time has passed", async () => {
    asGm(); // the test data's time, July 2026
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(within(notes).getByRole("button", { name: "Put it back on the calendar" }));
    expect(screen.getByRole("dialog")).toHaveTextContent(
      "It goes back to Upcoming as it was. Its time has passed, so Wayside Table doesn’t tell anyone. Why it was canceled stays in its history.",
    );
  });

  it("asks first, says why it was called off is kept, and puts it back", async () => {
    asGm({ confirmed_time: "2099-07-14T01:00:00Z" });
    sessionsApi.uncancelSession.mockResolvedValue({});
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(within(notes).getByRole("button", { name: "Put it back on the calendar" }));
    const dialog = screen.getByRole("dialog", { name: "Put Session 9 back on the calendar?" });
    expect(dialog).toHaveTextContent(
      "It goes back to Upcoming as it was, and Wayside Table tells everyone. Why it was canceled stays in its history.",
    );
    sessionsApi.fetchSession.mockResolvedValue(
      confirmedSession({ id: "s-9", number: 9, title: "A Civil Matter", my_role: "gm" }),
    );
    sessionsApi.fetchRsvps.mockResolvedValue([]);
    sessionsApi.fetchVotes.mockResolvedValue([]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Put it back on the calendar" }));
    expect(sessionsApi.uncancelSession).toHaveBeenCalledWith("s-9");
    expect(await screen.findByRole("heading", { level: 2, name: "When" })).toBeInTheDocument();
  });

  it("leaves it cancelled when the GM says so", async () => {
    asGm();
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(within(notes).getByRole("button", { name: "Put it back on the calendar" }));
    await userEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Leave it canceled" }),
    );
    expect(sessionsApi.uncancelSession).not.toHaveBeenCalled();
  });

  it("says when it could not be put back, and that it is still cancelled", async () => {
    asGm();
    sessionsApi.uncancelSession.mockRejectedValue(new ApiError("Nope", 500));
    renderPage();
    const notes = await section("The notes from it");
    await userEvent.click(within(notes).getByRole("button", { name: "Put it back on the calendar" }));
    await userEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Put it back on the calendar" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Wayside Table couldn’t put Session 9 back on the calendar");
    expect(alert).toHaveTextContent("It’s still canceled, and Wayside Table hasn’t told anyone. Try again.");
  });
});

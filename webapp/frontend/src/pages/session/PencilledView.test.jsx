/**
 * A session penciled in (SESS-1, D50; #730): the one time, the soft answer,
 * and the GM's Confirm the session and Move it. The GM is not asked.
 */

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage from "./SessionPage.jsx";
import { pencilledLead } from "./PencilledView.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as availabilityApi from "../../api/availability.js";
import { MEMBERS, MON, NOTES, pencilledSession } from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  // Read by a played session only; here it only has to exist (#730).
  fetchAttendance: vi.fn(),
  fetchSession: vi.fn(),
  fetchVotes: vi.fn(),
  submitVote: vi.fn(),
  deleteVote: vi.fn(),
  addTimeslot: vi.fn(),
  removeTimeslot: vi.fn(),
  confirmSession: vi.fn(),
  cancelSession: vi.fn(),
  reopenForVoting: vi.fn(),
  updateSession: vi.fn(),
  fetchRsvps: vi.fn(),
  setMyRsvp: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
  fetchReschedulePreview: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("../../api/availability.js", () => ({ fetchCampaignAvailability: vi.fn() }));

function renderPage() {
  return render(
    <MemoryRouter initialEntries={["/sessions/s-14"]}>
      <Routes>
        <Route path="/sessions/:id" element={<SessionPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

const RSVPS = [
  { user_id: "u-dana", display_name: "Dana Whitlock", status: "yes" },
  { user_id: "u-priya", display_name: "Priya Raghunathan", status: null },
  { user_id: "u-marcus", display_name: "Marcus", status: "yes" },
  { user_id: "u-tomas", display_name: "Tomás", status: "maybe" },
  { user_id: "u-ines", display_name: "Ines", status: "no" },
  { user_id: "u-ade", display_name: "Ade", status: null },
];

const asGm = (o = {}) => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(pencilledSession({ my_role: "gm", ...o }));
};

const section = async (name) =>
  (await screen.findByRole("heading", { level: 2, name })).closest("section");

beforeEach(() => {
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(pencilledSession());
  sessionsApi.fetchRsvps.mockResolvedValue(RSVPS);
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
  availabilityApi.fetchCampaignAvailability.mockResolvedValue({ members: [] });
});

it("leads with the reader's own day, and says it is not fixed", async () => {
  renderPage();
  expect(await screen.findByText("Penciled in for Monday. Not confirmed yet.")).toBeInTheDocument();
  expect(pencilledLead(pencilledSession({ time_slots: [] }))).toBe("Penciled in, with no time yet.");
});

it("gives the one time, in the reader's zone and with its abbreviation (D17)", async () => {
  renderPage();
  const when = await section("When");
  expect(when.textContent).toMatch(/8:00\s?PM\s\S+/);
  expect(when).not.toHaveTextContent("for the table");
  expect(when).not.toHaveTextContent("The table calls this");
});

it("reconciles to the table's day only when the table's is another day", async () => {
  // The *table* is in London, where Monday at 8 PM in Chicago is 2 AM Tuesday.
  sessionsApi.fetchSession.mockResolvedValue(pencilledSession({ campaign_timezone: "Europe/London" }));
  renderPage();
  const when = await section("When");
  expect(when).toHaveTextContent("The table calls this Tuesday’s session.");
  expect(when.textContent).not.toMatch(/BST|GMT\+1/);
});

describe("a player", () => {
  it("answers softly, and is told the GM sees it", async () => {
    sessionsApi.setMyRsvp.mockResolvedValue({});
    renderPage();
    const who = await section("Could you make it?");
    const group = within(who).getByRole("group", { name: "Could you make it?" });
    expect(within(group).getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "false");

    sessionsApi.fetchRsvps.mockResolvedValue(
      RSVPS.map((r) => (r.user_id === "u-priya" ? { ...r, status: "yes" } : r)),
    );
    await userEvent.click(within(group).getByRole("button", { name: "Yes" }));

    expect(sessionsApi.setMyRsvp).toHaveBeenCalledWith("s-14", "yes");
    expect(await within(who).findByText("Answer saved. Dana sees it before deciding.")).toBeInTheDocument();
    expect(within(group).getByRole("button", { name: "Yes" })).toHaveAttribute("aria-pressed", "true");
  });

  it("counts the players who have said, not the GM", async () => {
    renderPage();
    const who = await section("Could you make it?");
    expect(await within(who).findByText("3 of 5 have said")).toBeInTheDocument();
    const rows = within(who).getAllByRole("listitem");
    // The GM's row says nothing about coming: they were not asked.
    expect(rows[0]).toHaveTextContent("Dana Whitlock");
    expect(rows[0]).not.toHaveTextContent(/\bIn\b/);
    expect(rows.find((r) => r.textContent.includes("Nix Tallow"))).toHaveTextContent("Out");
  });

  it("has no Confirm the session, Move it or Manage", async () => {
    renderPage();
    await section("When");
    expect(screen.queryByRole("button", { name: "Confirm the session" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move the session" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
  });
});

describe("the GM", () => {
  it("is not asked whether they could make it", async () => {
    asGm();
    renderPage();
    const who = await section("Could you make it?");
    expect(within(who).queryByRole("group", { name: "Could you make it?" })).not.toBeInTheDocument();
    expect(await within(who).findByText("3 of 5 have said")).toBeInTheDocument();
  });

  it("confirms it", async () => {
    asGm();
    sessionsApi.confirmSession.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Confirm the session" }));
    expect(sessionsApi.confirmSession).toHaveBeenCalledWith("s-14", null);
  });

  it("can't be confirmed twice while the first is on its way", async () => {
    asGm();
    sessionsApi.confirmSession.mockReturnValue(new Promise(() => {}));
    renderPage();
    const button = await screen.findByRole("button", { name: "Confirm the session" });
    await userEvent.click(button);
    await userEvent.click(button);
    expect(sessionsApi.confirmSession).toHaveBeenCalledTimes(1);
  });

  it("moves it, and says the answers so far are cleared (D99)", async () => {
    asGm();
    sessionsApi.updateSession.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Move the session" }));
    const form = screen.getByRole("form", { name: "Move it to" });
    expect(form).toHaveTextContent("The answers so far were about the old time, so Wayside Table clears them.");
    fireEvent.change(within(form).getByLabelText("Day"), { target: { value: "2026-09-22" } });
    await userEvent.click(within(form).getByRole("button", { name: "Move the session" }));

    // Tuesday 22 Sep, still 8:00 PM at the table.
    await waitFor(() =>
      expect(sessionsApi.updateSession).toHaveBeenCalledWith("s-14", {
        reschedule_time: "2026-09-23T01:00:00.000Z",
        expected_updated_at: "2026-09-12T00:00:00Z",
      }),
    );
    // A pencilled-in session is never in a series, so nothing else is asked.
    expect(sessionsApi.fetchReschedulePreview).not.toHaveBeenCalled();
  });

  it("shows what else moves with it before saving, for one in a series (#804)", async () => {
    asGm({ series_id: "series-1" });
    sessionsApi.fetchReschedulePreview.mockResolvedValue({
      session_id: "s-14",
      from: MON,
      to: "2026-09-23T01:00:00Z",
      moves: [
        { session_id: "s-15", number: 15, title: null, from: "2026-10-06T01:00:00Z", to: "2026-10-07T01:00:00Z" },
        { session_id: "s-16", number: 16, title: null, from: "2026-10-20T01:00:00Z", to: "2026-10-21T01:00:00Z" },
      ],
      stopped_at: { session_id: "s-17", number: 17, title: null, when: "2026-11-03T02:00:00Z", reason: "moved_by_hand" },
    });
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Move the session" }));
    const form = screen.getByRole("form", { name: "Move it to" });
    fireEvent.change(within(form).getByLabelText("Day"), { target: { value: "2026-09-22" } });

    expect(await within(form).findByText(/^2 later sessions move with it: Session 15,/)).toBeInTheDocument();
    expect(form).toHaveTextContent(
      "It stops at Session 17, which the GM moved by hand; that one stays where it is.",
    );
    expect(sessionsApi.fetchReschedulePreview).toHaveBeenLastCalledWith("s-14", "2026-09-23T01:00:00.000Z");
  });
});

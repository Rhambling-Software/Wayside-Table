/**
 * A session being played (SESS-2, #730): the live chip, when it started, the
 * way to the table first, nobody asked whether they are in, and the notes.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SessionPage, { liveSections } from "./SessionPage.jsx";
import * as sessionsApi from "../../api/sessions.js";
import * as campaignsApi from "../../api/campaigns.js";
import { liveLead } from "./LiveView.jsx";
import { MEMBERS, NOTES, liveSession } from "./testData.js";

process.env.TZ = "America/Chicago";

let mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: mockUser }) }));
vi.mock("../../api/sessions.js", () => ({
  // Read by a played session only; here it only has to exist (#730).
  fetchAttendance: vi.fn(),
  fetchSession: vi.fn(),
  cancelSession: vi.fn(),
  completeSession: vi.fn(),
  updateSession: vi.fn(),
  fetchSessionNotes: vi.fn(),
  saveSessionNote: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchMembers: vi.fn() }));
vi.mock("./RecordingPanel.jsx", () => ({
  default: () => <div>The recording panel</div>,
}));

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

const asGm = () => {
  mockUser = { id: "u-dana", display_name: "Dana Whitlock" };
  sessionsApi.fetchSession.mockResolvedValue(liveSession({ my_role: "gm" }));
};

beforeEach(() => {
  mockUser = { id: "u-priya", display_name: "Priya Raghunathan" };
  vi.clearAllMocks();
  sessionsApi.fetchSession.mockResolvedValue(liveSession());
  sessionsApi.fetchSessionNotes.mockResolvedValue(NOTES);
  campaignsApi.fetchMembers.mockResolvedValue(MEMBERS);
});

it("says it is being played, in words, and when it started (D17)", async () => {
  renderPage();
  const h1 = await screen.findByRole("heading", { level: 1, name: "Session 14" });
  expect(h1.parentElement).toHaveTextContent("Being played now");
  const lead = screen.getByText(/^Started at /);
  expect(lead.textContent).toMatch(/^Started at 8:00\s?PM \S+\.$/);
  // Who is present is Table mode's (lane 5): no head count is claimed.
  expect(lead).not.toHaveTextContent("at the table");
  expect(liveLead({ confirmed_time: null })).toBeNull();
});

it("says when play actually began, once the server has stamped it (D116)", () => {
  const stamped = liveLead({ confirmed_time: "2026-09-26T01:00:00Z", started_at: "2026-09-26T00:52:00Z" });
  const scheduled = liveLead({ confirmed_time: "2026-09-26T01:00:00Z" });
  expect(stamped).toMatch(/^Started at /);
  expect(stamped).not.toBe(scheduled);
});

it("takes a player to the table first, and asks nobody whether they are in", async () => {
  renderPage();
  const go = await screen.findByRole("link", { name: "Open the table" });
  expect(go).toHaveAttribute("href", "/sessions/s-14/table");
  expect(screen.queryByRole("heading", { name: "Are you in?" })).not.toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Are you in?" })).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: /Recording/ })).not.toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /Manage/ })).not.toBeInTheDocument();
  await userEvent.click(go);
  expect(await screen.findByText("The table")).toBeInTheDocument();
});

it("asks for what is worth remembering from tonight", async () => {
  renderPage();
  const notes = (await screen.findByRole("heading", { level: 2, name: "Notes" })).closest("section");
  expect(
    await within(notes).findByPlaceholderText("Anything worth remembering from tonight"),
  ).toBeInTheDocument();
});

describe("the GM", () => {
  it("opens the table, and has the recording before the notes", async () => {
    asGm();
    renderPage();
    expect(await screen.findByRole("link", { name: "Open the table" })).toHaveAttribute(
      "href",
      "/sessions/s-14/table",
    );
    const headings = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent.trim());
    expect(headings).toEqual(["Recording", "Notes"]);
    const rec = screen.getByRole("heading", { level: 2, name: "Recording" }).closest("section");
    expect(rec).toHaveAttribute("id", "recording");
    expect(within(rec).getByText("The recording panel")).toBeInTheDocument();
    // The table is already the page's first action; the lead is for before.
    expect(rec).not.toHaveTextContent("Not recorded yet.");
  });

  it("has Edit and Mark as played, then Cancel apart", async () => {
    asGm();
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: /Manage/ }));
    const menu = screen.getByRole("menu", { name: "Manage" });
    const groups = menu.querySelectorAll(".menu__list");
    expect(groups[0]).toHaveTextContent("Edit the title and descriptionSet up the calendarMark as played");
    expect(groups[1]).toHaveTextContent("Cancel the session");
  });

  it("declares Recording then Notes to the Contents", () => {
    expect(liveSections({ isGm: true }).map((s) => s.label)).toEqual(["Recording", "Notes"]);
    expect(liveSections({ isGm: false }).map((s) => s.label)).toEqual(["Notes"]);
  });
});

/**
 * CampaignPlanning — the shell around the Prep tools (#374).
 *
 * Covers the things a GM notices before any tool runs: which tool Prep opens
 * on, whether a "Prep this session" link carries its session through, and that
 * the palette is a short list of jobs rather than thirteen sibling generators.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import CampaignPlanning from "./CampaignPlanning.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as sessionsApi from "../api/sessions.js";
import * as planningApi from "../api/planning.js";
import * as workbenchApi from "../api/workbench.js";

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c1" }) };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "u-gm" } }),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntries: vi.fn(),
  createLoreEntry: vi.fn(),
  startAppendDraft: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
  fetchSession: vi.fn(),
  updateSession: vi.fn(),
  generateNameOptions: vi.fn(),
}));

vi.mock("../api/planning.js", () => ({
  triggerNamePrefetch: vi.fn(),
  getCachedNameOptions: vi.fn(),
  saveCanonicalName: vi.fn(),
  fetchArcs: vi.fn(),
  createArc: vi.fn(),
  updateArc: vi.fn(),
  deleteArc: vi.fn(),
  fetchThreads: vi.fn(),
  createThread: vi.fn(),
  updateThread: vi.fn(),
  deleteThread: vi.fn(),
  fetchBeatNotes: vi.fn(),
  updateBeatNotes: vi.fn(),
}));

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  fetchWorkbenchHistory: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  drawWorkbenchItem: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(),
}));

vi.mock("../api/shelf.js", () => ({ addShelfCard: vi.fn() }));
vi.mock("../api/loot.js", () => ({ createLoot: vi.fn() }));

const SESSIONS = [
  // API order: newest-created first, which for a weekly series is the
  // occurrence furthest away (#302).
  {
    id: "week3",
    title: "Week 3",
    status: "confirmed",
    confirmed_time: "2026-10-01T18:00:00Z",
  },
  {
    id: "week2",
    title: "Week 2",
    status: "confirmed",
    confirmed_time: "2026-09-24T18:00:00Z",
  },
  {
    id: "week1",
    title: "Week 1",
    status: "confirmed",
    confirmed_time: "2026-09-17T18:00:00Z",
  },
];

beforeEach(() => {
  vi.clearAllMocks();
  campaignsApi.fetchCampaign.mockResolvedValue({
    id: "c1",
    name: "Saltmarsh",
    timezone: "UTC",
  });
  campaignsApi.fetchMembers.mockResolvedValue([{ user_id: "u-gm", role: "gm" }]);
  campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  sessionsApi.fetchSessions.mockResolvedValue(SESSIONS);
  planningApi.triggerNamePrefetch.mockResolvedValue({});
  planningApi.fetchBeatNotes.mockResolvedValue({ beat_notes: null, updated_at: null });
  workbenchApi.fetchWorkbenchHistory.mockResolvedValue([]);
  workbenchApi.triggerWorkbenchPrefetch.mockResolvedValue({});
});

async function renderPrep(search = "") {
  render(
    <MemoryRouter initialEntries={[`/campaigns/c1/planning${search}`]}>
      <CampaignPlanning />
    </MemoryRouter>,
  );
  // The heading is the campaign breadcrumb; wait for the page past "Loading…".
  await screen.findByRole("navigation", { name: "Prep tools" });
}

describe("CampaignPlanning", () => {
  it("opens on Session Prep, not the Beat Planner", async () => {
    await renderPrep();

    expect(await screen.findByRole("heading", { name: "Session Prep" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Beat Planner" })).not.toBeInTheDocument();
  });

  it("offers six top-level tools, not thirteen", async () => {
    await renderPrep();

    const palette = screen.getByRole("navigation", { name: "Prep tools" });
    const labels = within(palette)
      .getAllByRole("button")
      .map((b) => b.textContent);
    expect(labels).toEqual([
      "Session Prep",
      "Story Arcs",
      "Quests",
      "NPCs",
      "Names",
      "At the Table",
    ]);
  });

  it("reaches every folded tool through its group's sub-tabs", async () => {
    const user = userEvent.setup();
    await renderPrep();

    // Session Prep's group carries the Beat Planner and Series Titles.
    const tabs = screen.getByRole("tablist", { name: "Session Prep tools" });
    expect(within(tabs).getAllByRole("tab").map((t) => t.textContent)).toEqual([
      "Session Prep",
      "Beat Planner",
      "Series Titles",
    ]);

    await user.click(within(tabs).getByRole("tab", { name: "Beat Planner" }));
    expect(
      await screen.findByRole("heading", { name: "Beat Planner" }),
    ).toBeInTheDocument();
  });

  it("honours ?tool= and ?session= from a 'Prep this session' link", async () => {
    await renderPrep("?tool=session_prep&session=week3");

    await screen.findByRole("heading", { name: "Session Prep" });
    // Not the soonest (week1) — the session the link named.
    await waitFor(() => expect(screen.getByLabelText("Session")).toHaveValue("week3"));
  });

  it("ignores a ?tool= that is not a tool", async () => {
    await renderPrep("?tool=definitely_not_a_tool");

    expect(await screen.findByRole("heading", { name: "Session Prep" })).toBeInTheDocument();
  });

  it("defaults the session picker to the soonest upcoming session (#302)", async () => {
    await renderPrep();

    await waitFor(() => expect(screen.getByLabelText("Session")).toHaveValue("week1"));
  });

  // #377 — "error" was stored in prefetchStatus and never rendered anywhere.
  it("says so when the name pre-generation could not be queued", async () => {
    planningApi.triggerNamePrefetch.mockRejectedValue(
      new Error("LLM endpoint not configured."),
    );
    await renderPrep();

    const note = await screen.findByRole("alert");
    expect(note).toHaveTextContent(/Couldn't pre-generate name suggestions/);
    expect(note).toHaveTextContent("LLM endpoint not configured.");
  });

  it("says nothing when the pre-generation was queued", async () => {
    await renderPrep();

    await screen.findByRole("heading", { name: "Session Prep" });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  // #382 — a non-GM was redirected to the campaign page with no message, which
  // reads as a broken link rather than as a restriction. Prep is hidden from
  // players in the nav bar, so anyone arriving here followed a shared link.
  describe("a player following a Prep link", () => {
    it("is told what Prep is instead of being bounced", async () => {
      campaignsApi.fetchMembers.mockResolvedValue([
        { user_id: "someone-else", role: "gm" },
        { user_id: "u-gm", role: "player" },
      ]);
      render(
        <MemoryRouter initialEntries={["/campaigns/c1/planning"]}>
          <CampaignPlanning />
        </MemoryRouter>,
      );

      expect(
        await screen.findByText("Prep is for the GM of this campaign."),
      ).toBeInTheDocument();
      expect(
        screen.getByRole("link", { name: "Back to the campaign" }),
      ).toHaveAttribute("href", "/campaigns/c1");
      expect(
        screen.getByRole("link", { name: "Back to dashboard" }),
      ).toHaveAttribute("href", "/dashboard");
      expect(
        screen.queryByRole("navigation", { name: "Prep tools" }),
      ).not.toBeInTheDocument();
    });
  });
});

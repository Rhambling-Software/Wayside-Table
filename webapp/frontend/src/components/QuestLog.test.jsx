import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import QuestLog from "./QuestLog.jsx";
import * as planningApi from "../api/planning.js";

vi.mock("../api/planning.js", () => ({
  fetchQuestPages: vi.fn(),
}));

function buildQuest(overrides = {}) {
  return {
    id: "quest-1",
    title: "The Missing Heir",
    status: "active",
    player_summary: null,
    introduced_session_id: null,
    resolved_session_id: null,
    linked_lore_entry_id: null,
    created_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

async function renderLog(quests) {
  planningApi.fetchQuestPages.mockResolvedValue(quests);
  render(
    <MemoryRouter>
      <QuestLog campaignId="campaign-1" />
    </MemoryRouter>
  );
}

describe("QuestLog", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders nothing but doesn't error when there are no quests", async () => {
    await renderLog([]);
    expect(await screen.findByText("No quests yet.")).toBeInTheDocument();
  });

  it("groups quests by status, with active and rumored shown and resolved collapsed", async () => {
    await renderLog([
      buildQuest({ id: "q-active", title: "Stop the Ritual", status: "active" }),
      buildQuest({ id: "q-rumored", title: "Whispers of the Deep", status: "rumored" }),
      buildQuest({ id: "q-completed", title: "Find the Heir", status: "completed" }),
      buildQuest({ id: "q-failed", title: "Save the Village", status: "failed" }),
    ]);

    expect(await screen.findByText("Stop the Ritual")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Active", level: 4 })).toBeInTheDocument();
    expect(screen.getByText("Whispers of the Deep")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Rumored", level: 4 })).toBeInTheDocument();

    // Resolved quests are grouped under a collapsed <details> by default.
    const details = screen.getByText("Resolved quests (2)").closest("details");
    expect(details).not.toHaveAttribute("open");
    expect(screen.getByText("Find the Heir")).toBeInTheDocument();
    expect(screen.getByText("Save the Village")).toBeInTheDocument();
  });

  it("renders a quest's player_summary when present", async () => {
    await renderLog([
      buildQuest({
        id: "q-1",
        title: "The Missing Heir",
        status: "active",
        player_summary: "The party is searching for the missing heir to the throne.",
      }),
    ]);

    expect(await screen.findByText("The Missing Heir")).toBeInTheDocument();
    expect(
      screen.getByText("The party is searching for the missing heir to the throne.")
    ).toBeInTheDocument();
  });

  it("links to the introduced session, resolved session, and linked wiki entry when present", async () => {
    await renderLog([
      buildQuest({
        id: "q-1",
        title: "Find the Heir",
        status: "completed",
        introduced_session_id: "session-1",
        resolved_session_id: "session-2",
        linked_lore_entry_id: "lore-1",
      }),
    ]);

    // Resolved, so it's under the collapsed details section, but still in the DOM.
    expect(await screen.findByRole("link", { name: /Introduced in session/ })).toHaveAttribute(
      "href",
      "/sessions/session-1"
    );
    expect(screen.getByRole("link", { name: /Resolved in session/ })).toHaveAttribute(
      "href",
      "/sessions/session-2"
    );
    expect(screen.getByRole("link", { name: /Wiki entry/ })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/lore-1"
    );
  });
});

/**
 * Article — a wiki page's read view (WIKI-3, lane 8 PR P2, #734).
 *
 * The body renders exactly the `text` the server already filtered — these
 * tests never filter a GM block themselves, they just assert the mock's
 * `text` (a GM's copy vs. Priya's) is the difference, matching how the real
 * server answers `?as_user=`.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Article from "./Article.jsx";

const api = vi.hoisted(() => ({
  fetchLoreEntry: vi.fn(),
  fetchLoreDraft: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntryCustody: vi.fn(),
  undeleteLoreEntry: vi.fn(),
  fetchCampaigns: vi.fn(),
}));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../../api/sessions.js", () => sessionsApi);
vi.mock("../../api/discussions.js", () => discussionsApi);
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), fetchPageMarkers: vi.fn(() => Promise.resolve([])) }));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1", entryId: "entry-1" }) };
});

const GM_ROLE = { id: "campaign-1", my_role: "gm" };
const PLAYER_ROLE = { id: "campaign-1", my_role: "player" };

const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Odile Marsh",
  pronouns: "she/her",
  summary: "A Tidewatch surveyor.",
  sidebar_fields: [],
  timeline_events: [],
  aliases: [],
  can_edit: true,
  viewer_owner_role: null,
  unidentified: false,
};

const GM_TEXT = "Odile surveys the coast.\n\n:::gm\nShe is secretly loyal to the Tidewatch.\n:::";
const PLAYER_TEXT = "Odile surveys the coast.";

function mockArticle({ text, viewingAs = null, entry = {} } = {}) {
  api.fetchLoreEntry.mockResolvedValue({
    entry: { ...ENTRY, text, ...entry },
    relationships: [],
    sessions: [],
    viewing_as: viewingAs,
    mentioned_in: [],
    links: [],
    references: [],
  });
}

function setup({ role = GM_ROLE, text = GM_TEXT, members = [{ user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" }] } = {}) {
  api.fetchCampaigns.mockResolvedValue([role]);
  api.fetchMembers.mockResolvedValue(members);
  api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft"), { status: 404 }));
  api.fetchLoreEntryCustody.mockResolvedValue([]);
  sessionsApi.fetchSessions.mockResolvedValue([]);
  discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
  mockArticle({ text });

  return render(
    <MemoryRouter>
      <Article />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("Article — GM block visibility (never filtered client-side)", () => {
  it("shows Dana's GM block, hatched and labelled", async () => {
    setup({ role: GM_ROLE, text: GM_TEXT });

    expect(await screen.findByRole("heading", { name: "Odile Marsh" })).toBeInTheDocument();
    expect(screen.getByText("She is secretly loyal to the Tidewatch.")).toBeInTheDocument();
    expect(screen.getByText(/GM only/)).toBeInTheDocument();
  });

  // A real-stack render check once showed each block twice — traced to a
  // one-off manual PATCH script re-run against an already-patched body, not
  // to WikiText or Article.jsx; this pins the render side of that down.
  it("renders a single `:::gm` block exactly once, however many other blocks are on the page", async () => {
    setup({
      role: GM_ROLE,
      text:
        ":::gm\nOnly one of these.\n:::\n\nBody text.\n\n:::party\nOnly one of these too.\n:::",
    });

    await screen.findByRole("heading", { name: "Odile Marsh" });
    expect(screen.getAllByText("Only one of these.")).toHaveLength(1);
    expect(screen.getAllByText("Only one of these too.")).toHaveLength(1);
    expect(screen.getAllByText(/GM only/)).toHaveLength(1);
  });

  it("shows no GM block on Priya's copy — the server never sent it", async () => {
    setup({
      role: PLAYER_ROLE,
      text: PLAYER_TEXT,
      members: [
        { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" },
        { user_id: "u-priya", role: "player", display_name: "Priya Raghunathan" },
      ],
    });

    expect(await screen.findByRole("heading", { name: "Odile Marsh" })).toBeInTheDocument();
    expect(screen.queryByText("She is secretly loyal to the Tidewatch.")).not.toBeInTheDocument();
    expect(screen.queryByText(/GM only/)).not.toBeInTheDocument();
  });
});

describe("Article — See it as (IS-128)", () => {
  it("fetches the server's own view for the chosen player, GM only", async () => {
    setup({
      role: GM_ROLE,
      text: GM_TEXT,
      members: [
        { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" },
        { user_id: "u-priya", role: "player", display_name: "Priya Raghunathan" },
      ],
    });
    await screen.findByRole("heading", { name: "Odile Marsh" });

    mockArticle({ text: PLAYER_TEXT, viewingAs: { name: "Priya Raghunathan", user_id: "u-priya" } });
    await userEvent.click(screen.getByRole("button", { name: /see it as/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: "Priya Raghunathan" }));

    await waitFor(() =>
      expect(api.fetchLoreEntry).toHaveBeenLastCalledWith("campaign-1", "entry-1", { asUser: "u-priya" }),
    );
    await waitFor(() => expect(screen.getAllByText(/Seeing it as Priya Raghunathan/).length).toBeGreaterThan(0));
    expect(screen.queryByText("She is secretly loyal to the Tidewatch.")).not.toBeInTheDocument();
  });
});

describe("Article — See it as a character (IS-128, lane 8 PR P3)", () => {
  it("asks the server as whoever plays the character now", async () => {
    setup({
      role: GM_ROLE,
      text: GM_TEXT,
      members: [
        { user_id: "u-dana", role: "gm", display_name: "Dana Whitlock", characters: [] },
        {
          user_id: "u-priya",
          role: "player",
          display_name: "Priya Raghunathan",
          characters: [{ id: "c-ossian", name: "Ossian Vale", is_active: true }],
        },
      ],
    });
    await screen.findByRole("heading", { name: "Odile Marsh" });

    mockArticle({ text: PLAYER_TEXT, viewingAs: { name: "Priya Raghunathan", user_id: "u-priya" } });
    await userEvent.click(screen.getByRole("button", { name: /see it as/i }));
    await userEvent.click(await screen.findByRole("menuitem", { name: /Ossian Vale/ }));

    await waitFor(() =>
      expect(api.fetchLoreEntry).toHaveBeenLastCalledWith("campaign-1", "entry-1", { asCharacter: "c-ossian" }),
    );
    expect(screen.queryByText("She is secretly loyal to the Tidewatch.")).not.toBeInTheDocument();
  });
});

describe("Article — a name two pages share (D72)", () => {
  it("links it to the page that lists both", async () => {
    api.fetchCampaigns.mockResolvedValue([GM_ROLE]);
    api.fetchMembers.mockResolvedValue([]);
    api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft"), { status: 404 }));
    api.fetchLoreEntryCustody.mockResolvedValue([]);
    sessionsApi.fetchSessions.mockResolvedValue([]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
    api.fetchLoreEntry.mockResolvedValue({
      entry: { ...ENTRY, text: "She lives in [[Kettlebridge]]." },
      relationships: [],
      sessions: [],
      viewing_as: null,
      mentioned_in: [],
      links: [{ title: "Kettlebridge", state: "name" }],
      references: [],
    });
    render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );
    expect(await screen.findByRole("link", { name: "Kettlebridge" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/name/Kettlebridge",
    );
  });
});

describe("Article — W3, a page outside the reader's audience", () => {
  it("says the page isn't shared, and nothing else about it", async () => {
    api.fetchCampaigns.mockResolvedValue([PLAYER_ROLE]);
    api.fetchMembers.mockResolvedValue([]);
    sessionsApi.fetchSessions.mockResolvedValue([]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
    api.fetchLoreEntry.mockRejectedValue(Object.assign(new Error("This page isn't shared with you"), { status: 403 }));

    render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );

    expect(await screen.findByText("This page isn't shared with you")).toBeInTheDocument();
    expect(screen.queryByText("Odile Marsh")).not.toBeInTheDocument();
  });
});

describe("Article — Open the sheet (lane 11, D202)", () => {
  const SHEET = { id: "sheet-1", entity_kind: "creature", system_short_name: "Pathfinder 2e", status: "active", can_edit: true };

  function openArticle(entry) {
    api.fetchCampaigns.mockResolvedValue([GM_ROLE]);
    api.fetchMembers.mockResolvedValue([]);
    api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft"), { status: 404 }));
    api.fetchLoreEntryCustody.mockResolvedValue([]);
    sessionsApi.fetchSessions.mockResolvedValue([]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
    mockArticle({ text: PLAYER_TEXT, entry });
    return render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );
  }

  it("links a page that has a sheet to it", async () => {
    openArticle({ sheet: SHEET });
    const link = await screen.findByRole("link", { name: "Open the sheet" });
    expect(link).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-1/sheet");
  });

  it("shows nothing extra on a page with no sheet", async () => {
    openArticle({ sheet: null });
    await screen.findByRole("heading", { name: "Odile Marsh" });
    expect(screen.queryByRole("link", { name: /open the sheet/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /make a sheet/i })).not.toBeInTheDocument();
  });
});
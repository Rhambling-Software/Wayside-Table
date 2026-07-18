import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import WikiArticle, { BodyWithLinks, buildWikiEntryLookup } from "./WikiArticle.jsx";
import * as campaignsApi from "../api/campaigns.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1", entryId: "entry-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchMilestones: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchLoreOwners: vi.fn(),
  fetchLoreVersions: vi.fn(),
  createRelationship: vi.fn(),
  updateRelationship: vi.fn(),
  deleteRelationship: vi.fn(),
  replaceLoreOwners: vi.fn(),
  updateLoreEntry: vi.fn(),
  deleteLoreEntry: vi.fn(),
  uploadLoreImage: vi.fn(),
  importLoreImageFromUrl: vi.fn(),
  deleteLoreImage: vi.fn(),
  fetchLoreDraft: vi.fn(),
  startLoreDraft: vi.fn(),
}));

function buildEntry(overrides = {}) {
  return {
    id: "entry-1",
    entry_type: "npc",
    title: "Mira the Merchant",
    body: "A trader in the market district.",
    pronouns: "",
    aliases: [],
    sidebar_fields: [],
    timeline_events: [],
    image_url: null,
    can_edit: true,
    can_edit_relationships: true,
    can_view_private_notes: true,
    viewer_owner_role: null,
    gm_notes: "",
    player_private_notes: "",
    ...overrides,
  };
}

async function renderArticle(entryOverrides = {}, { members } = {}) {
  const entry = buildEntry(entryOverrides);
  campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchLoreEntry.mockResolvedValue({ entry, relationships: [], sessions: [] });
  campaignsApi.fetchLoreEntries.mockResolvedValue([entry]);
  campaignsApi.fetchMembers.mockResolvedValue(
    members ?? [{ user_id: "user-1", role: "gm", display_name: "GM" }]
  );
  campaignsApi.fetchMilestones.mockResolvedValue([]);
  campaignsApi.fetchLoreDraft.mockResolvedValue(null);

  const { fetchSessions } = await import("../api/sessions.js");
  fetchSessions.mockResolvedValue([]);

  render(
    <MemoryRouter>
      <WikiArticle />
    </MemoryRouter>
  );

  await screen.findByRole("heading", { name: entry.title });
  return entry;
}

describe("WikiArticle — Flesh out NPC actions (#130)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows Generate backstory and Generate stat block to GMs on an npc entry", async () => {
    await renderArticle({ entry_type: "npc" });

    expect(await screen.findByRole("button", { name: "Generate backstory" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate stat block" })).toBeInTheDocument();
  });

  it("shows the flesh-out actions to GMs on a creature entry", async () => {
    await renderArticle({ entry_type: "creature" });

    expect(await screen.findByRole("button", { name: "Generate backstory" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate stat block" })).toBeInTheDocument();
  });

  it("hides the flesh-out actions for entry types other than npc/creature", async () => {
    await renderArticle({ entry_type: "settlement" });

    expect(screen.queryByRole("button", { name: "Generate backstory" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generate stat block" })).not.toBeInTheDocument();
  });

  it("hides the flesh-out actions from players even on an npc entry", async () => {
    mockUser = { id: "user-2", is_admin: false, display_name: "Player" };
    await renderArticle(
      { entry_type: "npc" },
      { members: [{ user_id: "user-1", role: "gm", display_name: "GM" }, { user_id: "user-2", role: "player", display_name: "Player" }] }
    );

    expect(screen.queryByRole("button", { name: "Generate backstory" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generate stat block" })).not.toBeInTheDocument();
  });

  it("starts a generate_statblock draft and navigates to the review page", async () => {
    const user = userEvent.setup();
    campaignsApi.startLoreDraft.mockResolvedValue({ id: "draft-1" });
    await renderArticle({ entry_type: "npc" });

    await user.click(screen.getByRole("button", { name: "Generate stat block" }));
    await user.click(screen.getByRole("button", { name: "Start draft" }));

    expect(campaignsApi.startLoreDraft).toHaveBeenCalledWith(
      "campaign-1",
      "entry-1",
      { mode: "generate_statblock", directives: null }
    );
    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/campaigns/campaign-1/wiki/entry-1/draft")
    );
  });

  it("surfaces a 409 draft-already-exists error inline", async () => {
    const user = userEvent.setup();
    campaignsApi.startLoreDraft.mockRejectedValue(new Error("A draft is already in progress for this entry."));
    await renderArticle({ entry_type: "npc" });

    await user.click(screen.getByRole("button", { name: "Generate backstory" }));
    await user.click(screen.getByRole("button", { name: "Start draft" }));

    expect(
      await screen.findByText("A draft is already in progress for this entry.")
    ).toBeInTheDocument();
  });
});

describe("BodyWithLinks", () => {
  const entries = [
    {
      id: "entry-1",
      entry_type: "npc",
      title: "Archivist Pell",
      aliases: [{ alias: "Pell" }],
    },
  ];

  it("renders wiki links as router links", () => {
    render(
      <MemoryRouter>
        <BodyWithLinks
          body="Ask [[Archivist Pell]] about the archive."
          entryByTitle={buildWikiEntryLookup(entries)}
          campaignId="campaign-1"
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("link", { name: "Archivist Pell" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
  });

  it("resolves wiki links by alias and keeps display text", () => {
    render(
      <MemoryRouter>
        <BodyWithLinks
          body="Ask [[pell|the archivist]] about the archive."
          entryByTitle={buildWikiEntryLookup(entries)}
          campaignId="campaign-1"
        />
      </MemoryRouter>,
    );

    expect(screen.getByRole("link", { name: "the archivist" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
  });
});

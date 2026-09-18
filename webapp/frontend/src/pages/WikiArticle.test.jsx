import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import WikiArticle, { BodyWithLinks, buildWikiEntryLookup } from "./WikiArticle.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as gameSystemsApi from "../api/gameSystems.js";

const mockNavigate = vi.fn();
let mockUser = { id: "user-1", is_admin: false, display_name: "GM" };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
    useParams: () => ({ id: "campaign-1", entryId: "entry-1" }),
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../api/sessions.js", () => ({
  fetchSessions: vi.fn(),
}));

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystemSchema: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaign: vi.fn(),
  fetchMembers: vi.fn(),
  fetchMilestones: vi.fn(),
  fetchLoreEntry: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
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

async function renderArticle(
  entryOverrides = {},
  { members, campaign, schema, schemaRejection, mode = "read", entriesPage } = {},
) {
  const entry = buildEntry(entryOverrides);
  campaignsApi.fetchCampaign.mockResolvedValue(campaign ?? { id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchLoreEntry.mockResolvedValue({ entry, relationships: [], sessions: [] });
  campaignsApi.fetchLoreEntriesPage.mockResolvedValue(entriesPage ?? { items: [entry], total: 1 });
  campaignsApi.fetchMembers.mockResolvedValue(
    members ?? [{ user_id: "user-1", role: "gm", display_name: "GM" }]
  );
  campaignsApi.fetchMilestones.mockResolvedValue([]);
  campaignsApi.fetchLoreDraft.mockResolvedValue(null);
  if (schemaRejection) {
    gameSystemsApi.fetchGameSystemSchema.mockRejectedValue(schemaRejection);
  } else if (schema === undefined) {
    gameSystemsApi.fetchGameSystemSchema.mockRejectedValue(new Error("No stat schema for this game system"));
  } else {
    gameSystemsApi.fetchGameSystemSchema.mockResolvedValue(schema);
  }

  const { fetchSessions } = await import("../api/sessions.js");
  fetchSessions.mockResolvedValue([]);

  const { container } = render(
    <MemoryRouter>
      <WikiArticle mode={mode} />
    </MemoryRouter>
  );

  await screen.findByRole("heading", { name: entry.title });
  return { entry, container };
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

describe("WikiArticle — stat block (#140)", () => {
  const LINKED_CAMPAIGN = {
    id: "campaign-1",
    name: "Campaign One",
    game_system_ref: { id: "sys-1", key: "dnd5e", name: "D&D 5e", short_name: "D&D 5e" },
  };
  const SCHEMA = {
    system_id: "sys-1",
    system_key: "dnd5e",
    version: 1,
    status: "active",
    definition: {
      npc: {
        groups: [
          {
            key: "core",
            label: "Core",
            fields: [
              { key: "armor_class", label: "Armor Class", type: "int" },
              { key: "size", label: "Size", type: "enum", choices: ["Small", "Medium", "Large"] },
            ],
          },
        ],
      },
    },
  };

  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("projects stored stats as infobox rows using schema labels", async () => {
    await renderArticle(
      {
        entry_type: "npc",
        stats: { system: "dnd5e", schema_version: 1, values: { armor_class: 16, size: "Large" }, visibility: "gm" },
      },
      { campaign: LINKED_CAMPAIGN, schema: SCHEMA }
    );

    expect(await screen.findByText("Stat block")).toBeInTheDocument();
    // Labels come from the schema once it loads; values render regardless.
    expect(await screen.findByText("Armor Class")).toBeInTheDocument();
    expect(screen.getByText("16")).toBeInTheDocument();
    expect(screen.getByText("Large")).toBeInTheDocument();
  });

  // #377 — a failed schema read silently degraded every label to its raw key.
  it("explains the raw keys when the schema could not be loaded", async () => {
    const failed = Object.assign(new Error("Internal Server Error"), { status: 500 });
    await renderArticle(
      {
        entry_type: "npc",
        stats: { system: "dnd5e", schema_version: 1, values: { armor_class: 16 }, visibility: "gm" },
      },
      { campaign: LINKED_CAMPAIGN, schemaRejection: failed }
    );

    expect(
      await screen.findByText("Stat labels unavailable: couldn't load the game-system schema.")
    ).toBeInTheDocument();
    // The stats themselves still render, under the keys they are stored as.
    expect(screen.getByText("armor_class")).toBeInTheDocument();
    expect(screen.getByText("16")).toBeInTheDocument();
  });

  it("stays quiet when the system simply has no schema (a 404)", async () => {
    const notFound = Object.assign(new Error("No schema for this system"), { status: 404 });
    await renderArticle(
      {
        entry_type: "npc",
        stats: { system: "dnd5e", schema_version: 1, values: { armor_class: 16 }, visibility: "gm" },
      },
      { campaign: LINKED_CAMPAIGN, schemaRejection: notFound }
    );

    expect(await screen.findByText("Stat block")).toBeInTheDocument();
    expect(
      screen.queryByText("Stat labels unavailable: couldn't load the game-system schema.")
    ).not.toBeInTheDocument();
  });

  it("renders the typed editor for a GM editing an npc with a linked schema", async () => {
    await renderArticle(
      { entry_type: "npc", stats: null },
      { campaign: LINKED_CAMPAIGN, schema: SCHEMA, mode: "edit" }
    );

    expect(await screen.findByRole("button", { name: "Save stat block" })).toBeInTheDocument();
    expect(screen.getByRole("spinbutton", { name: "Armor Class" })).toBeInTheDocument();
  });

  it("stacks the infobox below the article on narrow viewports (#376)", async () => {
    const { container } = await renderArticle({ entry_type: "npc" });

    const article = container.querySelector("article");
    const wrapper = article.parentElement;
    expect(wrapper.className).toContain("flex-col");
    expect(wrapper.className).toContain("lg:flex-row");

    // The infobox aside is the only element with this sticky combination.
    const infobox = container.querySelector(".sticky.top-6");
    expect(infobox.className).toContain("w-full");
    expect(infobox.className).toContain("lg:w-64");
  });

  it("renders the character timeline exactly once (#379)", async () => {
    await renderArticle({
      entry_type: "npc",
      timeline_events: [
        {
          id: "ev-1",
          title: "Swore the oath at Greywater",
          details: "In front of the whole village.",
          visibility: "public",
          related_entry_id: null,
          session_id: null,
          milestone_id: null,
        },
      ],
    });

    // It used to render twice: a cramped infobox row and the full section.
    expect(screen.getAllByText("Swore the oath at Greywater")).toHaveLength(1);
    expect(screen.getByText("Character Timeline")).toBeInTheDocument();
    expect(screen.queryByText("Timeline")).not.toBeInTheDocument();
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

describe("WikiArticle — history failures stay in the history panel (#395)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("keeps the article on screen when the edit history cannot be read", async () => {
    campaignsApi.fetchLoreVersions.mockRejectedValue(new Error("500 Internal Server Error"));
    await renderArticle();

    await userEvent.click(screen.getByRole("button", { name: "History" }));

    expect(await screen.findByText(/couldn't load the edit history/i)).toBeInTheDocument();
    // The whole page used to be replaced by a bare red string.
    expect(screen.getByRole("heading", { name: "Mira the Merchant" })).toBeInTheDocument();
    expect(screen.getByText("A trader in the market district.")).toBeInTheDocument();
    // ...and it does not also claim there is no history.
    expect(screen.queryByText("No edit history yet.")).not.toBeInTheDocument();
  });

  it("keeps the article on screen when a restore fails", async () => {
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    campaignsApi.fetchLoreVersions.mockResolvedValue([
      {
        id: "version-1",
        created_at: "2026-04-01T12:00:00Z",
        entry_type: "npc",
        title: "Mira",
        pronouns: null,
        body: "An older bio.",
        sidebar_fields: [],
        timeline_events: [],
        player_private_notes: null,
      },
    ]);
    campaignsApi.updateLoreEntry.mockRejectedValue(new Error("Someone else edited this"));
    await renderArticle();

    await userEvent.click(screen.getByRole("button", { name: "History" }));
    await userEvent.click(await screen.findByRole("button", { name: "Restore" }));

    expect(await screen.findByText(/couldn't restore that version/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Mira the Merchant" })).toBeInTheDocument();
    // The version list is still there to try again.
    expect(screen.getByRole("button", { name: "Restore" })).toBeInTheDocument();
    confirmSpy.mockRestore();
  });
});

describe("WikiArticle — search and the complete tree (#396)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("offers a search box in the rail that queries the backend", async () => {
    await renderArticle();

    campaignsApi.fetchLoreEntriesPage.mockResolvedValue({
      items: [{ id: "entry-999", entry_type: "settlement", title: "Karrowmoor" }],
      total: 1,
    });
    await userEvent.type(screen.getByRole("searchbox", { name: /search the wiki/i }), "karrow");

    const hit = await screen.findByRole("link", { name: "Karrowmoor" });
    expect(hit).toHaveAttribute("href", "/campaigns/campaign-1/wiki/entry-999");
    expect(campaignsApi.fetchLoreEntriesPage).toHaveBeenLastCalledWith(
      "campaign-1",
      expect.objectContaining({ search: "karrow" }),
    );
  });

  // The rail used to call the unpaginated list, which the backend caps at 200 —
  // so a campaign with more articles than that had a rail that simply stopped.
  it("shows every article past the backend's 200-entry page", async () => {
    // 30s, not the 15s default: this renders 250 entries and drives a real
    // userEvent click, and the CI runner is roughly 4x slower than a dev
    // machine (#684). It timed out under contention on a docs-only PR, which
    // is a flake rather than a signal. Same override WikiDraftReview uses.
    const page = (start, count) =>
      Array.from({ length: count }, (_, i) => ({
        id: `entry-${start + i}`,
        entry_type: "npc",
        title: `NPC ${String(start + i).padStart(3, "0")}`,
      }));

    await renderArticle({}, { entriesPage: { items: page(0, 200), total: 250 } });
    expect(screen.queryByRole("link", { name: "NPC 230" })).not.toBeInTheDocument();

    campaignsApi.fetchLoreEntriesPage.mockResolvedValueOnce({ items: page(200, 50), total: 250 });
    await userEvent.click(screen.getByRole("button", { name: "Load more (200 of 250)" }));

    expect(await screen.findByRole("link", { name: "NPC 230" })).toBeInTheDocument();
    expect(campaignsApi.fetchLoreEntriesPage).toHaveBeenLastCalledWith(
      "campaign-1",
      expect.objectContaining({ offset: 200 }),
    );
  }, 30000);

  it("keeps the article on screen when loading more articles fails", async () => {
    const page = (start, count) =>
      Array.from({ length: count }, (_, i) => ({
        id: `entry-${start + i}`,
        entry_type: "npc",
        title: `NPC ${String(start + i).padStart(3, "0")}`,
      }));

    await renderArticle({}, { entriesPage: { items: page(0, 200), total: 250 } });

    campaignsApi.fetchLoreEntriesPage.mockRejectedValueOnce(new Error("500"));
    await userEvent.click(screen.getByRole("button", { name: "Load more (200 of 250)" }));

    expect(await screen.findByText(/couldn't load more articles/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Mira the Merchant" })).toBeInTheDocument();
  });
});

// #377 — "Check for link suggestions" with nothing to suggest did nothing
// visible at all, which is what a button wired to nothing looks like.
describe("WikiArticle — checking for link suggestions", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("says so when a check finds nothing", async () => {
    // The only other article is this one, which never suggests itself.
    await renderArticle({}, { mode: "edit" });

    await userEvent.click(
      await screen.findByRole("button", { name: "Check for link suggestions" })
    );

    expect(await screen.findByText("No link suggestions found.")).toBeInTheDocument();
  });

  it("shows the suggestions themselves when there are any", async () => {
    const other = {
      id: "entry-2",
      entry_type: "settlement",
      title: "the market district",
      aliases: [],
    };
    await renderArticle(
      {},
      { mode: "edit", entriesPage: { items: [buildEntry(), other], total: 2 } }
    );

    await userEvent.click(
      await screen.findByRole("button", { name: "Check for link suggestions" })
    );

    expect(await screen.findByText(/Link suggestions \(1\)/)).toBeInTheDocument();
    expect(screen.queryByText("No link suggestions found.")).not.toBeInTheDocument();
  });

  it("forgets a 'nothing found' answer once the body changes", async () => {
    await renderArticle({}, { mode: "edit" });

    await userEvent.click(
      await screen.findByRole("button", { name: "Check for link suggestions" })
    );
    await screen.findByText("No link suggestions found.");

    await userEvent.type(
      screen.getByDisplayValue("A trader in the market district."),
      "!",
    );

    expect(screen.queryByText("No link suggestions found.")).not.toBeInTheDocument();
  });
});

// #382 — `/edit` for someone who may not edit rendered the read view with no
// comment at all, so the URL simply appeared not to work.
describe("WikiArticle — the edit URL for a non-editor (#382)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "player-9", is_admin: false, display_name: "Player" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  const PLAYER_MEMBERS = [
    { user_id: "user-1", role: "gm", display_name: "GM" },
    { user_id: "player-9", role: "player", display_name: "Player" },
  ];

  it("says why, and still shows the article", async () => {
    await renderArticle(
      { can_edit: false, can_edit_relationships: false, can_view_private_notes: false },
      { mode: "edit", members: PLAYER_MEMBERS },
    );

    expect(
      screen.getByText(/You can read this article but not edit it/),
    ).toBeInTheDocument();
    // The read view, not an empty page or a redirect.
    expect(screen.getByText("A trader in the market district.")).toBeInTheDocument();
    expect(screen.queryByText("Editing article")).not.toBeInTheDocument();
  });

  it("says nothing of the sort to someone who can edit", async () => {
    await renderArticle({ can_edit: true }, { mode: "edit" });

    expect(
      screen.queryByText(/You can read this article but not edit it/),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Editing article")).toBeInTheDocument();
  });

  it("says nothing of the sort on the read URL", async () => {
    await renderArticle({ can_edit: false }, { members: PLAYER_MEMBERS });

    expect(
      screen.queryByText(/You can read this article but not edit it/),
    ).not.toBeInTheDocument();
  });
});

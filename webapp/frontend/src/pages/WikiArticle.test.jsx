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
  createRelationship: vi.fn(),
  updateRelationship: vi.fn(),
  deleteRelationship: vi.fn(),
  replaceLoreOwners: vi.fn(),
  updateLoreEntry: vi.fn(),
  uploadLoreImage: vi.fn(),
  importLoreImageFromUrl: vi.fn(),
  deleteLoreImage: vi.fn(),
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

// This page is edit-only now (WIKI-3's read view moved to `wiki/Article.jsx`,
// lane 8 PR P2) — `renderArticle` always renders the edit form (or the
// denial message, when the entry says `can_edit: false`).
async function renderArticle(entryOverrides = {}, { members, campaign, schema, schemaRejection, entriesPage } = {}) {
  const entry = buildEntry(entryOverrides);
  campaignsApi.fetchCampaign.mockResolvedValue(campaign ?? { id: "campaign-1", name: "Campaign One" });
  campaignsApi.fetchLoreEntry.mockResolvedValue({ entry, relationships: [], sessions: [] });
  campaignsApi.fetchLoreEntriesPage.mockResolvedValue(entriesPage ?? { items: [entry], total: 1 });
  campaignsApi.fetchMembers.mockResolvedValue(
    members ?? [{ user_id: "user-1", role: "gm", display_name: "GM" }]
  );
  campaignsApi.fetchMilestones.mockResolvedValue([]);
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
      <WikiArticle />
    </MemoryRouter>
  );

  await screen.findByRole("heading", { name: entry.title });
  return { entry, container };
}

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

    expect((await screen.findAllByText("Stat block")).length).toBeGreaterThan(0);
    // Labels come from the schema once it loads; values render regardless.
    await waitFor(() => expect(screen.getAllByText("Armor Class").length).toBeGreaterThan(0));
    expect(screen.getAllByText("16").length).toBeGreaterThan(0);
    expect(screen.getAllByText("Large").length).toBeGreaterThan(0);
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
    expect(screen.getAllByText("armor_class").length).toBeGreaterThan(0);
    expect(screen.getAllByText("16").length).toBeGreaterThan(0);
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

    expect((await screen.findAllByText("Stat block")).length).toBeGreaterThan(0);
    expect(
      screen.queryByText("Stat labels unavailable: couldn't load the game-system schema.")
    ).not.toBeInTheDocument();
  });

  it("renders the typed editor for a GM editing an npc with a linked schema", async () => {
    await renderArticle({ entry_type: "npc", stats: null }, { campaign: LINKED_CAMPAIGN, schema: SCHEMA });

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
});

// Relationships and ownership stay editable here until P3's block-aware
// editor folds them in — losing them between P2 and P3 would be a real
// regression in what a GM can do without leaving the article.
describe("WikiArticle — relationships and ownership are still editable (no P2/P3 gap)", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "user-1", is_admin: false, display_name: "GM" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("lets a GM add a relationship from the editor", async () => {
    campaignsApi.createRelationship.mockResolvedValue({});
    await renderArticle({ can_edit_relationships: true });

    expect(await screen.findByText("Relationships")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "+ Add relationship" }));
    expect(screen.getByRole("button", { name: "Add relationship" })).toBeInTheDocument();
  });

  it("lets a GM manage a player character's owners from the editor", async () => {
    campaignsApi.fetchLoreOwners.mockResolvedValue([]);
    await renderArticle({ entry_type: "player_character" });

    expect(await screen.findByText("Character Owners")).toBeInTheDocument();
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
    await renderArticle();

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
    await renderArticle({}, { entriesPage: { items: [buildEntry(), other], total: 2 } });

    await userEvent.click(
      await screen.findByRole("button", { name: "Check for link suggestions" })
    );

    expect(await screen.findByText(/Link suggestions \(1\)/)).toBeInTheDocument();
    expect(screen.queryByText("No link suggestions found.")).not.toBeInTheDocument();
  });

  it("forgets a 'nothing found' answer once the body changes", async () => {
    await renderArticle();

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
// comment at all, so the URL simply appeared not to work. Since lane 8 PR P2
// this page is edit-only (the read view is `wiki/Article.jsx`), so a denied
// reader gets a short message and a way back, not a second copy of the page.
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

  it("says why, without a second copy of the article", async () => {
    campaignsApi.fetchCampaign.mockResolvedValue({ id: "campaign-1", name: "Campaign One" });
    campaignsApi.fetchLoreEntry.mockResolvedValue({
      entry: buildEntry({ can_edit: false, can_edit_relationships: false, can_view_private_notes: false }),
      relationships: [],
      sessions: [],
    });
    campaignsApi.fetchLoreEntriesPage.mockResolvedValue({ items: [buildEntry()], total: 1 });
    campaignsApi.fetchMembers.mockResolvedValue(PLAYER_MEMBERS);
    campaignsApi.fetchMilestones.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystemSchema.mockRejectedValue(new Error("No stat schema for this game system"));
    const { fetchSessions } = await import("../api/sessions.js");
    fetchSessions.mockResolvedValue([]);

    render(
      <MemoryRouter>
        <WikiArticle />
      </MemoryRouter>
    );

    expect(await screen.findByText(/You can read this article but not edit it/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Back to the article" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/entry-1",
    );
    // Not the editor's form, and not a second read view either.
    expect(screen.queryByText("Editing article")).not.toBeInTheDocument();
    expect(screen.queryByText("A trader in the market district.")).not.toBeInTheDocument();
  });

  it("says nothing of the sort to someone who can edit", async () => {
    await renderArticle({ can_edit: true });

    expect(
      screen.queryByText(/You can read this article but not edit it/),
    ).not.toBeInTheDocument();
    expect(screen.getByText("Editing article")).toBeInTheDocument();
  });
});

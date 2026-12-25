/**
 * Front — the wiki's front page (WIKI-1, lane 8 PR P1, #734).
 *
 * Replaces `WikiFront.test.jsx` (deleted with the page it tested).
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Front from "./Front.jsx";
import { searchCampaign } from "../../api/search.js";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
  fetchMembers: vi.fn(),
  fetchWikiRecent: vi.fn(),
  fetchWikiHealth: vi.fn(),
  fetchLoreProposals: vi.fn(),
  fetchRelationshipProposals: vi.fn(),
  fetchLoreSuggestions: vi.fn(),
}));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const contentPacks = vi.hoisted(() => ({ fetchReferenceEntry: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

vi.mock("../../api/sessions.js", () => sessionsApi);
// A rules hit opens in place (#1033), and reads its entry to do it.
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...contentPacks,
}));
vi.mock("../../api/parties.js", () => ({ fetchParties: vi.fn(() => Promise.resolve([])) }));

vi.mock("../../api/search.js", () => ({
  searchCampaign: vi.fn().mockResolvedValue({ items: [] }),
}));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1" }) };
});

const PLAYER = { user_id: "u-priya", my_role: "player" };
const GM = { user_id: "u-dana", my_role: "gm" };

const entry = (over = {}) => ({
  id: "e1",
  title: "Odile Marsh",
  entry_type: "npc",
  pronouns: "she/her",
  summary: "A Tidewatch surveyor.",
  unidentified: false,
  player_title: null,
  session_appearance_ids: [],
  ...over,
});

function setup({
  role = PLAYER,
  entries = [entry()],
  sessions = [],
  members = [],
  recent = { items: [] },
  proposals = [],
  relProposals = [],
  health = { wanted: [], unlinked_mentions: [], possible_duplicates: [], orphans: [], stale: [] },
} = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", ...role }]);
  api.fetchLoreEntriesPage.mockResolvedValue({ items: entries, total: entries.length });
  api.fetchMembers.mockResolvedValue(members);
  sessionsApi.fetchSessions.mockResolvedValue(sessions);
  api.fetchWikiRecent.mockResolvedValue(recent);
  api.fetchWikiHealth.mockResolvedValue(health);
  api.fetchLoreProposals.mockResolvedValue(proposals);
  api.fetchRelationshipProposals.mockResolvedValue(relProposals);
  api.fetchLoreSuggestions.mockResolvedValue([]);

  render(
    <MemoryRouter>
      <Front />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  sessionsApi.fetchSessions.mockResolvedValue([]);
});

describe("Front — loading, error and empty", () => {
  it("shows a loading state before the core fetch answers", () => {
    api.fetchCampaigns.mockReturnValue(new Promise(() => {}));
    api.fetchLoreEntriesPage.mockReturnValue(new Promise(() => {}));
    api.fetchMembers.mockReturnValue(new Promise(() => {}));
    render(
      <MemoryRouter>
        <Front />
      </MemoryRouter>,
    );
    expect(screen.getByText(/Loading the wiki/)).toBeInTheDocument();
  });

  it("says the wiki did not load, with a way to try again", async () => {
    api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", ...PLAYER }]);
    api.fetchLoreEntriesPage.mockRejectedValue(new Error("network down"));
    api.fetchMembers.mockResolvedValue([]);
    render(
      <MemoryRouter>
        <Front />
      </MemoryRouter>,
    );
    expect(await screen.findByText("The wiki didn’t load")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("says nothing is written yet, with no group list", async () => {
    setup({ entries: [] });
    expect(await screen.findByText(/Nothing written yet/)).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Browse by group" })).not.toBeInTheDocument();
  });

  it("offers to write the first page only to a GM", async () => {
    setup({ role: GM, entries: [] });
    expect(await screen.findByRole("link", { name: /Write the first page/ })).toBeInTheDocument();
  });
});

describe("Front — a populated wiki", () => {
  it("counts each group's pages under Browse by group", async () => {
    setup({
      entries: [
        entry({ id: "e1", entry_type: "npc" }),
        entry({ id: "e2", title: "Kettlebridge", entry_type: "settlement" }),
        entry({ id: "e3", title: "The split-key", entry_type: "artifact" }),
      ],
    });
    await screen.findByRole("heading", { name: "Browse by group" });
    const groups = screen.getByRole("navigation", { name: "Browse by group" });
    expect(groups).toHaveTextContent(/People\s*1/);
    expect(groups).toHaveTextContent(/Places\s*1/);
    expect(groups).toHaveTextContent(/Things\s*1/);
    expect(groups).toHaveTextContent(/Events\s*0/);
  });

  it("gives every type a place under Browse by group: quests go to the quest log (#1020)", async () => {
    setup({
      entries: [
        entry({ id: "e1", title: "The Tidewatch Ledger", entry_type: "quest" }),
        entry({ id: "e2", title: "The Drowned Halls", entry_type: "historical_event" }),
        entry({ id: "e3", title: "Odile's creature", entry_type: "creature" }),
      ],
    });
    await screen.findByRole("heading", { name: "Browse by group" });
    const groups = screen.getByRole("navigation", { name: "Browse by group" });
    expect(within(groups).getByRole("link", { name: /Quests\s*1/ })).toHaveAttribute("href", "/campaigns/campaign-1/wiki/quests");
    expect(groups).toHaveTextContent(/Events\s*1/);
    expect(groups).toHaveTextContent(/Lore\s*1/);
  });

  it("shows nobody the GM's fold", async () => {
    setup({ role: PLAYER });
    await screen.findByRole("heading", { name: "Browse by group" });
    expect(screen.queryByText(/Waiting for you/)).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Wiki health" })).not.toBeInTheDocument();
  });

  it("shows the GM Waiting for you and Wiki health", async () => {
    setup({
      role: GM,
      proposals: [{ id: "p1", title: "Surveyor Marsh", summary: "A Tidewatch surveyor on the coast road." }],
      health: { wanted: ["A"], unlinked_mentions: [], possible_duplicates: ["B"], orphans: ["C"], stale: [] },
    });
    expect(await screen.findByText("Waiting for you · 1")).toBeInTheDocument();
    expect(screen.getByText("Surveyor Marsh")).toBeInTheDocument();
    expect(await screen.findByText(/1 wanted/)).toBeInTheDocument();
    // Singular nouns, not "1 orphans"/"1 possible duplicates" (the plural
    // helper from utils/when.js).
    expect(screen.getByText(/1 orphan\b/)).toBeInTheDocument();
    expect(screen.getByText(/1 possible duplicate\b/)).toBeInTheDocument();
  });

  it("pluralises Wiki health's counts", async () => {
    setup({
      role: GM,
      health: { wanted: [], unlinked_mentions: [], possible_duplicates: ["a", "b"], orphans: ["a", "b"], stale: [] },
    });
    expect(await screen.findByText(/2 orphans/)).toBeInTheDocument();
    expect(screen.getByText(/2 possible duplicates/)).toBeInTheDocument();
  });

  it("drops the review link from Waiting for you when nothing is waiting", async () => {
    setup({ role: GM });
    await screen.findByText("Waiting for you · 0");
    expect(screen.getByText("Nothing waiting.")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /Review them/ })).not.toBeInTheDocument();
  });

  it("lists people the party has appeared with, most recent session first", async () => {
    setup({
      sessions: [
        { id: "s1", number: 1 },
        { id: "s2", number: 2 },
      ],
      entries: [
        entry({ id: "e1", title: "Odile Marsh", entry_type: "npc", session_appearance_ids: ["s1"] }),
        entry({ id: "e2", title: "Garrow", entry_type: "npc", session_appearance_ids: ["s2"] }),
        // A player character never appears in "people met" (it's the party itself).
        entry({ id: "e3", title: "Ossian Vale", entry_type: "player_character", session_appearance_ids: ["s2"] }),
      ],
    });
    const met = await screen.findByText("People you’ve met");
    const list = met.closest("section");
    expect(list).toHaveTextContent("Garrow");
    expect(list).toHaveTextContent("Odile Marsh");
    expect(list).not.toHaveTextContent("Ossian Vale");
    // Garrow (session 2) reads before Odile Marsh (session 1).
    expect(list.textContent.indexOf("Garrow")).toBeLessThan(list.textContent.indexOf("Odile Marsh"));
  });

  it("marks a GM-only line in Recent changes", async () => {
    setup({
      members: [{ user_id: "u-dana", display_name: "Dana" }],
      recent: {
        items: [
          {
            id: "c1",
            kind: "updated",
            lore_entry_id: "e1",
            title: "Mercy Adlam",
            actor_id: "u-dana",
            session_id: null,
            created_at: new Date().toISOString(),
            is_gm_only: true,
          },
        ],
      },
    });
    const row = await screen.findByText("Mercy Adlam");
    expect(row.closest("li")).toHaveTextContent("GMs only");
  });
});

describe("Front — a deleted page in Recent changes", () => {
  it("says it was deleted and links to Deleted pages", async () => {
    setup({
      members: [{ user_id: "u-dana", display_name: "Dana" }],
      recent: {
        items: [{ id: "c2", kind: "deleted", lore_entry_id: "e9", title: "Old Mill", actor_id: "u-dana", created_at: new Date().toISOString(), is_gm_only: true }],
      },
    });
    const link = await screen.findByRole("link", { name: "Old Mill" });
    expect(link.getAttribute("href")).toMatch(/\/wiki\/deleted$/);
    expect(link.closest("li")).toHaveTextContent("Dana deleted it");
  });
});

describe("Front — search", () => {
  it("searches the wiki and the rules, not the app bar's wider box", async () => {
    setup();
    await screen.findByRole("heading", { name: "Browse by group" });
    expect(screen.getByRole("searchbox", { name: "Search the wiki and the rules" })).toBeInTheDocument();
  });
});

/* The wiki's own box, and the page of results behind it (#1033). */
describe("Front — the box's results lead to the page", () => {
  const page = (n) => ({
    id: `w${n}`,
    kind: "wiki",
    title: `Tidemark ${n}`,
    line: "location · on the tidal road",
    href: `/campaigns/campaign-1/wiki/w${n}`,
  });
  const RULE = { id: "r1", kind: "rule", title: "Tidal Surge", line: "hazard 3 · the water rises", href: null };

  afterEach(() => {
    searchCampaign.mockResolvedValue({ items: [] });
  });

  async function typed(text = "tide") {
    searchCampaign.mockResolvedValue({
      q: text,
      items: [...[0, 1, 2, 3, 4].map(page), RULE],
      total: 13,
      by_kind: { wiki: 12, rule: 1 },
    });
    setup();
    await screen.findByRole("heading", { name: "Browse by group" });
    await userEvent.type(screen.getByRole("searchbox", { name: "Search the wiki and the rules" }), text);
    return screen.findByRole("dialog", { name: "Search results" });
  }

  it("shows three of a kind, then All N in Wiki; See all means the wiki and the rules", async () => {
    const panel = await typed();
    expect(await within(panel).findByRole("link", { name: "All 12 in Wiki" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/search?q=tide&kind=wiki",
    );
    expect(within(panel).getByRole("link", { name: "See all 13 results" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/search?q=tide&kind=wiki%2Crule",
    );
    expect(within(panel).getAllByRole("button", { name: /Tidemark/ })).toHaveLength(3);
  });

  it("a rule opens in place, named for the rule", async () => {
    contentPacks.fetchReferenceEntry.mockResolvedValue({
      id: "r1",
      name: "Tidal Surge",
      kind: "hazard",
      level: 3,
      summary: "The water rises a foot a round.",
    });
    const panel = await typed();
    await userEvent.click(await within(panel).findByRole("button", { name: /Tidal Surge/ }));
    const preview = await screen.findByRole("dialog", { name: "Tidal Surge" });
    expect(await within(preview).findByText("The water rises a foot a round.")).toBeInTheDocument();
    expect(contentPacks.fetchReferenceEntry).toHaveBeenCalledWith("r1", { campaignId: "campaign-1" });
  });
});

/**
 * Article — a wiki page's read view (WIKI-3, lane 8 PR P2, #734).
 *
 * The body renders exactly the `text` the server already filtered — these
 * tests never filter a GM block themselves, they just assert the mock's
 * `text` (a GM's copy vs. Priya's) is the difference, matching how the real
 * server answers `?as_user=`.
 */

import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { HOSTILE, expectInert } from "../../wiki/inert.js";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { AuthContext } from "../../hooks/authContext.js";
import Article from "./Article.jsx";

const api = vi.hoisted(() => ({
  fetchLoreEntry: vi.fn(),
  fetchLoreDraft: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntryCustody: vi.fn(),
  undeleteLoreEntry: vi.fn(),
  fetchCampaigns: vi.fn(),
  updateLoreAlias: vi.fn(),
  deleteLoreAlias: vi.fn(),
}));
const sheetsApi = vi.hoisted(() => ({ createSheet: vi.fn() }));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));
const foundryApi = vi.hoisted(() => ({ fetchFoundry: vi.fn(), fetchPushStatus: vi.fn(), pushToFoundry: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));
vi.mock("../../api/sessions.js", () => sessionsApi);
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheetsApi }));
vi.mock("../../api/discussions.js", () => discussionsApi);
vi.mock("../../api/foundry.js", () => foundryApi);
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), fetchPageMarkers: vi.fn(() => Promise.resolve([])) }));

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => globalThis.__routeParams ?? { id: "campaign-1", entryId: "entry-1" } };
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

function mockArticle({ text, viewingAs = null, entry = {}, links = [] } = {}) {
  api.fetchLoreEntry.mockResolvedValue({
    entry: { ...ENTRY, text, ...entry },
    relationships: [],
    sessions: [],
    viewing_as: viewingAs,
    mentioned_in: [],
    links,
    references: [],
  });
}

function setup({ role = GM_ROLE, text = GM_TEXT, members = [{ user_id: "u-dana", role: "gm", display_name: "Dana Whitlock" }], entry = {}, links = [], at = null } = {}) {
  api.fetchCampaigns.mockResolvedValue([role]);
  api.fetchMembers.mockResolvedValue(members);
  api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft"), { status: 404 }));
  api.fetchLoreEntryCustody.mockResolvedValue([]);
  sessionsApi.fetchSessions.mockResolvedValue([]);
  discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
  mockArticle({ text, entry, links });

  if (at) {
    return render(
      <MemoryRouter initialEntries={[at]}>
        <Routes>
          <Route path="/campaigns/:id/wiki/:entryId" element={<Article />} />
        </Routes>
      </MemoryRouter>,
    );
  }
  return render(
    <MemoryRouter>
      <Article />
    </MemoryRouter>,
  );
}

const PAIRED = { world: { world_title: "W", system_id: "pf2e" }, world_system_mismatch: null, can_send: true, can_send_journal: true };

beforeEach(() => {
  vi.clearAllMocks();
  foundryApi.fetchFoundry.mockResolvedValue({ world: null, world_system_mismatch: null, can_send: false });
  foundryApi.fetchPushStatus.mockResolvedValue({ linked: false, last_pushed_at: null, command: null });
});

describe("a draft whose stat block the sheet didn't take in full (#1710)", () => {
  it("names what was left out", async () => {
    const at = { pathname: "/campaigns/campaign-1/wiki/entry-1", state: { statsLeftOut: ["Speed", "AC"] } };
    setup({ at });
    expect(await screen.findByText("Part of the stat block wasn’t saved")).toBeInTheDocument();
    expect(screen.getByText(/no longer fit this page’s sheet: Speed, AC\./)).toBeInTheDocument();
  });
});

describe("Article — Facts in the margin (D296)", () => {
  beforeEach(() => {
    globalThis.__routeParams = { id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22", entryId: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11" };
  });
  afterEach(() => {
    delete globalThis.__routeParams;
  });
  const WALL = "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11";
  const CAMP = "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22";

  it("links a fact's name the page resolved for this reader, and leaves the rest as words", async () => {
    setup({
      text: PLAYER_TEXT,
      entry: { sidebar_fields: [{ label: "Seen at", value: "[[The sea wall|the wall]] by [[Elsewhere|a place]]" }] },
      links: [
        { title: "The sea wall", state: "page", entry_id: WALL },
        { title: "Elsewhere", state: "wanted", entry_id: null },
      ],
    });
    const wall = await screen.findByRole("link", { name: "the wall" });
    expect(wall.getAttribute("href")).toBe(`/campaigns/${CAMP}/wiki/${WALL}`);
    expect(screen.queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent("[[");
  });

  it("draws nothing a member typed in a fact as an image or a link", async () => {
    setup({
      text: PLAYER_TEXT,
      entry: { sidebar_fields: [{ label: "Seen at", value: HOSTILE }] },
      links: [{ title: "The sea wall", state: "page", entry_id: WALL }],
    });
    await screen.findByRole("link", { name: "the wall" });
    expectInert(document.querySelector(".leaf__facts"));
  });
});

describe("Article — GM block visibility (never filtered client-side)", () => {
  it("shows Dana's GM block, hatched and labelled", async () => {
    setup({ role: GM_ROLE, text: GM_TEXT });

    expect(await screen.findByRole("heading", { name: "Odile Marsh" })).toBeInTheDocument();
    expect(screen.getByText("She is secretly loyal to the Tidewatch.")).toBeInTheDocument();
    expect(screen.getByText(/GMs only/)).toBeInTheDocument();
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
    expect(screen.getAllByText(/GMs only/)).toHaveLength(1);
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
    expect(screen.queryByText(/GMs only/)).not.toBeInTheDocument();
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

    expect(await screen.findByText("This page isn’t shared with you")).toBeInTheDocument();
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

  it("shows no link to a sheet on a page with none", async () => {
    openArticle({ sheet: null });
    await screen.findByRole("heading", { name: "Odile Marsh" });
    expect(screen.queryByRole("link", { name: /open the sheet/i })).not.toBeInTheDocument();
  });
});

describe("Article — Make a sheet (lane 11 PR 10, IS-426)", () => {
  const Where = () => <p data-testid="where">{useLocation().pathname}</p>;

  function openArticle({ entry, role = GM_ROLE, members = [], userId = "u-dana" }) {
    api.fetchCampaigns.mockResolvedValue([role]);
    api.fetchMembers.mockResolvedValue(members);
    api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("No draft"), { status: 404 }));
    api.fetchLoreEntryCustody.mockResolvedValue([]);
    sessionsApi.fetchSessions.mockResolvedValue([]);
    discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
    mockArticle({ text: PLAYER_TEXT, entry: { sheet: null, ...entry } });
    return render(
      <AuthContext.Provider value={{ user: { id: userId } }}>
        <MemoryRouter>
          <Article />
          <Where />
        </MemoryRouter>
      </AuthContext.Provider>,
    );
  }

  it("offers a GM Make a sheet on a person's page, and opens the sheet it makes", async () => {
    sheetsApi.createSheet.mockResolvedValue({ id: "sheet-1" });
    openArticle({ entry: {} });
    await userEvent.click(await screen.findByRole("button", { name: "Make a sheet" }));
    expect(sheetsApi.createSheet).toHaveBeenCalledWith("campaign-1", "entry-1", {});
    await waitFor(() => expect(screen.getByTestId("where")).toHaveTextContent("/campaigns/campaign-1/wiki/entry-1/sheet"));
  });

  it("offers a character's player Make a sheet on that character's page, and nobody else who is not a GM", async () => {
    const entry = { entry_type: "player_character", title: "Ossian Vale" };
    const mine = [{ user_id: "u-priya", display_name: "Priya", characters: [{ id: "c-1", lore_entry_id: "entry-1" }] }];
    const { unmount } = openArticle({ entry, role: PLAYER_ROLE, members: mine, userId: "u-priya" });
    expect(await screen.findByRole("button", { name: "Make a sheet" })).toBeInTheDocument();
    unmount();
    openArticle({ entry, role: PLAYER_ROLE, members: mine, userId: "u-tomas" });
    await screen.findByRole("heading", { name: "Ossian Vale" });
    expect(screen.queryByRole("button", { name: /make a sheet/i })).not.toBeInTheDocument();
  });

  it("offers nothing on a page whose kind has no sheet, or that already has one", async () => {
    const { unmount } = openArticle({ entry: { entry_type: "settlement", title: "Kettlebridge" } });
    await screen.findByRole("heading", { name: "Kettlebridge" });
    expect(screen.queryByRole("button", { name: /make a sheet/i })).not.toBeInTheDocument();
    unmount();
    openArticle({ entry: { sheet: { id: "sheet-1", entity_kind: "creature", status: "active", can_edit: true } } });
    await screen.findByRole("link", { name: "Open the sheet" });
    expect(screen.queryByRole("button", { name: /make a sheet/i })).not.toBeInTheDocument();
  });

  it("says what the server said when it refuses, and offers Try again", async () => {
    sheetsApi.createSheet.mockRejectedValue(Object.assign(new Error("Only a GM or the character's player can make its sheet."), { status: 403 }));
    openArticle({ entry: {} });
    await userEvent.click(await screen.findByRole("button", { name: "Make a sheet" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only a GM or the character's player can make its sheet.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
describe("Article — Send to Foundry (#9, D343)", () => {
  it("is among a GM's actions on an NPC page of a paired world, and sends the page", async () => {
    foundryApi.fetchFoundry.mockResolvedValue(PAIRED);
    foundryApi.pushToFoundry.mockResolvedValue({ command: { id: "k", kind: "create_actor", status: "queued" }, delivery: "waiting" });
    setup();
    const button = await screen.findByRole("button", { name: "Send to Foundry: Odile Marsh" });
    await userEvent.click(button);
    expect(foundryApi.pushToFoundry).toHaveBeenCalledWith("campaign-1", {
      source_type: "lore_entry",
      source_id: "entry-1",
      source_index: 0,
    });
  });

  it("is on a creature page too", async () => {
    foundryApi.fetchFoundry.mockResolvedValue(PAIRED);
    setup({ entry: { entry_type: "creature", title: "Blackfen adder" } });
    expect(await screen.findByRole("button", { name: "Send to Foundry: Blackfen adder" })).toBeInTheDocument();
  });

  it("is on every other page type too, as a journal (#13, D362)", async () => {
    foundryApi.fetchFoundry.mockResolvedValue(PAIRED);
    foundryApi.pushToFoundry.mockResolvedValue({ command: { id: "k", kind: "create_journal", status: "queued" }, delivery: "waiting" });
    setup({ entry: { entry_type: "settlement", title: "The sea wall" } });
    const button = await screen.findByRole("button", { name: "Send to Foundry: The sea wall" });
    expect(screen.getByText("To Foundry\u2019s journals")).toBeInTheDocument();
    await userEvent.click(button);
    expect(foundryApi.pushToFoundry).toHaveBeenCalledWith("campaign-1", {
      source_type: "lore_entry",
      source_id: "entry-1",
      source_index: 0,
    });
  });

  it("is absent when no world is paired", async () => {
    setup();
    await screen.findByRole("button", { name: "More" });
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });

  it("is absent when the world runs another system", async () => {
    foundryApi.fetchFoundry.mockResolvedValue({ ...PAIRED, world_system_mismatch: { campaign: "pf2e", world: "dnd5e" }, can_send: false });
    setup();
    await screen.findByRole("button", { name: "More" });
    await waitFor(() => expect(foundryApi.fetchFoundry).toHaveBeenCalled());
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
  });

  it("is still on a journal page when the world runs another system", async () => {
    foundryApi.fetchFoundry.mockResolvedValue({ ...PAIRED, world_system_mismatch: { campaign: "pf2e", world: "dnd5e" }, can_send: false });
    setup({ entry: { entry_type: "settlement", title: "The sea wall" } });
    expect(await screen.findByRole("button", { name: "Send to Foundry: The sea wall" })).toBeInTheDocument();
  });

  it("is not drawn for a player", async () => {
    foundryApi.fetchFoundry.mockResolvedValue(PAIRED);
    setup({ role: PLAYER_ROLE, text: PLAYER_TEXT });
    await screen.findByText("Odile surveys the coast.");
    expect(screen.queryByRole("button", { name: /to Foundry/ })).not.toBeInTheDocument();
    expect(foundryApi.fetchFoundry).not.toHaveBeenCalled();
  });
});

describe("Article — Formerly (#1377)", () => {
  const FORMER = [{ id: "a1", name: "Odile Vance", start_session_id: null, end_session_id: null }];

  it("shows a player the former names the server sent, and no controls", async () => {
    setup({ role: PLAYER_ROLE, text: PLAYER_TEXT, entry: { former_names: FORMER } });
    expect(await screen.findByRole("heading", { name: "Formerly" })).toBeInTheDocument();
    expect(screen.getByText("Odile Vance")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Forget this name" })).not.toBeInTheDocument();
  });

  it("has no Formerly row when there are none", async () => {
    setup({ role: PLAYER_ROLE, text: PLAYER_TEXT, entry: { former_names: [] } });
    await screen.findByText("Odile surveys the coast.");
    expect(screen.queryByRole("heading", { name: "Formerly" })).not.toBeInTheDocument();
  });

  it("tells a GM who knows, and saves a change of audience", async () => {
    api.updateLoreAlias.mockResolvedValue({});
    setup({ entry: { former_names: [{ ...FORMER[0], audience: null }] } });
    await userEvent.click(await screen.findByRole("button", { name: /Who knows “Odile Vance”/ }));
    await userEvent.click(screen.getByRole("radio", { name: /The party/ }));
    await waitFor(() => expect(api.updateLoreAlias).toHaveBeenCalledWith("campaign-1", "entry-1", "a1", { audience: { kind: "party" } }));
  });

  it("forgets a name only after asking", async () => {
    api.deleteLoreAlias.mockResolvedValue(null);
    setup({ entry: { former_names: [{ ...FORMER[0], audience: null }] } });
    await userEvent.click(await screen.findByRole("button", { name: "Forget this name" }));
    expect(api.deleteLoreAlias).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog", { name: /Forget “Odile Vance”/ });
    await userEvent.click(within(dialog).getByRole("button", { name: "Forget this name" }));
    await waitFor(() => expect(api.deleteLoreAlias).toHaveBeenCalledWith("campaign-1", "entry-1", "a1"));
    await waitFor(() => expect(screen.queryByRole("heading", { name: "Formerly" })).not.toBeInTheDocument());
  });
});

describe("Article — See it as, when the players didn't load (#1725)", () => {
  it("doesn't say there are none, and asks again the next time it is opened", async () => {
    setup();
    api.fetchMembers.mockRejectedValue(new Error("boom"));
    cleanup();
    render(
      <MemoryRouter>
        <Article />
      </MemoryRouter>,
    );
    const button = await screen.findByRole("button", { name: "See it as…" });
    api.fetchMembers.mockResolvedValue([{ user_id: "u-priya", role: "player", display_name: "Priya", characters: [] }]);
    await userEvent.click(button);
    expect(screen.queryByText("No other players at this table.")).toBeNull();
    expect(await screen.findByRole("menuitem", { name: "Priya" })).toBeInTheDocument();
  });
});

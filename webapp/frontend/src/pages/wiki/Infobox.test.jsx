/**
 * The page's infobox, as a reader sees it (#1279, D319 to D322).
 */

import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Article from "./Article.jsx";

const api = vi.hoisted(() => ({
  fetchLoreEntry: vi.fn(),
  fetchLoreDraft: vi.fn(),
  fetchMembers: vi.fn(),
  fetchLoreEntryCustody: vi.fn(),
  fetchCampaigns: vi.fn(),
}));
const sessionsApi = vi.hoisted(() => ({ fetchSessions: vi.fn() }));
const discussionsApi = vi.hoisted(() => ({ fetchTalkCounts: vi.fn(), fetchThreads: vi.fn() }));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sessions.js", () => sessionsApi);
vi.mock("../../api/discussions.js", () => discussionsApi);
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), fetchPageMarkers: vi.fn(() => Promise.resolve([])) }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1", entryId: "entry-1" }) };
});

const ENTRY = {
  id: "entry-1",
  entry_type: "npc",
  title: "Ysolde Marr",
  pronouns: "she/her",
  text: "Captain of the Tidewatch.",
  sidebar_fields: [],
  timeline_events: [],
  aliases: [],
  can_edit: false,
  unidentified: false,
};

function setup({ role = "gm", entry = {}, links = [] } = {}) {
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: role }]);
  api.fetchMembers.mockResolvedValue([]);
  api.fetchLoreDraft.mockRejectedValue(Object.assign(new Error("none"), { status: 404 }));
  api.fetchLoreEntryCustody.mockResolvedValue([]);
  sessionsApi.fetchSessions.mockResolvedValue([]);
  discussionsApi.fetchTalkCounts.mockResolvedValue({ about: { open: 0 } });
  api.fetchLoreEntry.mockResolvedValue({
    entry: { ...ENTRY, ...entry },
    relationships: [],
    sessions: [],
    viewing_as: null,
    mentioned_in: [],
    links,
    references: [],
  });
  return render(
    <MemoryRouter>
      <Article />
    </MemoryRouter>,
  );
}

const box = async () => screen.findByRole("group", { name: "Ysolde Marr: facts" });

beforeEach(() => vi.clearAllMocks());

describe("Article — the infobox", () => {
  it("shows the name in a bar that is not a heading, then the type", async () => {
    setup({ entry: { facts: { type_label: "NPC", suggested: [] } } });
    const b = await box();
    expect(within(b).getByText("Ysolde Marr")).toBeInTheDocument();
    expect(within(b).getByText("NPC")).toBeInTheDocument();
    expect(within(b).queryByRole("heading")).toBeNull();
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
  });

  it("orders suggested facts first, fills known ones with a link, then the other stored rows", async () => {
    setup({
      entry: {
        sidebar_fields: [
          { id: "1", label: "Odd one", value: "Kept", audience: { kind: "table" } },
          { id: "2", label: "Role", value: "Captain", audience: { kind: "table" } },
          { id: "3", label: "Status", value: "", audience: { kind: "table" } },
        ],
        facts: {
          type_label: "NPC",
          suggested: [
            { label: "Role", known: { value: "Wrong", source: "sheet" } },
            { label: "Status" },
            { label: "First met", known: { value: "Session 3 · The drowned bell", source: "sessions", href: "/sessions/s3" } },
          ],
        },
      },
    });
    const b = await box();
    const labels = within(b).getAllByRole("term").map((t) => t.textContent);
    expect(labels).toEqual(["Pronouns", "Role", "First met", "Odd one"]);
    expect(within(b).getByText("Captain")).toBeInTheDocument();
    expect(within(b).queryByText("Wrong")).toBeNull();
    expect(within(b).getByRole("link", { name: "Session 3 · The drowned bell" })).toHaveAttribute("href", "/sessions/s3");
    // The known value carries no note of where it came from (D322).
    expect(within(b).queryByText(/from sessions/i)).toBeNull();
  });

  it("moves pronouns out from under the title into the box", async () => {
    setup({ entry: { facts: { type_label: "NPC", suggested: [] } } });
    const b = await box();
    expect(within(b).getByText("she/her")).toBeInTheDocument();
    expect(screen.queryByText("(she/her)")).toBeNull();
  });

  it("shows only the title and the type when there is no picture and no fact", async () => {
    setup({ entry: { pronouns: null, facts: { type_label: "NPC", suggested: [{ label: "Role" }] } } });
    const b = await box();
    expect(within(b).queryByRole("term")).toBeNull();
    expect(b.querySelector("figure")).toBeNull();
  });

  it("shows the picture with its caption", async () => {
    setup({ entry: { image_url: "/api/media/ysolde.png", image_caption: "Ysolde at the harbour", facts: { type_label: "NPC", suggested: [] } } });
    const b = await box();
    expect(within(b).getByText("Ysolde at the harbour")).toBeInTheDocument();
  });

  it("shows the map instead when both are set, with the whole image if the thumbnail is not cut yet", async () => {
    setup({
      entry: {
        image_url: "/api/media/ysolde.png",
        image_caption: "Kettlebridge on the coast",
        image_map: { id: "m1", atlas_id: "a1", name: "The Saltmarsh Coast" },
        facts: { type_label: "Settlement", suggested: [] },
      },
    });
    const b = await box();
    expect(within(b).getByText("Map")).toBeInTheDocument();
    expect(within(b).getByText("Kettlebridge on the coast")).toBeInTheDocument();
    const open = within(b).getByRole("link", { name: "Open the map The Saltmarsh Coast" });
    expect(open).toHaveAttribute("href", "/campaigns/campaign-1/wiki/map?map=m1");
    const img = b.querySelector(".ib__map img");
    expect(img.getAttribute("src")).toBe("/api/campaigns/campaign-1/maps/m1/thumb");
    fireEvent.error(img);
    expect(b.querySelector(".ib__map img").getAttribute("src")).toBe("/api/campaigns/campaign-1/maps/m1/image");
  });

  it("shows a GMs-only fact to a GM with its tag, and nothing to a player whose copy left it out", async () => {
    const gm = { id: "g", label: "True allegiance", value: "The Saltborn", audience: { kind: "gm" } };
    const { unmount } = setup({ role: "gm", entry: { sidebar_fields: [gm], facts: { type_label: "NPC", suggested: [] } } });
    const b = await box();
    expect(within(b).getByText("GMs only")).toBeInTheDocument();
    unmount();
    setup({ role: "player", entry: { sidebar_fields: [], facts: { type_label: "NPC", suggested: [] } } });
    const p = await box();
    expect(within(p).queryByText("True allegiance")).toBeNull();
    expect(within(p).queryByText("GMs only")).toBeNull();
  });
  it("draws a fact that points at a page as a link, when the page's answer says the reader may open it", async () => {
    const ruler = { id: "r", label: "Ruler", value: "Findan Dagrasson", related_entry_id: "e-findan" };
    const guild = { id: "a", label: "Allegiance", value: "The Wheelwrights' Guild", related_entry_id: "e-guild" };
    setup({
      entry: { entry_type: "settlement", title: "Amberwake", sidebar_fields: [ruler, guild], facts: { type_label: "Settlement", suggested: [] } },
      links: [{ title: "Findan Dagrasson", state: "page", entry_id: "e-findan", entry_type: "npc" }],
    });
    const b = await box();
    expect(within(b).getByRole("link", { name: "Findan Dagrasson" })).toHaveAttribute(
      "href",
      "/campaigns/campaign-1/wiki/e-findan",
    );
    // Not in the answer: the words, no link.
    expect(within(b).getByText("The Wheelwrights' Guild")).toBeInTheDocument();
    expect(within(b).queryByRole("link", { name: "The Wheelwrights' Guild" })).toBeNull();
  });
});

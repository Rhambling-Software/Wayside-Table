/**
 * Group — a group of the wiki, browsed A to Z (WIKI-2, lane 8 PR P1, #734).
 */

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Group from "./Group.jsx";

const api = vi.hoisted(() => ({
  fetchCampaigns: vi.fn(),
  fetchLoreEntriesPage: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...api,
}));

let group = "People";
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "campaign-1", group }) };
});

const PLAYER = { id: "campaign-1", my_role: "player" };
const GM = { id: "campaign-1", my_role: "gm" };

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

function byType(items) {
  return ({ entryType }) => Promise.resolve({ items: items.filter((e) => e.entry_type === entryType), total: 0 });
}

function setup({ role = PLAYER, items = [entry()] } = {}) {
  api.fetchCampaigns.mockResolvedValue([role]);
  api.fetchLoreEntriesPage.mockImplementation((_id, opts) => byType(items)(opts));
  render(
    <MemoryRouter>
      <Group />
    </MemoryRouter>,
  );
}

afterEach(() => {
  group = "People";
});

describe("Group — an unknown group", () => {
  it("says the wiki has no such group", async () => {
    group = "Sundries";
    setup({ items: [] });
    expect(await screen.findByText(/no “Sundries” group/)).toBeInTheDocument();
  });
});

describe("Group — People (three built types)", () => {
  it("merges every type the group covers, sorted A to Z", async () => {
    setup({
      items: [
        entry({ id: "e1", title: "Wren Halloway", entry_type: "player_character" }),
        entry({ id: "e2", title: "Odile Marsh", entry_type: "npc" }),
        entry({ id: "e3", title: "A minor god", entry_type: "deity" }),
      ],
    });
    const rows = await screen.findAllByRole("link", { name: /Wren Halloway|Odile Marsh|A minor god/ });
    expect(rows.map((r) => r.textContent)).toEqual(["A minor god", "Odile Marsh", "Wren Halloway"]);
  });

  it("narrows by type with a chip, and All shows everything again", async () => {
    setup({
      items: [
        entry({ id: "e1", title: "Wren Halloway", entry_type: "player_character" }),
        entry({ id: "e2", title: "Odile Marsh", entry_type: "npc" }),
      ],
    });
    await screen.findByText("Wren Halloway");
    await userEvent.click(screen.getByRole("button", { name: "NPC" }));
    expect(screen.queryByText("Wren Halloway")).not.toBeInTheDocument();
    expect(screen.getByText("Odile Marsh")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByText("Wren Halloway")).toBeInTheDocument();
  });

  it("shows no type chips for a single-type group", async () => {
    group = "Things";
    setup({ items: [entry({ id: "e1", title: "The split-key", entry_type: "artifact" })] });
    await screen.findByText("The split-key");
    expect(screen.queryByRole("button", { name: "Artifact" })).not.toBeInTheDocument();
  });

  it("pluralises the page count singular and plural", async () => {
    setup({ items: [entry({ id: "e1", title: "Odile Marsh", entry_type: "npc" })] });
    await screen.findByText("Odile Marsh");
    expect(screen.getByText("The wiki · 1 page")).toBeInTheDocument();
  });

  it("pluralises the page count for more than one", async () => {
    setup({
      items: [
        entry({ id: "e1", title: "Odile Marsh", entry_type: "npc" }),
        entry({ id: "e2", title: "Wren Halloway", entry_type: "player_character" }),
      ],
    });
    await screen.findByText("Odile Marsh");
    expect(screen.getByText("The wiki · 2 pages")).toBeInTheDocument();
  });

  it("shows 20 at a time, with Show more revealing the rest", async () => {
    const items = Array.from({ length: 25 }, (_, i) =>
      entry({ id: `e${i}`, title: `Person ${String(i).padStart(2, "0")}`, entry_type: "npc" }),
    );
    setup({ items });
    await screen.findByText("Person 00");
    expect(screen.getByText(/Showing 20 of 25/)).toBeInTheDocument();
    expect(screen.queryByText("Person 24")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Show 5 more/ }));
    expect(screen.getByText("Person 24")).toBeInTheDocument();
  });
});

describe("Group — empty and GM-only controls", () => {
  it("tells a player nothing here is written yet", async () => {
    setup({ role: PLAYER, items: [] });
    expect(await screen.findByText(/People appear as the GMs write them/)).toBeInTheDocument();
  });

  it.each([
    ["People", "Nothing here yet. People appear as the GMs write them."],
    ["Places", "Nothing here yet. Places appear as the GMs write them."],
    ["Groups", "Nothing here yet. Groups appear as the GMs write them."],
    ["Things", "Nothing here yet. Things appear as the GMs write them."],
    ["Events", "Nothing here yet. Events appear as the GMs write them."],
    ["Lore", "Nothing here yet. Lore appears as the GMs write it."],
  ])("reads correctly for a player in %s", async (name, line) => {
    group = name;
    setup({ role: PLAYER, items: [] });
    expect(await screen.findByText(line)).toBeInTheDocument();
  });

  it("tells the GM how to write the first page of a group", async () => {
    setup({ role: GM, items: [] });
    expect(await screen.findByText(/No people yet/)).toBeInTheDocument();
  });

  it("offers New person only to a GM", async () => {
    setup({ role: GM, items: [entry()] });
    expect(await screen.findByRole("link", { name: /New person/ })).toBeInTheDocument();
  });

  it("never offers New person to a player", async () => {
    setup({ role: PLAYER, items: [entry()] });
    await screen.findByText("Odile Marsh");
    expect(screen.queryByRole("link", { name: /New person/ })).not.toBeInTheDocument();
  });
});

it("reads a group of more than 200 to the end (#1725)", async () => {
  const people = Array.from({ length: 240 }, (_, i) => entry({ id: `p${i}`, title: `Person ${String(i).padStart(3, "0")}` }));
  setup({ items: [] });
  api.fetchLoreEntriesPage.mockImplementation((_id, { entryType, limit, offset }) =>
    Promise.resolve(entryType === "npc" ? { items: people.slice(offset, offset + limit), total: 240 } : { items: [], total: 0 }),
  );
  cleanup();
  render(
    <MemoryRouter>
      <Group />
    </MemoryRouter>,
  );
  expect(await screen.findByText("Showing 20 of 240")).toBeInTheDocument();
  expect(screen.getByText("The wiki · 240 pages")).toBeInTheDocument();
});

/**
 * Find (TB-071 to TB-080, D53): the combobox over tonight's shelf, the wiki
 * and the rules.
 */

import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, useLocation } from "react-router";
import { Find } from "./Find.jsx";
import { searchCampaign } from "../../api/search.js";
import * as packsApi from "../../api/contentPacks.js";

vi.mock("../../api/search.js", () => ({ searchCampaign: vi.fn() }));
vi.mock("../../api/contentPacks.js", () => ({
  fetchRuleKinds: vi.fn(),
  fetchRulesPage: vi.fn(),
  fetchRulesFilters: vi.fn(),
}));

const KINDS = {
  kinds: [
    { kind: "creature", label: "Creatures", count: 568 },
    { kind: "spell", label: "Spells", count: 1486 },
  ],
  packs: [{ id: "p1", name: "Core" }],
  gm_only_total: 0,
};
const ADDER = { id: "ref-1", name: "Blackfen adder", kind: "creature", level: 3, summary: "A marsh snake.", source: { pack_name: "Core" } };
const PAGE = { total: 1, page: 1, per_page: 50, capped: false, level_range: { min: -1, max: 25 }, items: [ADDER] };

function Where() {
  const loc = useLocation();
  return <output data-testid="where">{loc.pathname + loc.search}</output>;
}

const cards = [
  { id: "c1", snapshot: { kind: "generation", tool_id: "instant_npc", title: "Ravenshade", output: {} } },
  { id: "c2", snapshot: { kind: "lore", entry_type: "settlement", title: "Whispering Lantern", summary: "A supply store." } },
];

function renderFind(props = {}) {
  const onPickCard = vi.fn();
  const onOpenEntry = vi.fn();
  const onClose = vi.fn();
  render(
    <MemoryRouter initialEntries={["/campaigns/camp1/sessions/s1/table"]}>
      <Find
        cards={cards}
        numbers={new Map([["c1", 1]])}
        campaignId="camp1"
        onPickCard={onPickCard}
        onOpenEntry={onOpenEntry}
        onClose={onClose}
        {...props}
      />
      <Where />
    </MemoryRouter>,
  );
  return { onPickCard, onOpenEntry, onClose };
}

beforeEach(() => {
  vi.clearAllMocks();
  searchCampaign.mockResolvedValue({ items: [] });
  packsApi.fetchRuleKinds.mockResolvedValue(KINDS);
  packsApi.fetchRulesPage.mockResolvedValue(PAGE);
  packsApi.fetchRulesFilters.mockResolvedValue({ filters: [], sorts: [] });
});

describe("Find", () => {
  it("is a combobox over a listbox", async () => {
    renderFind();
    const box = screen.getByRole("combobox", { name: "Find" });
    expect(box).toHaveAttribute("aria-controls");
    expect(screen.getByRole("listbox", { name: "Find results" })).toBeInTheDocument();
  });

  it("lists tonight's shelf cards, numbered, when the query is empty", () => {
    renderFind();
    expect(screen.getByText("Ravenshade")).toBeInTheDocument();
    expect(screen.getByText("Whispering Lantern")).toBeInTheDocument();
    expect(screen.getByText("On the shelf")).toBeInTheDocument();
  });

  it("finds a numbered copy of a rule by its number (D318)", async () => {
    const goblins = [
      { id: "g1", copy_number: 1, snapshot: { kind: "rule", title: "Goblin", entry_kind: "creature", summary: "" } },
      { id: "g2", copy_number: 2, snapshot: { kind: "rule", title: "Goblin", entry_kind: "creature", summary: "" } },
    ];
    renderFind({ cards: goblins });
    await userEvent.type(screen.getByRole("combobox"), "goblin 2");
    expect(screen.getAllByRole("option")).toHaveLength(1);
    expect(screen.getByRole("option")).toHaveAccessibleName(/Goblin 2/);
  });

  it("filters shelf cards by the query, locally and at once", async () => {
    renderFind();
    await userEvent.type(screen.getByRole("combobox"), "raven");
    // The query is marked inside the title (`marked()`), so the row's own
    // text is split across a <mark> — matched by its accessible name, not by
    // plain text.
    expect(screen.getByRole("option", { name: /Ravenshade/ })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: /Whispering Lantern/ })).not.toBeInTheDocument();
    // One letter is a local match; nothing is asked of the server for it.
    expect(searchCampaign).not.toHaveBeenCalled();
  });

  it("stages a shelf hit and closes when it is clicked", async () => {
    const { onPickCard, onClose } = renderFind();
    await userEvent.click(screen.getByText("Ravenshade"));
    expect(onPickCard).toHaveBeenCalledWith("c1");
    expect(onClose).toHaveBeenCalled();
  });

  it("stages the top match on Enter", async () => {
    const { onPickCard } = renderFind();
    await userEvent.type(screen.getByRole("combobox"), "whisper{Enter}");
    expect(onPickCard).toHaveBeenCalledWith("c2");
  });

  it("closes on Escape without picking anything", async () => {
    const { onPickCard, onOpenEntry, onClose } = renderFind();
    await userEvent.type(screen.getByRole("combobox"), "{Escape}");
    expect(onClose).toHaveBeenCalled();
    expect(onPickCard).not.toHaveBeenCalled();
    expect(onOpenEntry).not.toHaveBeenCalled();
  });

  it("searches the wiki and the rules once two letters are typed (TB-074)", async () => {
    searchCampaign.mockResolvedValue({
      items: [
        { id: "w1", kind: "wiki", title: "Blackfen adder", line: "Creature · A small amphibious snake." },
        { id: "r1", kind: "rule", title: "Marsh viper", line: "Creature 2 · Pathfinder Bestiary" },
      ],
    });
    renderFind();
    await userEvent.type(screen.getByRole("combobox"), "adder");
    await waitFor(() =>
      expect(searchCampaign).toHaveBeenCalledWith("camp1", "adder", {
        kinds: ["wiki", "rule"],
        signal: expect.any(AbortSignal),
      }),
    );
    expect(await screen.findByText("In the wiki")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Blackfen adder/ })).toBeInTheDocument();
    expect(screen.getByText("In the rules")).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /Marsh viper/ })).toBeInTheDocument();
  });

  it("opens the preview for a wiki hit, rather than staging it, and closes", async () => {
    searchCampaign.mockResolvedValue({
      items: [{ id: "w1", kind: "wiki", title: "Blackfen adder", line: "Creature" }],
    });
    const { onPickCard, onOpenEntry, onClose } = renderFind();
    await userEvent.type(screen.getByRole("combobox"), "adder");
    await userEvent.click(await screen.findByRole("option", { name: /Blackfen adder/ }));
    expect(onOpenEntry).toHaveBeenCalledWith({ kind: "wiki", id: "w1", title: "Blackfen adder" });
    expect(onPickCard).not.toHaveBeenCalled();
    expect(onClose).toHaveBeenCalled();
  });

  it("opens the preview for a rules hit the same way", async () => {
    searchCampaign.mockResolvedValue({
      items: [{ id: "r1", kind: "rule", title: "Marsh viper", line: "Creature 2" }],
    });
    const { onOpenEntry } = renderFind();
    await userEvent.type(screen.getByRole("combobox"), "viper");
    await userEvent.click(await screen.findByRole("option", { name: /Marsh viper/ }));
    expect(onOpenEntry).toHaveBeenCalledWith({ kind: "rule", id: "r1", title: "Marsh viper" });
  });

  it("says plainly when nothing matches anywhere", async () => {
    searchCampaign.mockResolvedValue({ items: [] });
    renderFind({ cards: [] });
    await userEvent.type(screen.getByRole("combobox"), "harbourmaster");
    expect(await screen.findByText(/No matches for “harbourmaster”/)).toBeInTheDocument();
  });

  it("moves the active option with the arrows", async () => {
    renderFind();
    const box = screen.getByRole("combobox");
    await userEvent.type(box, "{ArrowDown}");
    const options = screen.getAllByRole("option");
    expect(box).toHaveAttribute("aria-activedescendant", options[1].id);
  });

  it("draws each row as a title, a badge and a snippet, in the list's one column (#1020)", async () => {
    // What the stylesheet holds on to: the list's column is the list's own
    // width, each row is an item of it that may shrink, and in the row the
    // title has the room, the badge is whole and the snippet is the part
    // that is cut with an ellipsis. jsdom lays nothing out, so this is the
    // classes; the widths are the render check's.
    searchCampaign.mockResolvedValue({
      items: [
        {
          id: "w1",
          kind: "wiki",
          title: "Odile Marsh",
          line: "npc · The quartermaster of the Amberwake, who keeps the ledgers and the keys to the powder store",
          gm: false,
        },
      ],
    });
    renderFind({ cards: [] });
    await userEvent.type(screen.getByRole("combobox"), "odile");
    const row = await screen.findByRole("option", { name: /Odile Marsh/ });
    expect(row).toHaveClass("find__row");
    expect(row.parentElement).toHaveClass("find__item");
    expect(row.parentElement.parentElement).toHaveClass("find__results");
    expect(Array.from(row.children).map((el) => el.className)).toEqual(["find__t", "find__badge", "find__meta"]);
  });

  describe("Browse the rules (#1243, D316)", () => {
    const browse = () => screen.getByRole("button", { name: "Browse the rules ›" });

    it("is offered with nothing typed, and not without a rules system", () => {
      renderFind({ systemKey: "pf2e" });
      expect(browse()).toBeInTheDocument();
      cleanup();
      renderFind({ systemKey: null });
      expect(screen.queryByRole("button", { name: "Browse the rules ›" })).not.toBeInTheDocument();
    });

    it("sits under the results, outside the listbox, when there are rules hits", async () => {
      searchCampaign.mockResolvedValue({
        items: [{ id: "r1", kind: "rule", title: "Marsh viper", line: "Creature 2" }],
      });
      renderFind({ systemKey: "pf2e" });
      await userEvent.type(screen.getByRole("combobox"), "viper");
      expect(await screen.findByText("In the rules", { exact: true })).toBeInTheDocument();
      expect(screen.getByRole("listbox")).not.toContainElement(browse());
    });

    it("shows the kinds, then a kind's list, and the URL does not change", async () => {
      renderFind({ systemKey: "pf2e" });
      const before = screen.getByTestId("where").textContent;
      await userEvent.click(browse());
      expect(packsApi.fetchRuleKinds).toHaveBeenCalledWith("pf2e", "camp1", expect.anything());
      expect(await screen.findByRole("button", { name: /Creatures/ })).toBeInTheDocument();
      expect(screen.getByRole("button", { name: /Spells/ })).toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: /Creatures/ }));
      expect(await screen.findByRole("button", { name: /Blackfen adder/ })).toBeInTheDocument();
      expect(packsApi.fetchRulesPage).toHaveBeenCalledWith("pf2e", "camp1", expect.objectContaining({ kind: "creature" }));
      expect(screen.getByRole("heading", { name: "Creatures" })).toHaveFocus();
      expect(screen.getByTestId("where").textContent).toBe(before);
    });

    it("choosing a row opens it in the table's preview and closes, as a rules hit does", async () => {
      const { onOpenEntry, onClose } = renderFind({ systemKey: "pf2e" });
      await userEvent.click(browse());
      await userEvent.click(await screen.findByRole("button", { name: /Creatures/ }));
      await userEvent.click(await screen.findByRole("button", { name: /Blackfen adder/ }));
      expect(onOpenEntry).toHaveBeenCalledWith({ kind: "rule", id: "ref-1", title: "Blackfen adder" });
      expect(onClose).toHaveBeenCalled();
    });

    it("Back puts the search back as it was, with focus on Browse", async () => {
      renderFind({ systemKey: "pf2e" });
      const box = screen.getByRole("combobox");
      await userEvent.type(box, "w{ArrowDown}");
      const active = screen.getByRole("combobox").getAttribute("aria-activedescendant");
      await userEvent.click(browse());
      expect(await screen.findByRole("button", { name: /Creatures/ })).toBeInTheDocument();
      expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
      await userEvent.click(screen.getByRole("button", { name: "‹ Back to the search" }));
      expect(screen.getByRole("combobox")).toHaveValue("w");
      expect(screen.getByRole("combobox")).toHaveAttribute("aria-activedescendant", active);
      expect(browse()).toHaveFocus();
    });

    it("Escape goes back to the search first and closes the dialog second", async () => {
      const { onClose } = renderFind({ systemKey: "pf2e" });
      await userEvent.click(browse());
      await userEvent.click(await screen.findByRole("button", { name: /Creatures/ }));
      await screen.findByRole("button", { name: /Blackfen adder/ });
      await userEvent.keyboard("{Escape}");
      expect(screen.getByRole("combobox")).toBeInTheDocument();
      expect(onClose).not.toHaveBeenCalled();
      await userEvent.keyboard("{Escape}");
      expect(onClose).toHaveBeenCalled();
    });
  });
});

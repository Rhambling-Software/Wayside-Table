/**
 * The table card with a block (lane 11 PR 12, #737; IS-414, IS-422, D207):
 * the drawing's GM side — the block, "HP 44 / 58 −5 −1 +", "Frightened 1",
 * "+ Condition" — as hot writes, to the page's sheet for a wiki card and to
 * the card itself for a rules card.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { CardFace, hasMore } from "./CardFace.jsx";
import { CardHot, TableHotContext, ruleHpMax } from "./CardHot.jsx";
import { postSheetResources } from "../../api/sheets.js";
import { postShelfCardResources } from "../../api/shelf.js";

vi.mock("../../api/sheets.js", () => ({
  postSheetResources: vi.fn(),
  fetchSheetDefinition: vi.fn(() => Promise.resolve({ definition: { modifiers: [] } })),
  fetchCampaignSheetDefinitions: vi.fn(() => Promise.resolve({ creature: { id: "def-c" } })),
  fetchSheetPicker: vi.fn(() => Promise.resolve({ results: [] })),
}));
vi.mock("../../api/shelf.js", () => ({ postShelfCardResources: vi.fn() }));

const party = { kind: "party" };
const gm = { kind: "gm" };

const ODILE_CARD = {
  id: "c-odile",
  card_kind: "lore",
  lore_entry_id: "entry-odile",
  snapshot: {
    kind: "lore",
    entry_type: "npc",
    title: "Odile Marsh",
    summary: "Tidewatch surveyor, third grade.",
    stats: {
      kind: "sheet",
      entity_kind: "creature",
      sheet_id: "sheet-odile",
      definition_id: "def-1",
      computed_at: "2026-09-30T20:00:00Z",
      block: [
        { type: "heading", fields: ["name", "level"], text: "Odile Marsh", level: "Creature 4" },
        { type: "property", label: "Perception", fields: ["perception"], text: "+11" },
        { type: "saves", fields: ["ac"], text: "AC 21" },
      ],
      values: { level: 4, ac: 21, "hp.max": 58 },
      visibility: { name: party, level: party, perception: party, ac: gm },
      hot: {
        hp: { path: "hp", label: "HP", current: 44, max: 58, temp: 0 },
        conditions: [{ slug: "frightened", name: "Frightened", value: 1 }],
      },
    },
  },
};

const ADDER_CARD = {
  id: "c-adder",
  card_kind: "rule",
  snapshot: {
    kind: "rule",
    title: "Blackfen adder",
    entry_kind: "creature",
    level: 2,
    summary: "A small amphibious snake.",
    stats: { values: { hit_points: 30, armor_class: 18 } },
  },
  resources: { hp: { current: 25 }, conditions: { prone: { value: null } } },
};

const HAND = { campaignId: "camp1", sessionId: "s-14", onCardResources: vi.fn() };

function atTheTable(ui) {
  return render(<TableHotContext.Provider value={HAND}>{ui}</TableHotContext.Provider>);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("a wiki card with a block (IS-422)", () => {
  it("draws the level, then the hit points and conditions; the other lines, marked for the GM, behind Show more", () => {
    const { unmount } = atTheTable(<CardFace card={ODILE_CARD} />);
    expect(screen.getByRole("region", { name: "Stat block: Odile Marsh" })).toHaveTextContent("Creature 4");
    expect(screen.queryByText("AC 21")).not.toBeInTheDocument();
    unmount();
    atTheTable(<CardFace card={ODILE_CARD} open />);
    expect(screen.getByText("AC 21").closest("p")).toHaveClass("gmline");
    const hp = screen.getByRole("group", { name: "HP" });
    expect(within(hp).getByText("44")).toBeInTheDocument();
    expect(within(hp).getByText("/ 58")).toBeInTheDocument();
    expect(within(hp).getByRole("button", { name: "−5 HP" })).toBeInTheDocument();
    expect(within(hp).getByRole("button", { name: "−1 HP" })).toBeInTheDocument();
    expect(within(hp).getByRole("button", { name: "+ HP" })).toBeInTheDocument();
    expect(screen.getByText("Frightened 1")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add a condition" })).toBeInTheDocument();
    // No roll buttons (D85).
    expect(screen.queryByRole("button", { name: /roll/i })).not.toBeInTheDocument();
  });

  it("writes the hit points to the page's sheet, a hot write", async () => {
    postSheetResources.mockResolvedValue({
      resources: { hp: { current: 39 }, conditions: { frightened: { value: 1 } } },
      values: { "hp.max": 58 },
    });
    const user = userEvent.setup();
    atTheTable(<CardFace card={ODILE_CARD} />);
    await user.click(screen.getByRole("button", { name: "−5 HP" }));
    expect(postSheetResources).toHaveBeenCalledWith("camp1", "sheet-odile", [{ path: "hp", op: "add", value: -5 }]);
    expect(await screen.findByText("39")).toBeInTheDocument();
  });

  it("changes a condition from the card", async () => {
    postSheetResources.mockResolvedValue({ resources: { hp: { current: 44 }, conditions: { frightened: { value: 2 } } }, values: { "hp.max": 58 } });
    const user = userEvent.setup();
    atTheTable(<CardFace card={ODILE_CARD} />);
    await user.click(screen.getByRole("button", { name: "Frightened: raise to 2" }));
    expect(postSheetResources).toHaveBeenCalledWith("camp1", "sheet-odile", [{ path: "conditions.frightened", op: "add", value: 1 }]);
    expect(await screen.findByText("Frightened 2")).toBeInTheDocument();
  });

  it("says when a write did not land, and keeps the card", async () => {
    postSheetResources.mockRejectedValue(new Error("That didn't reach the server. Try again."));
    const user = userEvent.setup();
    atTheTable(<CardFace card={ODILE_CARD} />);
    await user.click(screen.getByRole("button", { name: "−1 HP" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("That didn't reach the server.");
    expect(screen.getByText("44")).toBeInTheDocument();
  });

  it("is read, not pressed, on the stage and away from the table", () => {
    render(<CardFace card={ODILE_CARD} />);
    expect(screen.getByText("44")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "−5 HP" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add a condition" })).not.toBeInTheDocument();
    atTheTable(<CardFace card={ODILE_CARD} stage />);
    expect(screen.queryByRole("button", { name: "−5 HP" })).not.toBeInTheDocument();
  });

  it("has Show more when there is more than the level and traits to read", () => {
    expect(hasMore(ODILE_CARD)).toBe(true);
    const bare = { ...ODILE_CARD.snapshot, summary: "", stats: { ...ODILE_CARD.snapshot.stats, block: ODILE_CARD.snapshot.stats.block.slice(0, 1) } };
    expect(hasMore({ ...ODILE_CARD, snapshot: bare })).toBe(false);
  });
});

describe("a rules card keeps its own (D207)", () => {
  it("draws its hit points and conditions from the card", () => {
    atTheTable(<CardFace card={ADDER_CARD} />);
    const hp = screen.getByRole("group", { name: "HP" });
    expect(within(hp).getByText("25")).toBeInTheDocument();
    expect(within(hp).getByText("/ 30")).toBeInTheDocument();
    expect(screen.getByText("Prone")).toBeInTheDocument();
  });

  it("writes to the card (route #19) and tells the table", async () => {
    postShelfCardResources.mockResolvedValue({ resources: { hp: { current: 20 } }, hp_max: 30 });
    const user = userEvent.setup();
    atTheTable(<CardFace card={ADDER_CARD} />);
    await user.click(screen.getByRole("button", { name: "−5 HP" }));
    expect(postShelfCardResources).toHaveBeenCalledWith("s-14", "c-adder", [{ path: "hp", op: "add", value: -5 }]);
    expect(await screen.findByText("20")).toBeInTheDocument();
    await waitFor(() => expect(HAND.onCardResources).toHaveBeenCalledWith("c-adder", { hp: { current: 20 } }));
  });

  it("finds a record's hit points by the names the packs use", () => {
    expect(ruleHpMax({ stats: { values: { hit_points: 30 } } })).toBe(30);
    expect(ruleHpMax({ stats: { values: { "hp.max": 12 } } })).toBe(12);
    expect(ruleHpMax({ stats: { values: {} } })).toBeNull();
    expect(ruleHpMax(null)).toBeNull();
  });

  it("draws nothing for a card with no hit points and nothing on it, away from the table", () => {
    const { container } = render(<CardHot card={{ snapshot: { kind: "rule", stats: {} } }} />);
    expect(container).toBeEmptyDOMElement();
  });
});

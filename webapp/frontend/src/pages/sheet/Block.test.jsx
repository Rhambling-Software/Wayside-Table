/**
 * The block, Show to the table and Make a block (lane 11 PR 12, #737; IS-419 to
 * IS-421, D206): each state the drawing has.
 */

import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { Block, Legend, isBlock, lineShown } from "./Block.jsx";
import { BlockSection, hasPageBlock } from "./BlockSection.jsx";
import { RevealByField } from "./RevealByField.jsx";
import { ProjectModal } from "./ProjectModal.jsx";
import { fetchSheetReveal, projectSheet, showSheetToTable, takeSheetBack } from "../../api/sheets.js";
import { fetchLoreEntry } from "../../api/campaigns.js";

vi.mock("../../api/sheets.js", () => ({
  fetchSheetReveal: vi.fn(),
  showSheetToTable: vi.fn(),
  takeSheetBack: vi.fn(),
  projectSheet: vi.fn(),
  sheetExportUrl: (c, s) => `/api/campaigns/${c}/sheets/${s}/export?format=questboard`,
}));
vi.mock("../../api/campaigns.js", () => ({ fetchLoreEntry: vi.fn() }));

const party = { kind: "party" };
const gm = { kind: "gm" };

/** Odile Marsh's projection, as the GM reads it: identity and strike names shown. */
const ODILE_STATS = {
  kind: "sheet",
  system: "pf2e",
  entity_kind: "creature",
  definition_version: 1,
  definition_name: "Pathfinder 2e creature (Remaster)",
  definition_id: "def-1",
  sheet_id: "sheet-odile",
  summary: "Creature 4 · Unique · Medium",
  block: [
    { type: "heading", fields: ["name", "level"], text: "Odile Marsh", level: "Creature 4", group: "identity" },
    { type: "traits", fields: ["rarity", "size", "traits"], items: ["Unique", "Medium", "Human"], group: "identity" },
    { type: "property", label: "Perception", fields: ["perception", "senses"], text: "+11; low-light vision", group: "perception" },
    { type: "rule", fields: [] },
    { type: "saves", fields: ["ac", "saves.fortitude.value"], text: "AC 21; Fort +11", group: "defenses" },
    {
      type: "table",
      label: "Strikes",
      fields: ["strikes"],
      items: ["Melee Survey rod +13 (agile) 1d6+4 bludgeoning"],
      rows: [{ kind: "melee", name: "Survey rod", attack: "+13", traits: "(agile)", damage: "1d6+4 bludgeoning" }],
      columns: ["name", "kind", "attack", "traits", "damage"],
      group: "strikes_names",
    },
  ],
  values: { level: 4, ac: 21, "hp.max": 58 },
  visibility: {
    name: party,
    level: party,
    rarity: party,
    size: party,
    traits: party,
    perception: gm,
    senses: gm,
    ac: gm,
    "saves.fortitude.value": gm,
    strikes: gm,
    "strikes[*].name": party,
    "strikes[*].kind": gm,
    "strikes[*].attack": gm,
    "strikes[*].traits": gm,
    "strikes[*].damage": gm,
  },
  hot: { hp: { path: "hp", label: "HP", current: 44, max: 58, temp: 0 }, conditions: [{ slug: "frightened", name: "Frightened", value: 1 }] },
};

/** What Priya, in the party, is sent: the server has filtered already. */
const PLAYER_STATS = {
  kind: "sheet",
  entity_kind: "creature",
  block: [
    { type: "heading", fields: ["name", "level"], text: "Odile Marsh", level: "Creature 4" },
    { type: "traits", fields: ["rarity"], items: ["Unique", "Medium", "Human"] },
    { type: "table", label: "Strikes", fields: ["strikes[*].name"], items: ["Survey rod", "Hand crossbow"] },
  ],
  values: { level: 4 },
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("Block", () => {
  it("draws the block in its order: the bar, the traits, each line", () => {
    render(<Block stats={ODILE_STATS} />);
    const block = screen.getByRole("region", { name: "Stat block: Odile Marsh" });
    expect(within(block).getByText("Odile Marsh")).toBeInTheDocument();
    expect(within(block).getByText("Creature 4")).toBeInTheDocument();
    expect(within(block).getByText("Unique")).toBeInTheDocument();
    expect(within(block).getByText("Perception")).toBeInTheDocument();
    expect(within(block).getByText(/\+11; low-light vision/)).toBeInTheDocument();
    expect(within(block).getByText(/Survey rod \+13/)).toBeInTheDocument();
    expect(block.querySelector("hr")).not.toBeNull();
  });

  it("marks the GM's lines for the GM, in words as well as colour", () => {
    const { container } = render(<Block stats={ODILE_STATS} gm />);
    const perception = screen.getByText("Perception").closest("p");
    expect(perception).toHaveClass("gmline");
    expect(within(perception).getByText("(GMs only)")).toBeInTheDocument();
    const traits = screen.getByText("Unique").closest("div");
    expect(traits).not.toHaveClass("gmline");
    expect(within(traits).getByText("(the party may see)")).toBeInTheDocument();
    // Strikes: names only — the name plain, the numbers the GM's.
    const strike = screen.getByText("Strikes").closest("p");
    expect(strike).not.toHaveClass("gmline");
    expect(within(strike).getByText("Survey rod")).not.toHaveClass("sb__gm");
    expect(within(strike).getByText("+13")).toHaveClass("sb__gm");
    expect(container.querySelectorAll(".gmline").length).toBeGreaterThan(0);
  });

  it("draws a player's lines with no marks at all", () => {
    render(<Block stats={PLAYER_STATS} />);
    expect(screen.getByText("Survey rod")).toBeInTheDocument();
    expect(screen.queryByText("(GMs only)")).not.toBeInTheDocument();
    expect(screen.queryByText(/the party may see/)).not.toBeInTheDocument();
  });

  it("puts a card's rows on one line", () => {
    render(<Block stats={PLAYER_STATS} compact />);
    expect(screen.getByText(/Survey rod, Hand crossbow/)).toBeInTheDocument();
  });

  it("knows a block from an old envelope, and which lines the party reads", () => {
    expect(isBlock(ODILE_STATS)).toBe(true);
    expect(isBlock({ values: { ac: 19 } })).toBe(false);
    expect(lineShown(ODILE_STATS, ODILE_STATS.block[1])).toBe(true);
    expect(lineShown(ODILE_STATS, ODILE_STATS.block[2])).toBe(false);
    expect(lineShown(ODILE_STATS, ODILE_STATS.block[5])).toBe(true);
    expect(lineShown(PLAYER_STATS, PLAYER_STATS.block[1])).toBe(true);
  });

  it("has a legend in the drawing's words", () => {
    render(<Legend />);
    expect(screen.getByText("GMs only until shown")).toBeInTheDocument();
    expect(screen.getByText(/the party may see/)).toBeInTheDocument();
  });
});

const ODILE_PAGE = {
  id: "entry-odile",
  title: "Odile Marsh",
  sheet: { id: "sheet-odile", entity_kind: "creature" },
  stats: ODILE_STATS,
};

describe("BlockSection (IS-419)", () => {
  const renderSection = (props) =>
    render(
      <MemoryRouter>
        <BlockSection campaignId="camp1" sessions={[]} {...props} />
      </MemoryRouter>,
    );

  it("gives the GM the drawing's row, what the block is, the legend and the marked block", () => {
    renderSection({ entry: ODILE_PAGE, isGm: true });
    expect(screen.getByRole("button", { name: "Show to the table…" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Edit the block" })).toHaveAttribute(
      "href",
      "/campaigns/camp1/wiki/entry-odile/sheet",
    );
    expect(screen.getByRole("button", { name: "Put on the shelf" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export the sheet…" })).toBeInTheDocument();
    expect(screen.getByText("Block: Pathfinder 2e creature (Remaster), definition v1")).toBeInTheDocument();
    expect(screen.getByText("GMs only until shown")).toBeInTheDocument();
    expect(screen.getAllByText("(GMs only)").length).toBeGreaterThan(0);
  });

  it("gives a player the party's lines and nothing to press", () => {
    renderSection({ entry: { ...ODILE_PAGE, stats: PLAYER_STATS }, isGm: false });
    expect(screen.getByText("Survey rod")).toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByText("GMs only until shown")).not.toBeInTheDocument();
  });

  it("draws nothing for a page with no block, or a character's", () => {
    expect(hasPageBlock({ sheet: null, stats: null })).toBe(false);
    expect(hasPageBlock({ sheet: { entity_kind: "character" }, stats: ODILE_STATS })).toBe(false);
    const { container } = renderSection({ entry: { ...ODILE_PAGE, stats: null }, isGm: true });
    expect(container).toBeEmptyDOMElement();
  });

  it("reads the page again after a showing, without reloading around it", async () => {
    fetchSheetReveal.mockResolvedValue(REVEAL);
    showSheetToTable.mockResolvedValue({ shown_groups: ["identity", "perception"], reveal_id: null });
    fetchLoreEntry.mockResolvedValue({ entry: { stats: { ...ODILE_STATS, definition_name: "Fresh read" } } });
    const user = userEvent.setup();
    renderSection({ entry: ODILE_PAGE, isGm: true });
    await user.click(screen.getByRole("button", { name: "Show to the table…" }));
    await user.click(await screen.findByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    expect(await screen.findByText("Block: Fresh read, definition v1")).toBeInTheDocument();
  });
});

const REVEAL = {
  groups: [
    { id: "identity", label: "Name, level and traits", shown: true, gm_only: false },
    { id: "perception", label: "Perception and senses", shown: false, gm_only: false },
    { id: "strikes_names", label: "Strikes: names only", shown: true, gm_only: false },
    { id: "never:gm_notes", label: "GM notes", shown: false, gm_only: true },
  ],
  targets: [
    { id: "players", can: true },
    { id: "discord", can: false, why: "This campaign has no Discord channel." },
  ],
  playing_session_id: null,
  live_reveal_ids: [],
};

describe("RevealByField (IS-420, D206)", () => {
  const renderDialog = () => {
    const onDone = vi.fn();
    const onClose = vi.fn();
    render(<RevealByField campaignId="camp1" sheetId="sheet-odile" title="Odile Marsh" onDone={onDone} onClose={onClose} />);
    return { onDone, onClose };
  };

  it("ticks what the party reads now, and lists GM notes as never", async () => {
    fetchSheetReveal.mockResolvedValue(REVEAL);
    renderDialog();
    expect(await screen.findByRole("checkbox", { name: "Name, level and traits" })).toBeChecked();
    expect(screen.getByRole("checkbox", { name: "Perception and senses" })).not.toBeChecked();
    expect(screen.getByRole("checkbox", { name: /GM notes/ })).toBeDisabled();
    expect(screen.getByText("never")).toBeInTheDocument();
    // Nothing changed: the button says why it is off.
    expect(screen.getByRole("button", { name: /Show it/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("Nothing new is ticked.")).toBeInTheDocument();
    // No session played: no targets, and the dialog says where it goes.
    expect(screen.queryByRole("checkbox", { name: /Players/ })).not.toBeInTheDocument();
    expect(screen.getByText(/shown on the page from now on/)).toBeInTheDocument();
  });

  it("shows what is newly ticked, and takes back what was unticked", async () => {
    fetchSheetReveal.mockResolvedValue(REVEAL);
    takeSheetBack.mockResolvedValue({ shown_groups: ["identity"], revoked: [] });
    showSheetToTable.mockResolvedValue({ shown_groups: ["identity", "perception"], reveal_id: null });
    const user = userEvent.setup();
    const { onDone, onClose } = renderDialog();
    await user.click(await screen.findByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("checkbox", { name: "Strikes: names only" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(takeSheetBack).toHaveBeenCalledWith("camp1", "sheet-odile", ["strikes_names"]);
    expect(showSheetToTable).toHaveBeenCalledWith("camp1", "sheet-odile", { groups: ["perception"], targets: ["players"] });
    expect(onDone).toHaveBeenCalled();
  });

  it("offers where it goes while a session is played — Discord only when it can work (D36)", async () => {
    fetchSheetReveal.mockResolvedValue({
      ...REVEAL,
      playing_session_id: "s-14",
      targets: [
        { id: "players", can: true },
        { id: "discord", can: true },
      ],
    });
    showSheetToTable.mockResolvedValue({ shown_groups: [], reveal_id: "r1" });
    const user = userEvent.setup();
    renderDialog();
    expect(await screen.findByRole("checkbox", { name: /Players’ screens/ })).toBeChecked();
    const discord = screen.getByRole("checkbox", { name: /Discord/ });
    expect(discord).toBeChecked();
    await user.click(discord);
    await user.click(screen.getByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    await waitFor(() =>
      expect(showSheetToTable).toHaveBeenCalledWith("camp1", "sheet-odile", { groups: ["perception"], targets: ["players"] }),
    );
  });

  it("draws no Discord target that cannot work", async () => {
    fetchSheetReveal.mockResolvedValue({ ...REVEAL, playing_session_id: "s-14" });
    renderDialog();
    expect(await screen.findByRole("checkbox", { name: /Players’ screens/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /Discord/ })).not.toBeInTheDocument();
  });

  it("offers the shared screen only while one is paired (#1552)", async () => {
    fetchSheetReveal.mockResolvedValue({ ...REVEAL, playing_session_id: "s-14" });
    renderDialog();
    expect(await screen.findByRole("checkbox", { name: /Players’ screens/ })).toBeInTheDocument();
    expect(screen.queryByRole("checkbox", { name: /The shared screen/ })).not.toBeInTheDocument();
    cleanup();
    fetchSheetReveal.mockResolvedValue({
      ...REVEAL,
      playing_session_id: "s-14",
      targets: [...REVEAL.targets, { id: "screen", can: true }],
    });
    showSheetToTable.mockResolvedValue({ shown_groups: [], reveal_id: "r1" });
    const user = userEvent.setup();
    renderDialog();
    expect(await screen.findByRole("checkbox", { name: /The shared screen/ })).toBeChecked();
    await user.click(screen.getByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    await waitFor(() =>
      expect(showSheetToTable).toHaveBeenCalledWith("camp1", "sheet-odile", {
        groups: ["perception"],
        targets: ["players", "screen"],
      }),
    );
  });

  it("takes everything back", async () => {
    fetchSheetReveal.mockResolvedValue({ ...REVEAL, live_reveal_ids: ["r1"] });
    takeSheetBack.mockResolvedValue({ shown_groups: [], revoked: ["r1"] });
    const user = userEvent.setup();
    const { onDone } = renderDialog();
    await user.click(await screen.findByRole("button", { name: "Take it back" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(takeSheetBack).toHaveBeenCalledWith("camp1", "sheet-odile");
  });

  it("tells the page about a take-back that worked when the showing after it did not (#1753)", async () => {
    fetchSheetReveal.mockResolvedValue(REVEAL);
    takeSheetBack.mockReset().mockResolvedValue({ shown_groups: ["identity"], revoked: [] });
    showSheetToTable.mockReset().mockRejectedValueOnce(new Error("network down")).mockResolvedValue({ shown_groups: [], reveal_id: null });
    const user = userEvent.setup();
    const { onDone, onClose } = renderDialog();
    await user.click(await screen.findByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("checkbox", { name: "Strikes: names only" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("What you unticked is taken back, but nothing new was shown.");
    expect(onDone).toHaveBeenCalledTimes(1);
    expect(onClose).not.toHaveBeenCalled();
    // Again: only what is left to do.
    await user.click(screen.getByRole("button", { name: "Show it" }));
    await waitFor(() => expect(onClose).toHaveBeenCalled());
    expect(takeSheetBack).toHaveBeenCalledTimes(1);
  });

  it("says what the server refused, and keeps the dialog", async () => {
    fetchSheetReveal.mockResolvedValue(REVEAL);
    const refused = Object.assign(new Error("Some of that can't be shown."), {
      status: 422,
      body: { detail: "Some of that can't be shown.", errors: [{ path: "groups[0]", message: "is not on this sheet" }] },
    });
    showSheetToTable.mockRejectedValue(refused);
    const user = userEvent.setup();
    const { onClose } = renderDialog();
    await user.click(await screen.findByRole("checkbox", { name: "Perception and senses" }));
    await user.click(screen.getByRole("button", { name: "Show it" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("is not on this sheet");
    expect(screen.getByRole("group", { name: "What the party sees" })).toHaveAttribute("aria-describedby");
    expect(onClose).not.toHaveBeenCalled();
  });

  it("says when the list wouldn’t load, with Try again", async () => {
    fetchSheetReveal.mockRejectedValueOnce(new Error("down")).mockResolvedValueOnce(REVEAL);
    const user = userEvent.setup();
    renderDialog();
    await user.click(await screen.findByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("checkbox", { name: "Name, level and traits" })).toBeInTheDocument();
  });
});

describe("ProjectModal (IS-421)", () => {
  it("makes the block, a copy, and hands back the new page", async () => {
    projectSheet.mockResolvedValue({ lore_entry_id: "entry-new", sheet_id: "sheet-new" });
    const onMade = vi.fn();
    const user = userEvent.setup();
    render(
      <ProjectModal campaignId="camp1" sheetId="sheet-ossian" name="Ossian Vale" summary="level 6, AC 23, HP 68" onMade={onMade} onClose={vi.fn()} />,
    );
    expect(screen.getByRole("dialog", { name: "Make a block from Ossian Vale" })).toBeInTheDocument();
    expect(screen.getByText(/level 6, AC 23, HP 68/)).toBeInTheDocument();
    expect(screen.getByText(/It’s a copy/)).toBeInTheDocument();
    const title = screen.getByRole("textbox", { name: /The new page’s title/ });
    expect(title).toHaveValue("Ossian Vale");
    expect(title).toHaveAttribute("maxlength", "200");
    await user.clear(title);
    expect(screen.getByRole("button", { name: /Make the block/ })).toHaveAttribute("aria-disabled", "true");
    expect(screen.getByText("A page needs a title.")).toBeInTheDocument();
    expect(title).toHaveAttribute("aria-invalid", "true");
    await user.type(title, "Ossian, the turncoat");
    await user.click(screen.getByRole("button", { name: "Make the block" }));
    await waitFor(() => expect(onMade).toHaveBeenCalledWith({ lore_entry_id: "entry-new", sheet_id: "sheet-new" }));
    expect(projectSheet).toHaveBeenCalledWith("camp1", "sheet-ossian", "Ossian, the turncoat");
  });

  it("says when it was not made", async () => {
    projectSheet.mockRejectedValue(new Error("Only a GM can make a block from a sheet."));
    const user = userEvent.setup();
    render(<ProjectModal campaignId="camp1" sheetId="s" name="Ossian Vale" onMade={vi.fn()} onClose={vi.fn()} />);
    await user.click(screen.getByRole("button", { name: "Make the block" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Only a GM can make a block from a sheet.");
  });
});

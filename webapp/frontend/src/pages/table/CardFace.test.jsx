/**
 * What a card says, by what it is (TB-087 to TB-097).
 */

import { render, screen } from "@testing-library/react";
import { CardFace, hasMore } from "./CardFace.jsx";
import { displayTitle, kindOf, sourceOf } from "./cardKinds.js";
import { HOSTILE, expectInert } from "../../wiki/inert.js";

const gen = (tool_id, output, title = "A card") => ({ snapshot: { kind: "generation", tool_id, title, output } });

describe("a card's face", () => {
  it("marks each rumour's truth in a word (TB-090)", () => {
    render(
      <CardFace
        card={gen("rumor", {
          rumors: [
            { text: "The ferry runs empty at night.", truth: "true" },
            { text: "The heron is a familiar.", truth: "false" },
          ],
        })}
      />,
    );
    expect(screen.getByText("true")).toHaveClass("truth--true");
    expect(screen.getByText("false")).toHaveClass("truth--false");
  });

  it("keeps a random table as rolls and results (TB-091)", () => {
    render(<CardFace card={gen("random_table", { entries: [{ roll: 1, text: "A bell" }, { roll: 2, text: "Footprints" }] })} />);
    expect(screen.getAllByRole("row")).toHaveLength(2);
    expect(screen.getByRole("cell", { name: "Footprints" })).toBeInTheDocument();
  });

  it("gives loot its flavour, how many and what it is worth (TB-092)", () => {
    render(
      <CardFace
        card={gen("loot_parcel", {
          flavor: "Wet, locked, and lighter than it looks.",
          items: [{ name: "Blackfen antidote", qty: 2, est_value: 90, currency: "sp" }],
        })}
      />,
    );
    expect(screen.getByText("Wet, locked, and lighter than it looks.")).toBeInTheDocument();
    expect(screen.getByRole("listitem")).toHaveTextContent("Blackfen antidote × 2 · 90 sp");
  });

  it("puts a read-aloud's one-liner above its paragraph (TB-089)", () => {
    render(<CardFace card={gen("description", { one_liner: "Hot metal.", paragraph: "The yard smells of iron." })} />);
    expect(screen.getByText("Hot metal.")).toHaveClass("fc__flavour");
    expect(screen.getByText("The yard smells of iron.")).toHaveClass("fc__read");
  });

  it("shows a prep sheet's first two parts, and the rest with Show more (TB-094)", () => {
    const card = gen("session_prep", {
      strong_start: "The ferry is waiting.",
      scenes: ["The coast road", "The ferry"],
      secrets_and_clues: ["The warrant is dated in the future."],
    });
    const { rerender } = render(<CardFace card={card} />);
    expect(screen.queryByText(/dated in the future/)).not.toBeInTheDocument();
    expect(hasMore(card)).toBe(true);
    rerender(<CardFace card={card} open />);
    expect(screen.getByText(/dated in the future/)).toBeInTheDocument();
  });

  it("keeps a generated NPC's secret for Show more, and off the stage (TB-026, TB-095)", () => {
    const card = gen("instant_npc", { name: "Odile", want: "the ledger", secret: "She stamped it.", voice_cue: "Clipped." });
    const { rerender } = render(<CardFace card={card} stage />);
    expect(screen.getByText("Wants the ledger")).toBeInTheDocument();
    expect(screen.queryByText("She stamped it.")).not.toBeInTheDocument();
    rerender(<CardFace card={card} open />);
    expect(screen.getByText("She stamped it.")).toBeInTheDocument();
  });

  it("links a name the server resolved in a wiki card's summary (D296)", () => {
    const card = {
      snapshot: { kind: "lore", entry_type: "settlement", title: "Hold", summary: "Under [[The sea wall|the sea wall]] by [[Elsewhere|a place]]." },
      links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
    };
    const { container } = render(<CardFace card={card} open />);
    expect(screen.getByRole("link", { name: "the sea wall" })).toHaveAttribute("href", "/campaigns/7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22/wiki/5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11");
    expect(screen.queryByRole("link", { name: "a place" })).not.toBeInTheDocument();
    expect(container).not.toHaveTextContent("[[");
  });

  it("draws nothing a member typed on a card as an image or a link (D296)", () => {
    const card = {
      snapshot: { kind: "lore", entry_type: "settlement", title: "Hold", summary: HOSTILE },
      links: [{ target: "The sea wall", id: "5b1f6d2e-1c3a-4e7b-9a10-0d6f2c4e8a11", campaign_id: "7c2e8a40-3b5d-4f19-8e21-1a7d3b5c9f22" }],
    };
    const { container } = render(<CardFace card={card} open />);
    expect(screen.getByRole("link", { name: "the wall" })).toBeInTheDocument();
    expectInert(container);
  });

  it("reads wiki links in a wiki card's summary as their words (#1135)", () => {
    const card = {
      snapshot: { kind: "lore", entry_type: "settlement", title: "Hold", summary: "Under [[The sea wall|the sea wall]]." },
    };
    const { container } = render(<CardFace card={card} open />);
    expect(screen.getByText("Under the sea wall.")).toBeInTheDocument();
    expect(container).not.toHaveTextContent("[[");
  });

  it("gives a wiki card its summary and today's stat block, labelled by the game", () => {
    const card = {
      snapshot: { kind: "lore", entry_type: "creature", title: "Adder", summary: "A snake.", stats: { values: { ac: 19, perception: "+12" } } },
    };
    const label = (type, key) => (key === "perception" ? "Perception" : null);
    const { rerender } = render(<CardFace card={card} statLabel={label} />);
    expect(screen.getByText("AC 19 · Perception +12")).toBeInTheDocument();
    rerender(<CardFace card={card} stage statLabel={label} />);
    expect(screen.getByLabelText("Stat block")).toBeInTheDocument();
    expect(screen.getByText("Perception")).toBeInTheDocument();
  });

  it("falls back to the flat text for a shape it does not know (TB-097)", () => {
    render(<CardFace card={gen("new_tool", { lines: ["One", "Two"] })} />);
    expect(screen.getByText(/• One/)).toBeInTheDocument();
  });

  it("reads a written note's text", () => {
    render(<CardFace card={{ snapshot: { kind: "note", title: "Heron", summary: "Ines asked twice." } }} />);
    expect(screen.getByText("Ines asked twice.")).toBeInTheDocument();
  });
});

describe("what a card is, and where it came from (TB-024)", () => {
  it("names the kind from the entry, the tool or the rule", () => {
    expect(kindOf({ snapshot: { kind: "lore", entry_type: "settlement" } })).toBe("Place");
    expect(kindOf({ snapshot: { kind: "generation", tool_id: "rumor" } })).toBe("Rumours");
    expect(kindOf({ snapshot: { kind: "generation", tool_id: "description", output: { flavor: "Tar." } } })).toBe("Flavour");
    expect(kindOf({ snapshot: { kind: "rule", entry_kind: "creature" } })).toBe("Creature");
    expect(kindOf({ snapshot: { kind: "note" } })).toBe("Note");
  });

  it("says a rule's level with its kind, as the drawing does, whenever the snapshot has one", () => {
    expect(kindOf({ snapshot: { kind: "rule", entry_kind: "creature", level: 2 } })).toBe("Creature 2");
    // 0 and −1 are real levels, not missing ones.
    expect(kindOf({ snapshot: { kind: "rule", entry_kind: "creature", level: 0 } })).toBe("Creature 0");
    expect(kindOf({ snapshot: { kind: "rule", entry_kind: "creature", level: -1 } })).toBe("Creature -1");
    expect(kindOf({ snapshot: { kind: "rule", entry_kind: "spell", level: null } })).toBe("Spell");
    expect(kindOf({ snapshot: { kind: "rule", level: 3 } })).toBe("Rule 3");
    // Only the rules carry a level; a wiki creature is its type alone.
    expect(kindOf({ snapshot: { kind: "lore", entry_type: "creature", level: 3 } })).toBe("Creature");
  });

  it("says where it came from", () => {
    expect(sourceOf({ snapshot: { kind: "lore" } }).label).toBe("From the wiki");
    expect(sourceOf({ snapshot: { kind: "generation" } }).label).toBe("Generated");
    expect(sourceOf({ snapshot: { kind: "rule" } }).label).toBe("From the rules");
    expect(sourceOf({ snapshot: { kind: "note" } }).label).toBe("Note");
  });

  it("is Untitled rather than an empty header (TB-087)", () => {
    expect(displayTitle({ snapshot: { kind: "note", title: "  " } })).toBe("Untitled");
  });
});

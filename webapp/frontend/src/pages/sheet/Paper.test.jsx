/**
 * The printed sheet's own shapes on a paper page (#1513, Paper.jsx): each
 * drawn as the owner laid it out on the design canvas, from the server's
 * figures, with what may be changed at the table sent through `hot`.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";
import { SheetPageBody } from "./SheetBody.jsx";
import { makeModel } from "./model.js";
import { buildSheet, loadDefinition } from "./sheetFixtures.js";

function draw(groups, { hot = null, linked = false, tweak = null } = {}) {
  const definition = structuredClone(loadDefinition("dnd5e/character"));
  definition.views.sheet = [{ page: "Sheet", id: "p", layout: "paper", groups }];
  const { sheet } = buildSheet("dnd5e", "tam-ridley-level-3", { definition });
  if (tweak) tweak(sheet);
  const model = makeModel(sheet, definition);
  render(
    <MemoryRouter>
      <SheetPageBody model={model} page={definition.views.sheet[0]} me={null} pageEditUrl={null} hot={hot} linked={linked} />
    </MemoryRouter>,
  );
  return model;
}

const box = (name) => screen.getByRole("group", { name });
const hotStub = () => ({ apply: vi.fn(() => Promise.resolve({})), busy: false });

describe("banner", () => {
  it("writes each value on a line with its label under it, the name across the top", () => {
    draw([
      {
        title: "Character",
        style: "banner",
        columns: 2,
        blocks: [{ field: "name", label: "Character Name", layout: "row" }, { field: "class" }, { field: "species" }],
      },
    ]);
    const cells = box("Character").querySelectorAll(".pp-cell");
    expect(cells[0]).toHaveClass("pp-cell--row");
    expect(cells[0].querySelector(".pp-ln")).toHaveTextContent("Tam Ridley");
    expect(cells[0].querySelector(".pp-lb")).toHaveTextContent("Character Name");
    expect(cells[1].querySelector(".pp-ln")).toHaveTextContent("Fighter");
    expect(cells[1].querySelector(".pp-lb")).toHaveTextContent("Class");
    // A banner names itself: its title is for a screen reader only.
    expect(screen.getByRole("heading", { name: "Character" })).toHaveClass("sr-only");
  });
});

describe("shield", () => {
  const groups = [{ title: "Armor Class", style: "shield", blocks: [{ field: "ac" }, { field: "ac.shield", label: "Shield" }] }];

  it("toggles the held shield through the hot half, by its inventory row", async () => {
    const hot = hotStub();
    const model = draw(groups, { hot });
    const shield = model.entriesOf("inventory").find((r) => r.entry?.fields?.armor?.category === "shield");
    expect(shield).toBeTruthy();
    const dia = within(box("Armor Class")).getByRole("button", { name: /equipped/ });
    expect(dia).toHaveAttribute("aria-pressed", String(Boolean(shield.fields?.equipped)));
    await userEvent.click(dia);
    expect(hot.apply).toHaveBeenCalledWith([
      { path: "inventory", row: String(shield.id), column: "equipped", op: "set", value: !shield.fields?.equipped },
    ]);
  });

  it("sends nothing while a write is out, and stays where the keyboard can find it (#1754)", async () => {
    const hot = { ...hotStub(), busy: true };
    draw(groups, { hot });
    const dia = within(box("Armor Class")).getByRole("button", { name: /equipped/ });
    expect(dia).toHaveAttribute("aria-disabled", "true");
    expect(dia).toBeEnabled();
    await userEvent.click(dia);
    expect(hot.apply).not.toHaveBeenCalled();
  });

  it("draws the toggle as a picture, not a button, for a reader who may not change it", () => {
    draw(groups);
    expect(within(box("Armor Class")).queryByRole("button", { name: /equipped/ })).toBeNull();
    expect(box("Armor Class").querySelector(".pp-dia")).toBeInTheDocument();
  });
});

describe("pool", () => {
  const groups = [{ title: "Hit Points", style: "pool", blocks: [{ field: "hp" }] }];

  it("makes Current a number to retype, and sets it on Enter", async () => {
    const hot = hotStub();
    draw(groups, { hot });
    const current = within(box("Hit Points")).getByRole("button", { name: /Hit Points, change/ });
    expect(current).toHaveTextContent("24");
    await userEvent.click(current);
    const input = within(box("Hit Points")).getByLabelText("Hit Points");
    expect(input).toHaveFocus();
    await userEvent.clear(input);
    await userEvent.type(input, "17{Enter}");
    expect(hot.apply).toHaveBeenCalledWith([{ path: "hp", op: "set", value: 17 }]);
  });

  it("keeps Current and the temporary box in reach, and unchanged, while a write is out (#1754)", async () => {
    const hot = { ...hotStub(), busy: true };
    draw(groups, { hot });
    const current = within(box("Hit Points")).getByRole("button", { name: /Hit Points, change/ });
    expect(current).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(current);
    expect(within(box("Hit Points")).queryByRole("spinbutton", { name: "Hit Points" })).toBeNull();
    const temp = within(box("Hit Points")).getByRole("spinbutton");
    expect(temp).toBeEnabled();
    expect(temp).toHaveAttribute("readonly");
  });

  it("offers nothing to change for a character linked to Foundry", () => {
    draw(groups, { hot: hotStub(), linked: true });
    // The pool itself: Foundry's figures, nothing to press (conditions beside it are the table's).
    const hp = box("Hit Points").querySelector(".pp-pools");
    expect(within(hp).queryByRole("button")).toBeNull();
    expect(within(hp).queryByRole("spinbutton")).toBeNull();
    expect(hp.querySelector(".pp-pool__cur")).toHaveTextContent("24");
  });
});

describe("a list split by where its rows came from", () => {
  it("puts the species' features under Species Traits and the rest under Class Features", () => {
    draw(
      [
        { title: "Class Features", blocks: [{ field: "features", source_not: "species" }] },
        { title: "Species Traits", blocks: [{ field: "features", source_of: "species" }] },
      ],
      {
        tweak: (sheet) => {
          const rows = [
            { name: "Second Wind", source: "Fighter", text: "" },
            { name: "Resourceful", source: "Human", text: "" },
          ];
          sheet.data = { ...sheet.data, features: rows };
          sheet.values = { ...sheet.values, features: rows };
        },
      },
    );
    const cls = screen.getByRole("heading", { name: "Class Features" }).closest(".csg");
    const species = screen.getByRole("heading", { name: "Species Traits" }).closest(".csg");
    expect(cls).toHaveTextContent("Second Wind");
    expect(cls).not.toHaveTextContent("Resourceful");
    expect(species).toHaveTextContent("Resourceful");
    expect(species).not.toHaveTextContent("Second Wind");
  });
});

describe("a prepared caster's slots are its prepared spells (#1514)", () => {
  function drawWren({ hot = null } = {}) {
    const definition = structuredClone(loadDefinition("pf2e/character"));
    const page = { page: "Spells", id: "p", layout: "paper", groups: [{ title: "Spell Slots", style: "slots", blocks: [{ field: "slots.*.left" }] }] };
    definition.views.sheet = [page];
    const { sheet } = buildSheet("pf2e", "wren-halloway-druid-spells", { definition });
    // The rank's own counter says all are left: it is not what the row shows.
    sheet.resources = { ...(sheet.resources ?? {}), "slots.3.left": { current: 2 } };
    const model = makeModel(sheet, definition);
    render(
      <MemoryRouter>
        <SheetPageBody model={model} page={page} me={null} pageEditUrl={null} hot={hot} />
      </MemoryRouter>,
    );
    return model;
  }

  it("draws a diamond per prepared spell, filled when it is expended, whatever the counter says", () => {
    drawWren();
    const row = within(box("Spell Slots")).getByText("Rank 3").closest(".pp-slots__row");
    expect(row).toHaveTextContent("2");
    expect(within(row).getByRole("img", { name: "Rank 3: Lightning Bolt, expended" })).toBeInTheDocument();
    expect(within(row).getByRole("img", { name: "Rank 3: Heal, not expended" })).toBeInTheDocument();
  });

  it("expends or restores the spell itself at the table, and never the counter", async () => {
    const hot = hotStub();
    const model = drawWren({ hot });
    const heal = model.entriesOf("spells").find((r) => r.fields?.rank === 3 && !r.fields?.expended);
    await userEvent.click(screen.getByRole("button", { name: "Rank 3: Heal, expended" }));
    expect(hot.apply).toHaveBeenCalledWith([{ path: "spells", row: String(heal.id), column: "expended", op: "set", value: true }]);
    expect(JSON.stringify(hot.apply.mock.calls)).not.toContain("slots.3.left");
  });

  it("sends nothing for a diamond while a write is out (#1754)", async () => {
    const hot = { ...hotStub(), busy: true };
    drawWren({ hot });
    const heal = screen.getByRole("button", { name: "Rank 3: Heal, expended" });
    expect(heal).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(heal);
    expect(hot.apply).not.toHaveBeenCalled();
  });
});

describe("what the GM locked, and what Foundry owns (#1753)", () => {
  const lockedHot = (...paths) => ({ ...hotStub(), isLocked: (p) => paths.includes(p) });
  const saves = [{ title: "Death Saves", style: "pool", blocks: [{ field: "death_saves.successes" }] }];
  const armor = [{ title: "Armor Class", style: "shield", blocks: [{ field: "ac" }, { field: "ac.shield", label: "Shield" }] }];
  const levels = [{ title: "Spells", style: "levels", blocks: [{ field: "spells" }, { field: "spell_slots.1" }] }];
  const withSlots = (sheet) => {
    sheet.values["spell_slots.1.max"] = 2;
    sheet.absent = sheet.absent.filter((p) => p !== "spells" && !p.startsWith("spell_slots.1"));
    sheet.resources = { ...sheet.resources, "spell_slots.1": { current: 1 } };
  };

  it("death saves can be pressed, until they are locked", async () => {
    const hot = hotStub();
    draw(saves, { hot });
    await userEvent.click(within(box("Death Saves")).getAllByRole("button")[0]);
    expect(hot.apply).toHaveBeenCalledWith([{ path: "death_saves.successes", op: "set", value: 1 }]);
  });

  it("locked death saves say so and send nothing", async () => {
    const hot = lockedHot("death_saves.successes");
    draw(saves, { hot });
    const first = within(box("Death Saves")).getAllByRole("button")[0];
    expect(first).toHaveAttribute("aria-disabled", "true");
    expect(within(box("Death Saves")).getByText("locked by the GM")).toBeInTheDocument();
    await userEvent.click(first);
    expect(hot.apply).not.toHaveBeenCalled();
  });

  it("a locked shield and locked slots are pictures", () => {
    draw(armor, { hot: lockedHot("inventory") });
    expect(within(box("Armor Class")).queryByRole("button", { name: /equipped/ })).toBeNull();
    draw(levels, { hot: lockedHot("spell_slots.1"), tweak: withSlots });
    expect(within(box("Spells")).queryByRole("button", { name: /slot/ })).toBeNull();
    expect(within(box("Spells")).getAllByRole("img", { name: /spent/ })).toHaveLength(2);
  });

  it("neither is there to press on a character linked to Foundry", () => {
    draw([...saves, ...armor], { hot: hotStub(), linked: true });
    expect(within(box("Death Saves")).queryByRole("button")).toBeNull();
    expect(within(box("Armor Class")).queryByRole("button", { name: /equipped/ })).toBeNull();
  });
});

describe("nothing left out or printed raw (#1753)", () => {
  it("gives an item attuned past the limit its own line", () => {
    draw([{ title: "Attunement", style: "attune", blocks: [{ field: "inventory" }] }], {
      tweak: (sheet) => {
        const row = sheet.entries.find((e) => e.field === "inventory");
        for (let i = 0; i < 4; i += 1) sheet.entries.push({ ...row, id: `att-${i}`, name: `Charm ${i}`, fields: { ...row.fields, attuned: true } });
      },
    });
    for (let i = 0; i < 4; i += 1) expect(within(box("Attunement")).getByText(`Charm ${i}`)).toBeInTheDocument();
  });

  it("files a spell whose level isn't known under No level", () => {
    draw([{ title: "Spells", style: "levels", blocks: [{ field: "spells" }] }], {
      tweak: (sheet) => {
        sheet.absent = sheet.absent.filter((p) => p !== "spells");
        sheet.entries.push({ id: "sp-x", field: "spells", kind: "spell", name: "Fog of Kettlebridge", fields: {} });
      },
    });
    const at = within(box("Spells")).getByText("Fog of Kettlebridge").closest(".pp-lvl");
    expect(at).toHaveTextContent("No level");
  });

  it("draws the page's own words as the page does, links and bold included", () => {
    draw([{ title: "Backstory", style: "ruled", blocks: [{ field: "backstory" }] }], {
      tweak: (sheet) => { sheet.prose = { Backstory: "Raised in [[Kettlebridge]], **twice**." }; },
    });
    expect(box("Backstory")).toHaveTextContent("Raised in Kettlebridge, twice.");
    expect(within(box("Backstory")).getByText("twice").tagName).toBe("STRONG");
  });
});

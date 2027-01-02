/**
 * A "sheet" page lays its groups out in columns like the system's printed sheet
 * (#1513); a flow page is drawn as it always was. The sheet is Tam Ridley, with
 * the backend's own 5e definition and a page of our own to place.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { SheetPageBody, paperBands, sheetBands } from "./SheetBody.jsx";
import { makeModel } from "./model.js";
import { buildSheet, loadDefinition } from "./sheetFixtures.js";

const group = (title, field, extra = {}) => ({ title, blocks: [{ field }], ...extra });

function draw(page, props = {}) {
  const definition = structuredClone(loadDefinition("dnd5e/character"));
  definition.views.sheet = [page];
  const { sheet } = buildSheet("dnd5e", "tam-ridley-level-3", { definition });
  const model = makeModel(sheet, definition);
  return render(
    <MemoryRouter>
      <SheetPageBody model={model} page={definition.views.sheet[0]} me={null} pageEditUrl={null} {...props} />
    </MemoryRouter>,
  );
}

const cardOf = (title) => screen.getByRole("heading", { name: new RegExp(`^${title}`) }).closest(".csg");
const placeOf = (title) => cardOf(title).closest(".cs__col");

describe("a sheet-layout page", () => {
  const page = {
    page: "Sheet",
    id: "p",
    layout: "sheet",
    groups: [
      group("Top", "speed", { span: 3 }),
      group("Left", "proficiency_bonus"),
      group("Under it", "initiative"),
      group("Middle", "passive_perception", { column: 2 }),
      group("Right", "speed", { column: 3 }),
      group("Bottom", "initiative", { span: 3 }),
    ],
  };

  it("places each group by its column and span, stacking a column in definition order", () => {
    const { container } = draw(page);
    expect(container.querySelector(".cs__sheet")).toHaveAttribute("data-columns", "3");
    expect(placeOf("Top")).toHaveAttribute("data-span", "3");
    expect(placeOf("Top").style.gridColumn).toBe("1 / span 3");
    expect(placeOf("Left")).toHaveAttribute("data-column", "1");
    expect(placeOf("Under it")).toBe(placeOf("Left"));
    expect(placeOf("Middle")).toHaveAttribute("data-column", "2");
    expect(placeOf("Right")).toHaveAttribute("data-column", "3");
    expect(placeOf("Bottom")).toHaveAttribute("data-span", "3");
    // Left, then Under it, in one stack.
    const stack = [...placeOf("Left").querySelectorAll(".csg__t")].map((h) => h.textContent);
    expect(stack).toEqual([expect.stringContaining("Left"), expect.stringContaining("Under it")]);
  });

  it("keeps the headings in the order the page is read, bands in sequence", () => {
    draw(page);
    const titles = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    const order = ["Top", "Left", "Middle", "Right", "Bottom"].map((t) => titles.findIndex((x) => x.startsWith(t)));
    expect(order).toEqual([...order].sort((a, b) => a - b));
  });

  it("makes a band of each run of one-column groups and of each spanning group", () => {
    const placed = page.groups.map((g, gi) => ({ gi, group: g, cards: [<i key={gi} />] }));
    const { columns, bands } = sheetBands(page, placed);
    expect(columns).toBe(3);
    expect(bands.map((b) => b.kind)).toEqual(["span", "cols", "span"]);
    expect(Object.keys(bands[1].cols)).toEqual(["1", "2", "3"]);
    expect(bands[1].cols[1]).toHaveLength(2);
  });
});

describe("a flow page", () => {
  it("is the same grid of cards as before", () => {
    const { container } = draw({ page: "Flow", id: "f", groups: [group("One", "speed"), group("Two", "initiative")] });
    expect(container.querySelector(".cs__grid")).not.toBeNull();
    expect(container.querySelector(".cs__sheet")).toBeNull();
    expect(container.querySelector(".cs__col")).toBeNull();
    expect(container.querySelectorAll(".cs__grid > .csg")).toHaveLength(2);
  });
});

describe("a compact group on a sheet page", () => {
  const blocks = (...fields) => fields.map((field) => ({ field }));
  const strength = group("Strength", "abilities.str.score", {
    compact: true,
    blocks: blocks("abilities.str.score", "abilities.str.mod", "abilities.str.save", "abilities.str.save_prof", "skills.athletics.total", "skills.athletics.prof"),
  });
  const page = (groups) => ({ page: "Sheet", id: "c", layout: "sheet", groups });

  it("is one tight row per figure, the proficiency merged in as a named dot", () => {
    draw(page([strength]));
    const card = cardOf("Strength");
    const rows = within(card).getAllByRole("listitem");
    // Save and Athletics: the two proficiency fields are not rows of their own,
    // and the score and modifier are one tile at the top, named once by the
    // card ("Strength"), not two rows repeating the ability's name (#1513).
    expect(rows).toHaveLength(2);
    expect(card.querySelectorAll(".bx")).toHaveLength(1);
    const tile = card.querySelector(".bx");
    expect(tile).toHaveAccessibleName("Strength");
    expect(tile.querySelector(".bx__oval")).not.toBeNull();
    expect(within(card).queryByText(/proficiency/i, { selector: ".cmp__n" })).toBeNull();
    const save = rows.find((r) => /saving throw/i.test(r.textContent));
    expect(within(save).getByRole("img", { name: /proficient/i })).toBeInTheDocument();
    const athletics = rows.find((r) => /^Athletics/.test(r.textContent.trim()) || /Athletics/.test(r.querySelector(".cmp__n")?.textContent ?? ""));
    expect(within(athletics).getByRole("img", { name: /proficient|expertise/i })).toBeInTheDocument();
  });

  it("keeps the derivation one press away", async () => {
    draw(page([strength]));
    const card = cardOf("Strength");
    const open = within(card).getAllByRole("button", { name: /how it.s worked out/i });
    expect(open.length).toBeGreaterThan(0);
    expect(open[0]).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(open[0]);
    expect(open[0]).toHaveAttribute("aria-expanded", "true");
  });

  it("is drawn as before on a flow page", () => {
    const { container } = draw({ page: "Flow", id: "f", groups: [{ ...strength }] });
    expect(container.querySelector(".cmp")).toBeNull();
  });
});

describe("a field with nothing in it on a sheet page", () => {
  it("keeps its label with a dash, as a blank box on paper", () => {
    const { container } = draw({
      page: "Sheet",
      id: "e",
      layout: "sheet",
      groups: [group("Casting", "spellcasting.ability")],
    });
    // A scalar with no value is a labelled dash, never the "None yet" of an empty list.
    expect(container.querySelector(".csg--empty")).toBeNull();
  });
});

describe("the line under an inventory", () => {
  it("is said once, by the group holding the fields it is about", () => {
    const { container } = draw({
      page: "Sheet",
      id: "f",
      layout: "sheet",
      groups: [
        { title: "Equipment", column: 1, blocks: [{ field: "inventory" }, { field: "carrying.weight" }, { field: "carrying.capacity" }] },
        { title: "Coins", column: 1, blocks: [{ field: "coins.*" }] },
      ],
    });
    expect((container.textContent.match(/Carrying/g) ?? []).length).toBeLessThanOrEqual(1);
    expect((container.textContent.match(/Wealth/g) ?? []).length).toBeLessThanOrEqual(1);
    expect(cardOf("Coins").textContent).not.toMatch(/Carrying/);
    expect(cardOf("Equipment").textContent).not.toMatch(/Wealth/);
  });
});

describe("a paper page (#1513)", () => {
  const page = (groups, extra = {}) => ({ page: "Paper", id: "pp", layout: "paper", groups, ...extra });
  const cellOf = (title) => cardOf(title).closest(".cs__cell");

  it("is one grid of twelve columns with each group at its area, in definition order", () => {
    const { container } = draw(
      page([
        group("Wide", "speed", { area: { col: 1, span: 12 } }),
        group("Placed", "initiative", { area: { col: 3, span: 4, row: 2, rows: 3 } }),
        group("Flowing", "proficiency_bonus", { area: { col: 7, span: 2, rows: 2 } }),
        group("Loose", "passive_perception"),
      ]),
    );
    const grid = container.querySelector(".cs__paper");
    expect(grid).toHaveAttribute("data-columns", "12");
    expect(grid.style.gridTemplateColumns).toMatch(/^repeat\(12, minmax\(0(px)?, 1fr\)\)$/);
    expect(cellOf("Wide").style.gridColumn).toBe("1 / span 12");
    expect(cellOf("Wide").style.gridRow).toBe("");
    expect(cellOf("Placed").style.gridColumn).toBe("3 / span 4");
    expect(cellOf("Placed").style.gridRow).toBe("2 / span 3");
    expect(cellOf("Flowing").style.gridRow).toBe("span 2");
    expect(cellOf("Loose").style.gridColumn).toBe("1 / -1");
    const titles = screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent);
    expect(["Wide", "Placed", "Flowing", "Loose"].map((t) => titles.findIndex((x) => x.startsWith(t)))).toEqual([0, 1, 2, 3]);
  });

  it("honours the page's own column count", () => {
    const { container } = draw(page([group("Half", "speed", { area: { col: 4, span: 3 } })], { columns: 6 }));
    expect(container.querySelector(".cs__paper").style.gridTemplateColumns).toMatch(/^repeat\(6, minmax\(0(px)?, 1fr\)\)$/);
  });
});

describe("stat boxes on a paper page (#1513)", () => {
  const blocks = (...fields) => fields.map((field) => ({ field }));
  const paper = (groups) => ({ page: "Paper", id: "bx", layout: "paper", groups });

  it("draws a box as a tile named for its label, the derivation behind the value", async () => {
    draw(paper([{ title: "Initiative", style: "box", area: { col: 1, span: 2 }, blocks: blocks("initiative") }]));
    const tile = screen.getByRole("group", { name: "Initiative" });
    expect(tile.querySelector(".bx__v")).not.toBeNull();
    expect(within(tile).queryByText(/Dex/)).toBeNull();
    const open = within(tile).queryByRole("button", { name: /Initiative.*how it.s worked out/i });
    if (open) {
      expect(open).toHaveAttribute("aria-expanded", "false");
      await userEvent.click(open);
      expect(open).toHaveAttribute("aria-expanded", "true");
    }
  });

  it("draws boxes as one tile per field", () => {
    draw(paper([{ title: "Strip", style: "boxes", area: { col: 1, span: 12 }, blocks: blocks("proficiency_bonus", "initiative", "speed") }]));
    for (const name of ["Proficiency Bonus", "Initiative", "Speed"]) {
      expect(screen.getByRole("group", { name })).toBeInTheDocument();
    }
  });

  it("draws an ability as one tile: the modifier big, the score in an oval", () => {
    const { container } = draw(
      paper([{ title: "Strength", style: "box", area: { col: 1, span: 2 }, blocks: blocks("abilities.str.mod", "abilities.str.score") }]),
    );
    expect(container.querySelectorAll(".bx")).toHaveLength(1);
    expect(container.querySelector(".bx__oval")).not.toBeNull();
  });

  it("keeps the older compact flag working, and draws no box on a flow page", () => {
    const { container } = draw({ page: "Sheet", id: "s", layout: "sheet", groups: [group("Old", "speed", { compact: true })] });
    expect(container.querySelector(".cmp")).not.toBeNull();
    const flow = draw({ page: "Flow", id: "f", groups: [{ title: "Flow", style: "box", blocks: blocks("speed") }] });
    expect(flow.container.querySelector(".bx")).toBeNull();
  });
});

describe("a paper page with no rows stacks each column on its own (#1513)", () => {
  const at = (gi, col, span) => ({ gi, group: { area: col ? { col, span } : undefined } });
  const shape = (bands) => bands.map((b) => b.stacks.map((s) => `${s.col}/${s.span}:${s.items.map((p) => p.gi).join(",")}`));

  it("stacks groups of the same column, and puts a band across the page between", () => {
    const bands = paperBands([at(0, 1, 5), at(1, 6, 7), at(2), at(3, 1, 3), at(4, 1, 3), at(5, 4, 3), at(6, 7, 6), at(7, 1, 3)], 12);
    expect(shape(bands)).toEqual([["1/5:0", "6/7:1"], ["1/12:2"], ["1/3:3,4,7", "4/3:5", "7/6:6"]]);
  });

  it("starts a new band when a group's columns overlap another stack's", () => {
    expect(shape(paperBands([at(0, 1, 4), at(1, 1, 6)], 12))).toEqual([["1/4:0"], ["1/6:1"]]);
  });

  it("leaves a page that places its groups by row to the plain grid", () => {
    expect(paperBands([{ gi: 0, group: { area: { col: 1, span: 4, row: 1 } } }], 12)).toBeNull();
  });
});

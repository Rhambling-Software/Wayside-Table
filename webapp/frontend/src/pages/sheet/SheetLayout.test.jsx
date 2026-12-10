/**
 * A "sheet" page lays its groups out in columns like the system's printed sheet
 * (#1513); a flow page is drawn as it always was. The sheet is Tam Ridley, with
 * the backend's own 5e definition and a page of our own to place.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { SheetPageBody, sheetBands } from "./SheetBody.jsx";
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
    // Score, modifier, save, Athletics: the two proficiency fields are not rows of their own.
    expect(rows).toHaveLength(4);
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

/**
 * A "sheet" page lays its groups out in columns like the system's printed sheet
 * (#1513); a flow page is drawn as it always was. The sheet is Tam Ridley, with
 * the backend's own 5e definition and a page of our own to place.
 */

import { render, screen } from "@testing-library/react";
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

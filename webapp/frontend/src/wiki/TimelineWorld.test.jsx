import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { AGE_LABEL_MAX, WorldCell, afterChoices, placeAfter, worldText } from "./TimelineWorld.jsx";
import { incompleteRows, rowsOnWire } from "./editorText.js";
import { HARPTOS } from "../calendar/testCalendars.js";

const day = (y, m, d, extra = {}) => ({ y, m, d, precision: "day", about: false, ...extra });
const LINES = [
  { id: "s1", kind: "session", title: "Session 1", world_label: "5 Hammer, 1492 DR", world_sort: 1000 },
  { id: "s2", kind: "session", title: "Session 2", world_label: "9 Hammer, 1492 DR", world_sort: 1004 },
  { id: "x", kind: "session", title: "Undated", world_label: null, world_sort: null },
];

function setup({ row, rows, definition = HARPTOS, isGm = true, lines = LINES } = {}) {
  const onChange = vi.fn();
  const r = row ?? { id: "ev1", title: "The fall" };
  render(
    <MemoryRouter>
      <WorldCell
        row={r}
        rows={rows ?? [r]}
        onChange={onChange}
        context={{ definition, lines }}
        entryId="e1"
        isGm={isGm}
        campaignId="c1"
      />
    </MemoryRouter>,
  );
  return onChange;
}

describe("a timeline event's 'In the world'", () => {
  it("points a GM at the calendar when there is none, and shows a player nothing", () => {
    setup({ definition: null });
    expect(screen.getByRole("link", { name: "Set up the calendar" })).toHaveAttribute(
      "href",
      "/campaigns/c1/settings/calendar",
    );
  });

  it("shows a player nothing without a calendar", () => {
    const { container } = render(
      <MemoryRouter>
        <WorldCell row={{ id: "a" }} rows={[]} onChange={() => {}} context={{ definition: null, lines: [] }} entryId="e1" isGm={false} campaignId="c1" />
      </MemoryRouter>,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("starts as 'No date' and offers a date or an age", () => {
    setup();
    expect(screen.getByRole("radio", { name: "No date" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "A date" })).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: "An age" })).toBeInTheDocument();
  });

  it("switches to a date and offers the precision picker", async () => {
    const onChange = setup();
    await userEvent.click(screen.getByRole("radio", { name: "A date" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ _mode: "date" }));
  });

  it("says a dated event's date", () => {
    setup({ row: { id: "ev1", title: "The fall", world_date: day(1492, 0, 9, { sort: 12 }) } });
    expect(screen.getByRole("button", { name: "Date of The fall: 9 Hammer, 1492 DR" })).toBeInTheDocument();
  });

  it("limits an age's label to 60 characters", () => {
    setup({ row: { id: "ev1", title: "The fall", _mode: "age", named_age: { label: "", sort: null } } });
    expect(screen.getByRole("textbox", { name: "Age for The fall" })).toHaveAttribute("maxlength", String(AGE_LABEL_MAX));
    expect(AGE_LABEL_MAX).toBe(60);
  });

  it("puts an age halfway between the item it comes after and the next", async () => {
    const onChange = setup({ row: { id: "ev1", title: "The fall", _mode: "age", named_age: { label: "Ash", sort: null } } });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "The fall comes after" }), "line:s1");
    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ named_age: { label: "Ash", sort: 1002 }, _after: "line:s1" }),
    );
  });

  it("puts an age before everything at the very beginning", async () => {
    const onChange = setup({ row: { id: "ev1", title: "The fall", _mode: "age", named_age: { label: "Ash", sort: null } } });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "The fall comes after" }), "__start");
    expect(onChange.mock.calls[0][0].named_age.sort).toBe(999);
  });
});

describe("placing an age", () => {
  it("lists dated lines and this page's other events, in order, without its own and the undated", () => {
    const rows = [
      { id: "ev1", title: "The fall" },
      { id: "ev2", title: "The crossing", world_date: day(1492, 0, 20) },
      { id: "ev3", title: "A bygone age", named_age: { label: "Old times", sort: -5 } },
    ];
    const out = afterChoices({ definition: HARPTOS, lines: LINES, rows, row: rows[0], entryId: "e1" });
    expect(out.map((c) => c.key)).toEqual(["row:ev3", "line:s1", "line:s2", "row:ev2"]);
  });

  it("places after the last item one day on, and before the first one day back", () => {
    const choices = [{ sort: 10 }, { sort: 20 }];
    expect(placeAfter(choices, choices[1])).toBe(21);
    expect(placeAfter(choices, null)).toBe(9);
    expect(placeAfter([], null)).toBe(0);
  });

  it("skips items on the same day to find a real neighbour", () => {
    const choices = [{ sort: 10 }, { sort: 10 }, { sort: 14 }];
    expect(placeAfter(choices, choices[0])).toBe(12);
  });
});

describe("what an event says in the article", () => {
  it("reads a date by the calendar, and an age as its label", () => {
    expect(worldText(HARPTOS, { world_date: day(1492, 0, 9, { sort: 3 }) })).toEqual({ text: "9 Hammer, 1492 DR", age: false });
    expect(worldText(HARPTOS, { world_date: day(200, 0, 1, { precision: "year", about: true }) }).text).toBe("about 200 DR");
    expect(worldText(HARPTOS, { named_age: { label: "the Age of Ash", sort: 1 } })).toEqual({ text: "the Age of Ash", age: true });
    expect(worldText(HARPTOS, {})).toBeNull();
  });
});

describe("what a save sends", () => {
  it("leaves the sort number off a date, which the server works out itself", () => {
    const rows = [{ id: "e", title: "x", world_date: day(1, 0, 1, { sort: 0 }), _mode: "date" }];
    expect(rowsOnWire(rows, ["title"])[0].world_date).toEqual(day(1, 0, 1));
    expect(Object.keys(rowsOnWire(rows, ["title"])[0])).not.toContain("_mode");
  });

  it("will not send an age with no place or no name", () => {
    expect(incompleteRows([], [{ id: "e", title: "x", named_age: { label: "Ash", sort: null } }])).toEqual(["event"]);
    expect(incompleteRows([], [{ id: "e", title: "x", named_age: { label: " ", sort: 3 } }])).toEqual(["event"]);
    expect(incompleteRows([], [{ id: "e", title: "x", named_age: { label: "Ash", sort: 3 } }])).toEqual([]);
  });
});

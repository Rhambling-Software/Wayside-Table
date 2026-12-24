import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { CalendarEditor } from "./CalendarEditor.jsx";
import { HARPTOS } from "./testCalendars.js";

const show = (definition = HARPTOS) =>
  render(
    <MemoryRouter>
      <CalendarEditor campaignId="c1" start={{ definition }} onSaved={() => {}} onDirty={() => {}} />
    </MemoryRouter>,
  );
const lengthBox = () => screen.getByRole("spinbutton", { name: "Days in a week" });
const names = () => screen.queryAllByRole("textbox", { name: /^Name of day/ }).map((x) => x.value);
const WEEK = HARPTOS.week.names;

describe("the length of the week (#1719)", () => {
  it("keeps the names while another length is typed over it", async () => {
    show();
    await userEvent.clear(lengthBox());
    expect(names()).toEqual(WEEK);
    await userEvent.type(lengthBox(), "10");
    expect(names()).toEqual([...WEEK, "", "", ""]);
  });

  it("gives the cut names back when the week grows again, with what was renamed meanwhile", async () => {
    show();
    await userEvent.clear(lengthBox());
    await userEvent.type(lengthBox(), "2");
    expect(names()).toEqual(WEEK.slice(0, 2));
    const first = screen.getByRole("textbox", { name: "Name of day 1 of the week" });
    await userEvent.clear(first);
    await userEvent.type(first, "Moonday");
    await userEvent.clear(lengthBox());
    await userEvent.type(lengthBox(), "7");
    expect(names()).toEqual(["Moonday", ...WEEK.slice(1)]);
  });

  it("keeps the day year 1 begins on", async () => {
    show();
    const begins = screen.getByRole("combobox", { name: "Year 1 begins on" });
    await userEvent.selectOptions(begins, "3");
    await userEvent.clear(lengthBox());
    await userEvent.type(lengthBox(), "10");
    expect(begins).toHaveValue("3");
  });

  it("shows the length in use again when the box is left empty", async () => {
    show();
    await userEvent.clear(lengthBox());
    await userEvent.tab();
    expect(lengthBox()).toHaveValue(7);
  });
});

describe("the list of months, from the keyboard (#1723)", () => {
  // The festival and leap days are lists of their own.
  const [FIRST, SECOND] = HARPTOS.months.filter((m) => !m.kind || m.kind === "month").map((m) => m.name);
  const THREE = { ...HARPTOS, months: [...HARPTOS.months, { ...HARPTOS.months[0], id: "ches", name: "Ches" }] };
  const button = (name) => screen.getByRole("button", { name });

  it("goes with the month that moved, to the arrow that still works", async () => {
    show(THREE);
    await userEvent.click(button("Move Ches up"));
    await waitFor(() => expect(button("Move Ches up")).toHaveFocus());
    await userEvent.click(button("Move Ches up"));
    await waitFor(() => expect(button("Move Ches down")).toHaveFocus());
    expect(button("Move Ches up")).toBeDisabled();
  });

  it("goes to the next month’s Remove when one is removed", async () => {
    show(THREE);
    await userEvent.click(button(`Remove ${FIRST}`));
    await waitFor(() => expect(button(`Remove ${SECOND}`)).toHaveFocus());
    // A calendar needs a month, so the last one's Remove is off.
    await userEvent.click(button(`Remove ${SECOND}`));
    await waitFor(() => expect(button("Add a month")).toHaveFocus());
  });

  it("says what is wrong with a box, with the box", async () => {
    show();
    const name = screen.getByRole("textbox", { name: "Name of month 1" });
    const days = screen.getByRole("spinbutton", { name: `Days in ${FIRST}` });
    await userEvent.clear(days);
    expect(days).toBeInvalid();
    expect(days).toHaveAccessibleDescription(`${FIRST} needs a whole number of days.`);
    expect(name).toBeValid();
    await userEvent.clear(name);
    expect(name).toBeInvalid();
    expect(name).toHaveAccessibleDescription("Every month and day needs a name.");
  });
});

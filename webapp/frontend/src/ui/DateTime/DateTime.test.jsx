import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DateTime } from "./index.jsx";

// jsdom has no date-picker UI to drive, so the day is set the way the browser
// would set it: one change event carrying the ISO day. Everything else is a
// select, and userEvent works those as a person would.
const setDay = (v) => fireEvent.change(screen.getByLabelText("Day"), { target: { value: v } });

describe("DateTime", () => {
  it("is one named group of four named controls", () => {
    render(<DateTime label="When" value="2026-09-22T20:00" />);
    const group = screen.getByRole("group", { name: "When" });
    expect(group).toBeInTheDocument();
    expect(screen.getByLabelText("Day")).toHaveValue("2026-09-22");
    expect(screen.getByRole("combobox", { name: "Hour" })).toHaveValue("8");
    expect(screen.getByRole("combobox", { name: "Minute" })).toHaveValue("00");
    expect(screen.getByRole("combobox", { name: "AM or PM" })).toHaveValue("PM");
  });

  it("reports a wall clock, unconverted, when a part changes", async () => {
    const onChange = vi.fn();
    render(<DateTime label="When" value="2026-09-22T20:00" onChange={onChange} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Hour" }), "9");
    expect(onChange).toHaveBeenLastCalledWith("2026-09-22T21:00");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "AM or PM" }), "AM");
    expect(onChange).toHaveBeenLastCalledWith("2026-09-22T08:00");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Minute" }), "30");
    expect(onChange).toHaveBeenLastCalledWith("2026-09-22T20:30");
  });

  it("offers the quarter hours, and keeps a minute that is off them", async () => {
    const onChange = vi.fn();
    render(<DateTime label="When" value="2026-09-22T20:07" onChange={onChange} />);
    expect(screen.getByRole("combobox", { name: "Minute" })).toHaveValue("07");
    expect(screen.getByRole("option", { name: ":07" })).toBeInTheDocument();
    expect(screen.getAllByRole("option", { name: /^:/ })).toHaveLength(5);
    // Changing another part does not round it.
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Hour" }), "9");
    expect(onChange).toHaveBeenLastCalledWith("2026-09-22T21:07");
  });

  it("reads an instant as the wall clock it shows, ignoring the zone", () => {
    render(<DateTime label="When" value="2026-09-22T20:00:00Z" />);
    expect(screen.getByRole("combobox", { name: "Hour" })).toHaveValue("8");
    expect(screen.getByRole("combobox", { name: "AM or PM" })).toHaveValue("PM");
  });

  it("with no day, the time waits and the row says why", () => {
    render(<DateTime label="When" value={null} />);
    expect(screen.getByRole("combobox", { name: "Hour" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Minute" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "AM or PM" })).toBeDisabled();
    expect(screen.getByRole("group", { name: "When" })).toHaveAccessibleDescription(
      /Pick a day, and the time opens./,
    );
  });

  it("a day on its own is a value; the time joins it after", async () => {
    const onChange = vi.fn();
    const { rerender } = render(<DateTime label="When" value={null} onChange={onChange} />);
    setDay("2026-10-05");
    expect(onChange).toHaveBeenLastCalledWith("2026-10-05");
    rerender(<DateTime label="When" value="2026-10-05" onChange={onChange} />);
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Hour" }), "8");
    expect(onChange).toHaveBeenLastCalledWith("2026-10-05T20:00");
  });

  it("clearing the day clears the value", () => {
    const onChange = vi.fn();
    render(<DateTime label="When" value="2026-09-22T20:00" onChange={onChange} />);
    setDay("");
    expect(onChange).toHaveBeenLastCalledWith(null);
  });

  it("carries its hint and its error, and marks the day invalid", () => {
    render(<DateTime label="When" value="2026-09-21T20:00" hint="The campaign's clock." error="That is in the past." />);
    expect(screen.getByRole("group", { name: "When" })).toHaveAccessibleDescription(
      "The campaign's clock. That is in the past.",
    );
    expect(screen.getByLabelText("Day")).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText("That is in the past.")).toHaveClass("form__err");
    expect(screen.getByRole("alert")).toHaveTextContent("That is in the past.");
  });
});

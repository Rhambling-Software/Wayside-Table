import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { DateField, DatePicker } from "./DatePicker.jsx";
import { HARPTOS, TENDAYS } from "./testCalendars.js";

const day = (y, m, d, extra = {}) => ({ y, m, d, precision: "day", about: false, ...extra });

describe("DatePicker", () => {
  it("draws a column for each day of the week, headed by its name", () => {
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={() => {}} />);
    const grid = screen.getByRole("grid");
    const heads = within(grid).getAllByRole("columnheader");
    expect(heads.map((h) => h.textContent)).toEqual(["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
    expect(within(grid).getAllByRole("gridcell").filter((c) => c.querySelector("button"))).toHaveLength(31);
  });

  it("draws ten columns for a tenday, numbered when the week has no names", () => {
    render(<DatePicker definition={TENDAYS} initial={day(3, 0, 1)} onChange={() => {}} />);
    const heads = screen.getAllByRole("columnheader");
    expect(heads).toHaveLength(10);
    expect(heads[0]).toHaveTextContent("1");
    expect(heads[9]).toHaveTextContent("10");
  });

  it("picks a day by clicking it", async () => {
    const onChange = vi.fn();
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: /^12 Hammer, 1492 DR/ }));
    expect(onChange).toHaveBeenCalledWith({ y: 1492, m: 0, d: 12, precision: "day", about: false });
  });

  it("shows the festival day as its own cell, after the month, and picks it", async () => {
    const onChange = vi.fn();
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={onChange} />);
    const cell = screen.getByRole("button", { name: /^Midwinter, 1492 DR/ });
    await userEvent.click(cell);
    expect(onChange).toHaveBeenCalledWith(day(1492, 1, 1));
  });

  it("moves with the arrow keys, a week with up and down, and over the month's edge", async () => {
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 29)} onChange={() => {}} />);
    screen.getByRole("button", { name: /^29 Hammer/ }).focus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: /^30 Hammer/ })).toHaveFocus();
    // The next day after the 30th is the festival day, then the next month.
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: /^Midwinter/ })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(screen.getByRole("button", { name: /^1 Alturiak/ })).toHaveFocus();
    await userEvent.keyboard("{ArrowDown}");
    expect(screen.getByRole("button", { name: /^8 Alturiak/ })).toHaveFocus();
    await userEvent.keyboard("{ArrowUp}");
    expect(screen.getByRole("button", { name: /^1 Alturiak/ })).toHaveFocus();
  });

  it("Home and End go to the ends of the row; PageDown and PageUp change the month, Shift the year", async () => {
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 10)} onChange={() => {}} />);
    screen.getByRole("button", { name: /^10 Hammer/ }).focus();
    await userEvent.keyboard("{Home}");
    const first = document.activeElement;
    expect(first.dataset.col).toBe("0");
    await userEvent.keyboard("{End}");
    expect(document.activeElement.dataset.col).toBe("6");
    await userEvent.keyboard("{PageDown}");
    expect(document.activeElement).toHaveAccessibleName(/Alturiak, 1492 DR/);
    await userEvent.keyboard("{PageUp}");
    expect(document.activeElement).toHaveAccessibleName(/Hammer, 1492 DR/);
    await userEvent.keyboard("{Shift>}{PageDown}{/Shift}");
    expect(document.activeElement).toHaveAccessibleName(/Hammer, 1493 DR/);
  });

  it("has one tab stop in the grid: the day under the cursor", () => {
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={() => {}} />);
    const stops = within(screen.getByRole("grid"))
      .getAllByRole("button")
      .filter((b) => b.tabIndex === 0);
    expect(stops).toHaveLength(1);
    expect(stops[0]).toHaveAccessibleName(/^5 Hammer/);
  });

  it("picks with Enter", async () => {
    const onChange = vi.fn();
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={onChange} />);
    screen.getByRole("button", { name: /^5 Hammer/ }).focus();
    await userEvent.keyboard("{ArrowRight}{Enter}");
    expect(onChange).toHaveBeenCalledWith(day(1492, 0, 6));
  });

  it("reads years before year 1 with the era's before label, and steps over year 0", async () => {
    render(<DatePicker definition={HARPTOS} initial={day(1, 0, 1)} onChange={() => {}} />);
    expect(screen.getByRole("combobox", { name: "Era" })).toHaveValue("after");
    await userEvent.click(screen.getByRole("button", { name: "Previous year" }));
    expect(screen.getByRole("spinbutton", { name: "Year" })).toHaveValue(1);
    expect(screen.getByRole("combobox", { name: "Era" })).toHaveValue("before");
    expect(screen.getByRole("option", { name: "before DR" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^1 Hammer, 1 before DR/ })).toBeInTheDocument();
  });

  it("shows just the year number when the calendar's era has no label", () => {
    const bare = { ...HARPTOS, era: { label: "", before_label: "" } };
    render(<DatePicker definition={bare} initial={day(1, 0, 1)} onChange={() => {}} />);
    expect(screen.getByRole("spinbutton", { name: "Year" })).toHaveValue(1);
    expect(screen.queryByRole("combobox", { name: "Era" })).not.toBeInTheDocument();
    expect(screen.queryByText(/after year 0/)).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^1 Hammer, 1(,|$)/ })).toBeInTheDocument();
  });

  it("keeps '200 before DR' for a year before 1 when a before label is set", async () => {
    render(<DatePicker definition={HARPTOS} initial={day(-200, 0, 1)} onChange={() => {}} />);
    expect(screen.getByRole("spinbutton", { name: "Year" })).toHaveValue(200);
    expect(screen.getByRole("option", { name: "before DR" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^1 Hammer, 200 before DR/ })).toBeInTheDocument();
  });

  it("says the moons' phases as text, for the day in focus", async () => {
    render(<DatePicker definition={HARPTOS} initial={day(1, 0, 15)} onChange={() => {}} />);
    expect(screen.getByRole("button", { name: /^15 Hammer, 1 DR.*Selûne full/ })).toBeInTheDocument();
    expect(screen.getByText("15 Hammer, 1 DR: Selûne full.")).toBeInTheDocument();
    // Each day's own name already says it: said again on every arrow key, the
    // line would talk over the day.
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("leaves a day out of the week with no weekday", () => {
    render(<DatePicker definition={HARPTOS} initial={day(1492, 0, 5)} onChange={() => {}} />);
    const name = screen.getByRole("button", { name: /^Midwinter, 1492 DR/ }).getAttribute("aria-label");
    expect(name).not.toMatch(/Mon|Tue|Wed|Thu|Fri|Sat|Sun/);
  });
});

describe("DateField", () => {
  it("says the date, and opens the picker in a dialog", async () => {
    const onChange = vi.fn();
    render(<DateField definition={HARPTOS} label="Started on" value={day(1492, 0, 5)} onChange={onChange} />);
    const open = screen.getByRole("button", { name: "Started on: 5 Hammer, 1492 DR" });
    await userEvent.click(open);
    const dialog = await screen.findByRole("dialog", { name: "Started on" });
    await userEvent.click(within(dialog).getByRole("button", { name: /^9 Hammer/ }));
    expect(onChange).toHaveBeenCalledWith(day(1492, 0, 9));
  });

  it("offers Day, Month and Year with About, and says year-only dates", async () => {
    const onChange = vi.fn();
    render(<DateField definition={HARPTOS} label="In the world" allowPrecision clearable onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: /^In the world:/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: "Year" }));
    await userEvent.click(within(dialog).getByRole("checkbox", { name: "About" }));
    const year = within(dialog).getByRole("spinbutton", { name: "Year" });
    await userEvent.clear(year);
    await userEvent.type(year, "800");
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this date" }));
    expect(onChange).toHaveBeenCalledWith({ y: 800, m: 0, d: 1, precision: "year", about: true });
  });

  it("picks a month with its year", async () => {
    const onChange = vi.fn();
    render(<DateField definition={HARPTOS} label="In the world" allowPrecision onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: /^In the world:/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(within(dialog).getByRole("radio", { name: "Month" }));
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Month" }), "Alturiak");
    await userEvent.click(within(dialog).getByRole("button", { name: "Use this date" }));
    expect(onChange).toHaveBeenCalledWith({ y: 1, m: 2, d: 1, precision: "month", about: false });
  });

  it("a day needs picking before 'Use this date' works, and says so", async () => {
    render(<DateField definition={HARPTOS} label="In the world" allowPrecision onChange={() => {}} />);
    await userEvent.click(screen.getByRole("button", { name: /^In the world:/ }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: "Use this date" })).toHaveAttribute("aria-disabled", "true");
    expect(within(dialog).getByText("Pick a day first.")).toBeInTheDocument();
  });

  it("can be cleared", async () => {
    const onChange = vi.fn();
    render(<DateField definition={HARPTOS} label="In the world" clearable value={day(5, 0, 1)} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: "Clear In the world" }));
    expect(onChange).toHaveBeenCalledWith(null);
  });

  describe("a day already chosen, when a month or year is turned to (#1719)", () => {
    const open = async (props) => {
      const onChange = vi.fn();
      render(<DateField definition={HARPTOS} label="In the world" value={day(1492, 0, 5)} onChange={onChange} {...props} />);
      await userEvent.click(screen.getByRole("button", { name: /^In the world:/ }));
      return { onChange, dialog: await screen.findByRole("dialog") };
    };
    const use = (dialog) => userEvent.click(within(dialog).getByRole("button", { name: "Use this date" }));

    it("uses the year on show", async () => {
      const { onChange, dialog } = await open({ allowPrecision: true });
      const year = within(dialog).getByRole("spinbutton", { name: "Year" });
      await userEvent.clear(year);
      await userEvent.type(year, "1500");
      expect(within(dialog).getByRole("gridcell", { selected: true })).toHaveTextContent("5");
      await use(dialog);
      expect(onChange).toHaveBeenCalledExactlyOnceWith(day(1500, 0, 5));
    });

    it("uses the month on show, on the same day", async () => {
      const { onChange, dialog } = await open({ allowPrecision: true });
      await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Month" }), "Alturiak");
      await use(dialog);
      expect(onChange).toHaveBeenCalledExactlyOnceWith(day(1492, 2, 5));
    });

    it("uses the month the keyboard turned to", async () => {
      const { onChange, dialog } = await open({ allowPrecision: true });
      within(dialog).getByRole("button", { name: /^5 Hammer/ }).focus();
      await userEvent.keyboard("{Shift>}{PageDown}{/Shift}");
      await use(dialog);
      expect(onChange).toHaveBeenCalledExactlyOnceWith(day(1493, 0, 5));
    });

    it("keeps the day when the arrow keys only look around", async () => {
      const { onChange, dialog } = await open({ allowPrecision: true });
      within(dialog).getByRole("button", { name: /^5 Hammer/ }).focus();
      await userEvent.keyboard("{ArrowRight}");
      await use(dialog);
      expect(onChange).toHaveBeenCalledExactlyOnceWith(day(1492, 0, 5));
    });

    it("chooses nothing by itself when no day was chosen", async () => {
      const { dialog } = await open({ allowPrecision: true, value: null });
      await userEvent.click(within(dialog).getByRole("button", { name: "Next year" }));
      expect(within(dialog).getByRole("button", { name: "Use this date" })).toHaveAttribute("aria-disabled", "true");
    });

    it("does not save or close a picker that takes the day you press", async () => {
      const { onChange, dialog } = await open({});
      await userEvent.click(within(dialog).getByRole("button", { name: "Next year" }));
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });
  });
});

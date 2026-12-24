import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Tabs, TabPanel } from "./index.jsx";

const TABS = [
  { id: "upcoming", label: "Upcoming", count: 3 },
  { id: "completed", label: "Completed", count: 41 },
  { id: "cancelled", label: "Cancelled" },
];

function setup(active = "upcoming") {
  const onChange = vi.fn();
  render(<Tabs idPrefix="t-" label="Sessions" tabs={TABS} active={active} onChange={onChange} />);
  return onChange;
}

describe("Tabs", () => {
  it("is a named tablist whose selected tab is the one showing", () => {
    setup();
    expect(screen.getByRole("tablist", { name: "Sessions" })).toBeInTheDocument();
    expect(screen.getByRole("tab", { selected: true })).toHaveAccessibleName(/Upcoming/);
    expect(screen.getAllByRole("tab")).toHaveLength(3);
  });

  it("puts the count inside the tab's name, not beside it", () => {
    setup();
    expect(screen.getByRole("tab", { name: /Completed.*41/ })).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: "Cancelled" })).toBeInTheDocument();
  });

  it("points each tab at its panel", () => {
    render(
      <div>
        <Tabs idPrefix="t-" tabs={TABS} active="upcoming" />
        <TabPanel idPrefix="t-" id="upcoming" active>
          Three to come.
        </TabPanel>
      </div>,
    );
    const tab = screen.getByRole("tab", { selected: true });
    const panel = screen.getByRole("tabpanel", { name: /Upcoming/ });
    expect(tab).toHaveAttribute("aria-controls", panel.id);
  });

  it("reports the tab that was clicked", async () => {
    const onChange = setup();
    await userEvent.click(screen.getByRole("tab", { name: "Cancelled" }));
    expect(onChange).toHaveBeenCalledWith("cancelled");
  });

  it("is one tab stop, and the arrows move along it", async () => {
    const onChange = setup("upcoming");
    await userEvent.tab();
    expect(screen.getByRole("tab", { selected: true })).toHaveFocus();
    await userEvent.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith("completed");
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(onChange).toHaveBeenLastCalledWith("cancelled");
  });

  it("can still be reached when the tab showing is not one of them (#1761)", async () => {
    setup("gone");
    await userEvent.tab();
    expect(screen.getByRole("tab", { name: /Upcoming/ })).toHaveFocus();
  });

  it("Home and End go to the ends", async () => {
    const onChange = setup("completed");
    await userEvent.tab();
    await userEvent.keyboard("{End}");
    expect(onChange).toHaveBeenLastCalledWith("cancelled");
    await userEvent.keyboard("{Home}");
    expect(onChange).toHaveBeenLastCalledWith("upcoming");
  });
});

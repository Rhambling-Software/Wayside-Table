import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Segmented } from "./index.jsx";

const OPTIONS = [
  { value: "vote", label: "Let them vote" },
  { value: "direct", label: "I set the time" },
  { value: "tentative", label: "Pencilled in" },
];

function setup(value = "vote") {
  const onChange = vi.fn();
  render(<Segmented label="How the time is chosen" options={OPTIONS} value={value} onChange={onChange} />);
  return onChange;
}

describe("Segmented", () => {
  it("is one named group with one answer", () => {
    setup();
    const group = screen.getByRole("radiogroup", { name: "How the time is chosen" });
    expect(group).toBeInTheDocument();
    expect(screen.getAllByRole("radio")).toHaveLength(3);
    expect(screen.getByRole("radio", { name: "Let them vote" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "I set the time" })).not.toBeChecked();
  });

  it("reports the value that was clicked", async () => {
    const onChange = setup();
    await userEvent.click(screen.getByRole("radio", { name: "Pencilled in" }));
    expect(onChange).toHaveBeenCalledWith("tentative");
  });

  it("is one tab stop: the current choice", async () => {
    setup("direct");
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: "I set the time" })).toHaveFocus();
  });

  it("is still one tab stop with nothing chosen yet: the first", async () => {
    setup(null);
    expect(screen.getAllByRole("radio").filter((r) => r.getAttribute("aria-checked") === "true")).toHaveLength(0);
    await userEvent.tab();
    expect(screen.getByRole("radio", { name: "Let them vote" })).toHaveFocus();
  });

  it("the arrow keys move the choice, and wrap", async () => {
    const onChange = setup("vote");
    await userEvent.tab();
    await userEvent.keyboard("{ArrowRight}");
    expect(onChange).toHaveBeenLastCalledWith("direct");
    await userEvent.keyboard("{ArrowLeft}{ArrowLeft}");
    expect(onChange).toHaveBeenLastCalledWith("tentative");
  });

  it("Home and End go to the ends", async () => {
    const onChange = setup("direct");
    await userEvent.tab();
    await userEvent.keyboard("{End}");
    expect(onChange).toHaveBeenLastCalledWith("tentative");
    await userEvent.keyboard("{Home}");
    expect(onChange).toHaveBeenLastCalledWith("vote");
  });
});

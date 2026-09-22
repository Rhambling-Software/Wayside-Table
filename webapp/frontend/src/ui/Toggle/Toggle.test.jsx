import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Toggle } from "./index.jsx";

describe("Toggle", () => {
  it("is a switch named by the row's label, saying whether it is on", () => {
    render(<Toggle label="Make this a recurring series" checked />);
    expect(screen.getByRole("switch", { name: "Make this a recurring series" })).toBeChecked();
  });

  it("reports the opposite of what it is when clicked", async () => {
    const onChange = vi.fn();
    render(<Toggle label="Bring the same people" checked={false} onChange={onChange} />);
    await userEvent.click(screen.getByRole("switch", { name: "Bring the same people" }));
    expect(onChange).toHaveBeenCalledWith(true);
  });

  it("can be worked from the keyboard", async () => {
    const onChange = vi.fn();
    render(<Toggle label="Remind me" checked onChange={onChange} />);
    await userEvent.tab();
    expect(screen.getByRole("switch", { name: "Remind me" })).toHaveFocus();
    await userEvent.keyboard(" ");
    expect(onChange).toHaveBeenCalledWith(false);
  });

  it("carries the helper as its description", () => {
    render(<Toggle label="New members need my approval" hint="You see the request before they are in." />);
    expect(screen.getByRole("switch")).toHaveAccessibleDescription("You see the request before they are in.");
  });

  it("why: stays focusable, says the reason, and will not fire", async () => {
    const onChange = vi.fn();
    render(<Toggle label="Rewrite the summaries" checked why="The erasure is running." onChange={onChange} />);
    const sw = screen.getByRole("switch");
    expect(sw).toHaveAttribute("aria-disabled", "true");
    expect(sw).not.toBeDisabled();
    expect(sw).toHaveAccessibleDescription("The erasure is running.");
    expect(screen.getByText("The erasure is running.")).toBeVisible();
    await userEvent.click(sw);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("plain disabled stays a real disabled button", () => {
    render(<Toggle label="Nope" disabled />);
    expect(screen.getByRole("switch")).toBeDisabled();
  });
});

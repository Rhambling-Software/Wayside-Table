import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SaveState } from "./index.jsx";

const AT = new Date(2026, 8, 21, 21, 14);

describe("SaveState", () => {
  it("saved: names the time it landed, politely", () => {
    render(<SaveState state="saved" at={AT} />);
    const line = screen.getByRole("status");
    expect(line).toHaveTextContent("Saved at 21:14");
    expect(line).toHaveAttribute("aria-live", "polite");
    expect(line).toHaveClass("save");
    expect(line).not.toHaveClass("save--warn");
  });

  it("saved: says so even with no time to give", () => {
    render(<SaveState state="saved" />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
  });

  it("saving: the spinner, politely", () => {
    const { container } = render(<SaveState state="saving" />);
    const line = screen.getByRole("status");
    expect(line).toHaveTextContent("Saving…");
    expect(line).toHaveAttribute("aria-live", "polite");
    expect(container.querySelector(".spin")).toHaveAttribute("aria-hidden", "true");
  });

  it("failed: an alert that says where the text is, and Try again fires", async () => {
    const onRetry = vi.fn();
    render(<SaveState state="failed" onRetry={onRetry} />);
    const line = screen.getByRole("alert");
    expect(line).toHaveTextContent("Not saved. Your changes are still here, and on this device.");
    expect(line).toHaveClass("save--warn");
    expect(line).not.toHaveAttribute("aria-live");
    const link = screen.getByRole("button", { name: "Try again" });
    expect(link).toHaveClass("linkish");
    await userEvent.click(link);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("conflict: an alert naming who and when, and See what changed fires", async () => {
    const onSee = vi.fn();
    render(<SaveState state="conflict" who="Dana" when="a minute ago" onSee={onSee} />);
    const line = screen.getByRole("alert");
    expect(line).toHaveTextContent("Dana changed this sheet a minute ago.");
    expect(line).toHaveClass("save--warn");
    const link = screen.getByRole("button", { name: "See what changed" });
    expect(link).toHaveClass("linkish");
    await userEvent.click(link);
    expect(onSee).toHaveBeenCalledTimes(1);
  });

  it("the warning states carry the warning icon, not colour alone", () => {
    const { container } = render(<SaveState state="failed" />);
    expect(container.querySelector('[data-icon="warning"]')).toBeInTheDocument();
  });

  it("is one node across states, so the live region survives the change", () => {
    const { container, rerender } = render(<SaveState state="saving" />);
    const first = container.querySelector(".save");
    rerender(<SaveState state="saved" at={AT} />);
    expect(container.querySelector(".save")).toBe(first);
    expect(first).toHaveTextContent("Saved at 21:14");
  });
});

describe("SaveState, blank and with a note", () => {
  it("blank: keeps the line and says nothing until there is a time to give", () => {
    const { rerender } = render(<SaveState state="saved" blank />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
    rerender(<SaveState state="saved" at={AT} blank />);
    expect(screen.getByRole("status")).toHaveTextContent("Saved at 21:14");
  });

  it("failed with a note: the page's words, an alert, and no Try again", () => {
    render(<SaveState state="failed" note="Not saved. That part is the GM's." />);
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved. That part is the GM's.");
    expect(screen.queryByRole("button")).toBeNull();
  });
});

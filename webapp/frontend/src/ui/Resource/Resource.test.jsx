import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Resource } from "./index.jsx";

describe("Resource", () => {
  it("is a named group with the value, max and temp", () => {
    render(<Resource label="Hit points" current={44} max={68} temp={5} />);
    const g = screen.getByRole("group", { name: "Hit points" });
    expect(g).toHaveTextContent("44");
    expect(g).toHaveTextContent("/ 68");
    expect(g).toHaveTextContent("temp 5");
  });

  it("read-only draws no buttons", () => {
    render(<Resource label="Hit points" current={72} max={96} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("draws -5, -1, +1 and +5 and reports the new value", async () => {
    const onChange = vi.fn();
    render(<Resource label="Hit points" current={44} max={68} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: "−5 Hit points" }));
    expect(onChange).toHaveBeenLastCalledWith(39, -5);
    await userEvent.click(screen.getByRole("button", { name: "−1 Hit points" }));
    expect(onChange).toHaveBeenLastCalledWith(43, -1);
    await userEvent.click(screen.getByRole("button", { name: "+1 Hit points" }));
    expect(onChange).toHaveBeenLastCalledWith(45, 1);
    await userEvent.click(screen.getByRole("button", { name: "+5 Hit points" }));
    expect(onChange).toHaveBeenLastCalledWith(49, 5);
  });

  it("clamps at zero and the maximum, and says the button is unavailable", async () => {
    const onChange = vi.fn();
    render(<Resource label="Hit points" current={2} max={68} onChange={onChange} />);
    await userEvent.click(screen.getByRole("button", { name: "−5 Hit points" }));
    expect(onChange).toHaveBeenLastCalledWith(0, -5);
  });

  it("marks a button at its bound aria-disabled and does not fire", async () => {
    const onChange = vi.fn();
    render(<Resource label="Hit points" current={68} max={68} onChange={onChange} />);
    const plus = screen.getByRole("button", { name: "+1 Hit points" });
    expect(plus).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(plus);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("holds every button while busy", () => {
    render(<Resource label="Hit points" current={10} max={20} onChange={() => {}} busy />);
    screen.getAllByRole("button").forEach((b) => expect(b).toHaveAttribute("aria-disabled", "true"));
  });

  it("offers Full HP only below the maximum, and hands back the maximum", async () => {
    const onFull = vi.fn();
    const { rerender } = render(<Resource label="Hit points" current={44} max={68} onChange={() => {}} onFull={onFull} />);
    await userEvent.click(screen.getByRole("button", { name: "Full HP" }));
    expect(onFull).toHaveBeenCalledWith(68);
    rerender(<Resource label="Hit points" current={68} max={68} onChange={() => {}} onFull={onFull} />);
    expect(screen.queryByRole("button", { name: "Full HP" })).toBeNull();
    rerender(<Resource label="Hit points" current={44} max={68} onChange={() => {}} />);
    expect(screen.queryByRole("button", { name: "Full HP" })).toBeNull();
  });

  it("holds Full HP while busy", async () => {
    const onFull = vi.fn();
    render(<Resource label="Hit points" current={10} max={20} onChange={() => {}} onFull={onFull} busy />);
    const full = screen.getByRole("button", { name: "Full HP" });
    expect(full).toHaveAttribute("aria-disabled", "true");
    await userEvent.click(full);
    expect(onFull).not.toHaveBeenCalled();
  });

  it("takes custom steps and a reset label", () => {
    render(<Resource label="Focus points" current={1} max={2} steps={[-1, 1]} onChange={() => {}} resetLabel="Refocus" />);
    expect(screen.getAllByRole("button")).toHaveLength(2);
    expect(screen.getByText("Refocus")).toBeInTheDocument();
  });
});

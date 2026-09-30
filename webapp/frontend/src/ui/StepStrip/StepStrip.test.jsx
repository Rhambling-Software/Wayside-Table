import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { StepStrip } from "./index.jsx";

const STEPS = [
  { id: "class", label: "Class", state: "done" },
  { id: "origin", label: "Origin", state: "on" },
  { id: "scores", label: "Ability scores", state: "todo" },
];

describe("StepStrip", () => {
  it("is an ordered list of the steps", () => {
    render(<StepStrip label="Start a character" steps={STEPS} />);
    expect(screen.getByRole("list", { name: "Start a character" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
  });

  it("says each state in text, and marks the current step", () => {
    render(<StepStrip steps={STEPS} />);
    expect(screen.getByText("Class").closest("li")).toHaveTextContent("Class, done");
    expect(screen.getByText("Origin").closest("[aria-current]")).toHaveAttribute("aria-current", "step");
    expect(screen.getByText("Ability scores").closest("li")).toHaveTextContent("to do");
  });

  it("hides the tick glyph from assistive technology", () => {
    const { container } = render(<StepStrip steps={STEPS} />);
    const tick = container.querySelector(".wiz__tick");
    expect(tick).toHaveAttribute("aria-hidden", "true");
  });

  it("with onStep, done and current steps are buttons named with their state; to do is not", async () => {
    const onStep = vi.fn();
    render(<StepStrip steps={STEPS} onStep={onStep} />);
    expect(screen.getAllByRole("button")).toHaveLength(2);
    await userEvent.click(screen.getByRole("button", { name: "Class, done" }));
    expect(onStep).toHaveBeenCalledWith("class");
    expect(screen.getByRole("button", { name: "Origin, current step" })).toHaveAttribute("aria-current", "step");
    expect(screen.queryByRole("button", { name: /Ability scores/ })).toBeNull();
  });
});

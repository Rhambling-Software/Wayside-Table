import { render, screen } from "@testing-library/react";
import { Dice } from "./index.jsx";

const ROLL = [
  { sides: 6, value: 5 },
  { sides: 6, value: 3 },
  { sides: 6, value: 1, dropped: true },
  { sides: 6, value: 4 },
];

describe("Dice", () => {
  it("shows every die, the total once, and the expression", () => {
    const { container } = render(<Dice dice={ROLL} total={12} expression="4d6, drop lowest" />);
    expect(container.querySelectorAll(".dice__row i")).toHaveLength(4);
    expect(screen.getByText("12")).toBeInTheDocument();
    expect(screen.getByText("4d6, drop lowest")).toBeInTheDocument();
  });

  it("marks the dropped die, in text as well as by the strike", () => {
    const { container } = render(<Dice dice={ROLL} total={12} />);
    const dropped = container.querySelectorAll(".is-drop");
    expect(dropped).toHaveLength(1);
    expect(dropped[0]).toHaveTextContent("1 dropped");
  });

  it("has nothing to press: it never rolls", () => {
    render(<Dice dice={ROLL} total={12} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("draws without a total or an expression", () => {
    const { container } = render(<Dice dice={[{ sides: 10, value: 6 }]} />);
    expect(container.querySelector(".dice__total")).toBeNull();
  });
});

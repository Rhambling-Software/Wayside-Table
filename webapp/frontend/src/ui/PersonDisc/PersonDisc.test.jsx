import { render, screen } from "@testing-library/react";
import { PersonDisc, Person } from "./index.jsx";

describe("PersonDisc", () => {
  it("is decorative when it has no name", () => {
    const { container } = render(<PersonDisc initial="P" pc={2} />);
    expect(container.querySelector(".who__disc")).toHaveAttribute("aria-hidden", "true");
  });

  it("carries an accessible name when given one", () => {
    render(<PersonDisc initial="P" pc={2} name="Priya" />);
    expect(screen.getByRole("img", { name: "Priya" })).toBeInTheDocument();
  });

  it("wears its person colour as data-pc", () => {
    const { container } = render(<PersonDisc initial="P" pc={2} name="Priya" />);
    expect(container.querySelector(".who__disc")).toHaveAttribute("data-pc", "2");
  });

  it("gm and off both win over pc — no data-pc", () => {
    const { container: a } = render(<PersonDisc initial="D" gm pc={2} name="Dana" />);
    expect(a.querySelector(".who__disc")).not.toHaveAttribute("data-pc");
    expect(a.querySelector(".who__disc")).toHaveClass("who__disc--gm");

    const { container: b } = render(<PersonDisc initial="H" off pc={4} name="Halvard" />);
    expect(b.querySelector(".who__disc")).not.toHaveAttribute("data-pc");
    expect(b.querySelector(".who__disc")).toHaveClass("who__disc--off");
  });
});

describe("Person", () => {
  it("shows the disc and the name", () => {
    render(<Person initial="P" pc={2} name="Priya" />);
    expect(screen.getByText("Priya")).toBeInTheDocument();
  });

  it("puts pronouns after the name, styled apart from it", () => {
    render(<Person initial="P" pc={2} name="Priya" pronouns="she/her" />);
    const pron = screen.getByText("she/her");
    expect(pron).toHaveClass("mem__pron");
  });
});

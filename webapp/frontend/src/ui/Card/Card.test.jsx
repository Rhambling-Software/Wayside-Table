import { render, screen } from "@testing-library/react";
import { Card, Panel } from "./index.jsx";

describe("Card", () => {
  it("is a div wearing .card by default", () => {
    const { container } = render(<Card>The Amberwake Accord</Card>);
    expect(container.firstChild.tagName).toBe("DIV");
    expect(container.firstChild).toHaveClass("card");
    expect(screen.getByText("The Amberwake Accord")).toBeInTheDocument();
  });

  it("lifts with card--lift", () => {
    const { container } = render(<Card lift>Session 14</Card>);
    expect(container.firstChild).toHaveClass("card", "card--lift");
  });

  it("renders as a different element via `as`", () => {
    const { container } = render(<Card as="article">Ossian Vale</Card>);
    expect(container.firstChild.tagName).toBe("ARTICLE");
    expect(container.firstChild).toHaveClass("card");
  });

  it("Panel wears .panel", () => {
    const { container } = render(<Panel>Body</Panel>);
    expect(container.firstChild).toHaveClass("panel");
  });
});

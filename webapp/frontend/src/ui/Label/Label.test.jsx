import { render, screen } from "@testing-library/react";
import { Label } from "./index.jsx";

describe("Label", () => {
  it("renders a span wearing .label by default", () => {
    render(<Label>This week</Label>);
    const el = screen.getByText("This week");
    expect(el.tagName).toBe("SPAN");
    expect(el).toHaveClass("label");
  });

  it("renders the element given by `as`", () => {
    render(<Label as="dt">GM</Label>);
    const el = screen.getByText("GM");
    expect(el.tagName).toBe("DT");
    expect(el).toHaveClass("label");
  });
});

import { render, screen } from "@testing-library/react";
import { Meter } from "./index.jsx";

describe("Meter", () => {
  it("is a meter with value, min, max and a label", () => {
    render(<Meter value={812} max={1200} label="812 of 1200 AI credits used" />);
    const m = screen.getByRole("meter", { name: "812 of 1200 AI credits used" });
    expect(m).toHaveAttribute("aria-valuenow", "812");
    expect(m).toHaveAttribute("aria-valuemin", "0");
    expect(m).toHaveAttribute("aria-valuemax", "1200");
  });

  it("defaults max to 100", () => {
    render(<Meter value={20} label="20 of 100 used" />);
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuemax", "100");
  });
});

import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Derivation } from "./index.jsx";

const TERMS = [
  { label: "", value: 10 },
  { label: "Dex", value: 4 },
  { label: "Prof", value: 8 },
  { label: "Item", value: 1 },
];

describe("Derivation", () => {
  it("shows the total once and the terms beneath", () => {
    const { container } = render(<Derivation total={23} terms={TERMS} />);
    expect(container.textContent.match(/23/g)).toHaveLength(1);
    expect(container.textContent).toContain("10 + Dex 4 + Prof 8 + Item 1");
    expect(container.textContent).not.toContain("=");
  });

  it("says a term whose label is its own figure once", () => {
    const { container } = render(
      <Derivation
        total={23}
        terms={[
          { label: "10", value: 10 },
          { label: "Dex", value: 4 },
          { label: " 8 ", value: 8 },
          { label: "Item", value: 1 },
        ]}
      />,
    );
    expect(container.textContent).toContain("10 + Dex 4 + 8 + Item 1");
    expect(container.textContent).not.toContain("10 10");
  });

  it("draws modifiers as more terms, negatives with a real minus", () => {
    render(<Derivation total={21} terms={TERMS} modifiers={[{ label: "Frightened", value: -2 }]} />);
    expect(screen.getByText(/Frightened −2/)).toBeInTheDocument();
  });

  it("has a real button that opens the terms", async () => {
    render(<Derivation total={23} terms={TERMS} />);
    const btn = screen.getByRole("button", { name: /how it.s worked out/i });
    expect(btn).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(btn);
    expect(btn).toHaveAttribute("aria-expanded", "true");
    expect(document.getElementById(btn.getAttribute("aria-controls"))).toHaveAttribute("data-open", "true");
  });

  it("has no button when it is not collapsible or has no terms", () => {
    const { rerender } = render(<Derivation total={2} terms={TERMS} collapsible={false} />);
    expect(screen.queryByRole("button")).toBeNull();
    rerender(<Derivation total={2} />);
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("can show only the terms, for a figure shown large beside it", () => {
    const { container } = render(<Derivation total={68} terms={TERMS} bare />);
    expect(container.textContent).not.toContain("68");
    expect(container.textContent).toContain("10 + Dex 4 + Prof 8 + Item 1");
  });

  it("says when the total was typed over", () => {
    render(<Derivation total={25} terms={TERMS} override="Set by the GM" />);
    expect(screen.getByText("Set by the GM")).toBeInTheDocument();
  });
});

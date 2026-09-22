import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Chip, ChipButton } from "./index.jsx";

describe("Chip", () => {
  it("is a plain standing fact, not a control", () => {
    render(<Chip>Proposed</Chip>);
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
    // The class is the contract: the kit draws the pill with it.
    expect(screen.getByText("Proposed")).toHaveClass("chip");
  });

  it("wears the kind it is given", () => {
    render(<Chip kind="gm">GMs only</Chip>);
    expect(screen.getByText("GMs only")).toHaveClass("chip", "chip--gm");
  });

  it("draws an icon beside the words when asked", () => {
    const { container } = render(<Chip kind="live" icon="live">Recording</Chip>);
    expect(container.querySelector('[data-icon="live"]')).toBeInTheDocument();
  });
});

describe("ChipButton", () => {
  it("is a button that says whether it is the choice", async () => {
    const onClick = vi.fn();
    render(
      <ChipButton pressed onClick={onClick}>
        The Drowned Bell
      </ChipButton>,
    );
    const b = screen.getByRole("button", { name: "The Drowned Bell", pressed: true });
    await userEvent.click(b);
    expect(onClick).toHaveBeenCalledTimes(1);
  });

  it("leaves aria-pressed off when it is not a choice at all", () => {
    render(<ChipButton>Add a tag</ChipButton>);
    expect(screen.getByRole("button")).not.toHaveAttribute("aria-pressed");
  });

  it("takes the role and state a row of them needs", () => {
    render(
      <div role="radiogroup" aria-label="Who can see it">
        <ChipButton role="radio" aria-checked="true" kind="gm">
          GMs only
        </ChipButton>
      </div>,
    );
    expect(screen.getByRole("radio", { name: "GMs only", checked: true })).toHaveClass("chip--gm");
  });
});

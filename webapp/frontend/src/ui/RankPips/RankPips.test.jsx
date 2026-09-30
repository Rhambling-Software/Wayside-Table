import { render, screen } from "@testing-library/react";
import { RankPips } from "./index.jsx";

const PF2E = ["untrained", "trained", "expert", "master", "legendary"];
const FIVE_E = ["none", "proficient", "expertise"];

describe("RankPips", () => {
  it("says the rank as text", () => {
    render(<RankPips value={2} scale={PF2E} />);
    expect(screen.getByText("expert")).toBeInTheDocument();
  });

  it("draws one pip fewer than the scale has names, filled up to the rank", () => {
    const { container } = render(<RankPips value={3} scale={PF2E} />);
    expect(container.querySelectorAll(".rank__pips i")).toHaveLength(4);
    expect(container.querySelectorAll(".rank__pips i.on")).toHaveLength(3);
  });

  it("hides the pips from assistive technology", () => {
    const { container } = render(<RankPips value={1} scale={FIVE_E} />);
    expect(container.querySelector(".rank__pips")).toHaveAttribute("aria-hidden", "true");
    expect(container.querySelectorAll(".rank__pips i")).toHaveLength(2);
  });

  it("keeps an out-of-range value on the scale", () => {
    render(<RankPips value={9} scale={FIVE_E} />);
    expect(screen.getByText("expertise")).toBeInTheDocument();
  });
});

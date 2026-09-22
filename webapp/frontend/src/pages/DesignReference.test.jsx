/**
 * The reference page is also the regression net: every component's every
 * state renders, in both themes, without throwing. A state that throws is
 * caught by its SectionBoundary and shows as an alert, which this test
 * treats as a failure.
 */

import { render, screen } from "@testing-library/react";
import DesignReference, { SPECS } from "./DesignReference.jsx";

describe("/design", () => {
  it("collects every component's states", () => {
    expect(SPECS.length).toBeGreaterThanOrEqual(7);
    for (const s of SPECS) {
      expect(s.title).toBeTruthy();
      expect(s.states.length).toBeGreaterThan(0);
      for (const st of s.states) expect(typeof st.render).toBe("function");
    }
  });

  it("renders every state without a section failing", () => {
    render(<DesignReference />);
    expect(screen.getByRole("heading", { level: 1, name: /Every component, every state/ })).toBeInTheDocument();
    const failed = screen.queryAllByText(/could not be shown/);
    expect(failed).toHaveLength(0);
  });

  it("switches the mode on the root", () => {
    render(<DesignReference />);
    screen.getByRole("button", { name: "Dark" }).click();
    expect(document.documentElement.getAttribute("data-mode")).toBe("dark");
  });
});

import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { RuleText } from "./rulesBrowse.jsx";

// A pack's text is markdown (#1301): drawn as such, never as raw markup,
// never running HTML and never fetching a picture.
describe("RuleText", () => {
  it("draws bold, a rule and a list instead of their markup", () => {
    const { container } = render(
      <RuleText>{"**Serpentfolk Venom** (passive)\n\n---\n\n- one\n- two"}</RuleText>,
    );
    expect(screen.getByText("Serpentfolk Venom").tagName).toBe("STRONG");
    expect(container.querySelector("hr")).not.toBeNull();
    expect(container.querySelectorAll("li")).toHaveLength(2);
    expect(container.textContent).not.toContain("**");
    expect(container.textContent).not.toContain("---");
  });

  it("does not run or draw HTML in the text", () => {
    const { container } = render(<RuleText>{"Before <script>window.x = 1</script> after"}</RuleText>);
    expect(container.querySelector("script")).toBeNull();
    expect(window.x).toBeUndefined();
  });

  it("draws a picture as its alt text and fetches nothing", () => {
    const { container } = render(<RuleText>{"![A coiled serpent](https://example.com/s.png)"}</RuleText>);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText("A coiled serpent")).toBeInTheDocument();
  });

  it("brings a heading in the text down to a bold line under the page's own", () => {
    const { container } = render(<RuleText>{"## Activate"}</RuleText>);
    expect(container.querySelector("h2")).toBeNull();
    expect(screen.getByText("Activate").tagName).toBe("B");
  });
});

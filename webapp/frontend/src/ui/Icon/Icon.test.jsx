import { render } from "@testing-library/react";
import { Icon, ICON_NAMES } from "./index.jsx";
import { ICONS } from "./paths.js";

describe("Icon", () => {
  it("carries all sixty-seven icons from the prototype", () => {
    expect(ICON_NAMES).toHaveLength(67);
    for (const n of ICON_NAMES) expect(ICONS[n]).toBeTruthy();
  });

  it("draws the secondary layer under the primary one", () => {
    const { container } = render(<Icon name="bell" />);
    const svg = container.querySelector("svg");
    expect(svg).toHaveAttribute("viewBox", "0 0 24 24");
    expect(svg).toHaveAttribute("aria-hidden", "true");
    const classes = [...svg.children].map((el) => el.getAttribute("class"));
    expect(classes.indexOf("qi-s")).toBeLessThan(classes.indexOf("qi-p"));
  });

  it("is an image with a name when given a label", () => {
    const { getByRole } = render(<Icon name="bell" label="Notifications" />);
    expect(getByRole("img", { name: "Notifications" })).toBeInTheDocument();
  });

  it("renders nothing for a name it does not know", () => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    const { container } = render(<Icon name="no-such-icon" />);
    expect(container).toBeEmptyDOMElement();
    warn.mockRestore();
  });

  it("every icon renders without an attribute React rejects", () => {
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    for (const n of ICON_NAMES) render(<Icon name={n} />);
    expect(error).not.toHaveBeenCalled();
    error.mockRestore();
  });
});

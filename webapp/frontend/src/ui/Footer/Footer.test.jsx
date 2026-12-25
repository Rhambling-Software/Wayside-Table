import { render, screen } from "@testing-library/react";
import { Footer } from "./index.jsx";

const LINKS = [
  { label: "Help", href: "/help" },
  { label: "Accessibility", href: "/accessibility" },
  { label: "Licenses & notices", href: "/licences" },
];

describe("Footer", () => {
  it("is the page's contentinfo", () => {
    render(<Footer version="4.5.0" links={LINKS} />);
    expect(screen.getByRole("contentinfo")).toHaveClass("foot");
  });

  it("names the version first, in tabular figures", () => {
    const { container } = render(<Footer version="4.5.0" links={LINKS} />);
    const v = container.querySelector(".foot__v");
    expect(v).toHaveTextContent("Wayside Table 4.5.0");
    expect(container.querySelector(".foot").firstElementChild).toBe(v);
  });

  it("carries the doors nothing else in the app has", () => {
    render(<Footer version="4.5.0" links={LINKS} />);
    expect(screen.getByRole("link", { name: "Accessibility" })).toHaveAttribute("href", "/accessibility");
    expect(screen.getByRole("link", { name: "Licenses & notices" })).toHaveAttribute("href", "/licences");
  });

  it("separates the links with dots nobody has to hear", () => {
    const { container } = render(<Footer version="4.5.0" links={LINKS} />);
    const seps = container.querySelectorAll(".foot__sep");
    // One before the old name and one before each link, the version being first.
    expect(seps).toHaveLength(4);
    seps.forEach((s) => expect(s).toHaveAttribute("aria-hidden", "true"));
  });

  it("keeps each dot in one unit with the link after it, so a wrapped row never ends in one (#1023)", () => {
    const { container } = render(<Footer version="4.5.0" links={LINKS} />);
    const [was, ...items] = container.querySelectorAll(".foot__item");
    expect(was).toHaveTextContent("Formerly Quest Board");
    expect(was.firstElementChild).toHaveClass("foot__sep");
    expect(items).toHaveLength(3);
    items.forEach((item) => {
      expect(item.firstElementChild).toHaveClass("foot__sep");
      expect(item.lastElementChild.tagName).toBe("A");
    });
    // Nothing follows the last link: the row cannot end on a separator.
    expect(container.querySelector(".foot").lastElementChild).toBe(items[2]);
  });

  it("does not open with a dot when there is no version", () => {
    const { container } = render(<Footer links={LINKS} />);
    expect(container.querySelectorAll(".foot__sep")).toHaveLength(2);
    expect(container.querySelector(".foot").firstElementChild.tagName).toBe("A");
  });
});

import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppBar } from "./index.jsx";

const CRUMB = [
  { label: "The Amberwake Accord", href: "/c/1" },
  { label: "Wiki", href: "/c/1/wiki" },
  { label: "Odile Marsh" },
];

describe("AppBar", () => {
  it("is the page's banner", () => {
    render(<AppBar />);
    expect(screen.getByRole("banner")).toHaveClass("appbar");
  });

  it("says Wayside Table, with its mark inside it", () => {
    const { container } = render(<AppBar />);
    const brand = container.querySelector(".appbar__brand");
    expect(brand).toHaveTextContent("Wayside Table");
    // The tails are what the container query hides; what is left is "WT".
    const tails = [...brand.querySelectorAll(".appbar__word")].map((n) => n.textContent);
    expect(tails).toEqual(["ayside ", "able"]);
  });

  it("is a link home, named for where it goes, when it is given an address (#1020)", () => {
    const { container } = render(<AppBar brandHref="/dashboard" />);
    // Named by its own text now, not an aria-label (#1302). A browser keeps
    // the space at the end of "ayside "; jsdom's name computation drops it, so
    // the space is optional here. On a phone the name is "WT, home".
    const brand = screen.getByRole("link", { name: /^Wayside ?Table, home$/ });
    expect(brand).toHaveAttribute("href", "/dashboard");
    expect(brand).toHaveClass("appbar__brand");
    // Still the same mark inside it, for the container query to shrink.
    expect([...brand.querySelectorAll(".appbar__word")].map((n) => n.textContent)).toEqual(["ayside ", "able"]);
    expect(container.querySelectorAll("a.appbar__brand")).toHaveLength(1);
  });

  it("is a plain mark, not a link, with no address (the kit's bars)", () => {
    render(<AppBar />);
    expect(screen.queryByRole("link")).toBeNull();
  });

  it("gives each crumb segment its full text as a title, for when a long one is cut short", () => {
    render(<AppBar crumb={[{ label: "A very long campaign name", href: "/c/1" }, { label: "The page with a very long name" }]} />);
    const nav = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(within(nav).getByRole("link")).toHaveAttribute("title", "A very long campaign name");
    expect(nav.querySelector("[aria-current=page]")).toHaveAttribute("title", "The page with a very long name");
  });

  it("draws the crumb as a named landmark: the campaign bold, the last one where you are", () => {
    render(<AppBar crumb={CRUMB} />);
    const nav = screen.getByRole("navigation", { name: "Breadcrumb" });
    expect(nav).toBeInTheDocument();
    const campaign = screen.getByRole("link", { name: "The Amberwake Accord" });
    expect(campaign).toHaveAttribute("href", "/c/1");
    // The kit's reading (lane 1's CRUMB): the campaign in the ink colour.
    expect(campaign.querySelector("b")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Wiki" })).toBeInTheDocument();
    // Where you are is not a link, and says so.
    expect(screen.queryByRole("link", { name: "Odile Marsh" })).toBeNull();
    const here = nav.querySelector('[aria-current="page"]');
    expect(here).toHaveTextContent("Odile Marsh");
    expect(here.querySelector("b")).toBeNull();
  });

  it("carries the phone's title and sub-line in the same markup", () => {
    const { container } = render(<AppBar crumb={CRUMB} title="Odile Marsh" sub="The Amberwake Accord" />);
    expect(container.querySelector(".appbar__title")).toHaveTextContent("Odile Marsh");
    expect(container.querySelector(".appbar__sub")).toHaveTextContent("The Amberwake Accord");
    // …alongside the crumb, not instead of it: the container query picks.
    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toBeInTheDocument();
  });

  it("renders the search, bell and me slots", () => {
    render(
      <AppBar
        search={<input aria-label="Search this campaign" />}
        bell={<button type="button">Notifications</button>}
        me={<span>Dana</span>}
      />,
    );
    expect(screen.getByRole("textbox", { name: "Search this campaign" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
    expect(screen.getByText("Dana")).toBeInTheDocument();
  });

  it("offers Contents only when there is something to open, and says whether it is", async () => {
    const onContents = vi.fn();
    const { rerender } = render(<AppBar />);
    expect(screen.queryByRole("button", { name: "Contents" })).toBeNull();

    rerender(<AppBar onContents={onContents} />);
    const btn = screen.getByRole("button", { name: "Contents" });
    expect(btn).toHaveAttribute("aria-haspopup", "dialog");
    expect(btn).toHaveAttribute("aria-expanded", "false");
    await userEvent.click(btn);
    expect(onContents).toHaveBeenCalledTimes(1);

    rerender(<AppBar onContents={onContents} contentsOpen />);
    expect(screen.getByRole("button", { name: "Contents" })).toHaveAttribute("aria-expanded", "true");
  });
});

// jsdom does not load the stylesheet, so the target size is read from its rules (#1023).
describe("AppBar — icon buttons are --touch wide as well as tall on a phone", () => {
  const css = readFileSync(resolve(__dirname, "AppBar.css"), "utf8").replace(/\r/g, "");
  it.each([
    ["a coarse pointer", "@media (pointer: coarse)"],
    ["the phone-width bar", "@container app (max-width: 640px)"],
  ])("on %s", (_, at) => {
    const block = css.slice(css.indexOf(`${at} {`));
    const rule = block.slice(0, block.indexOf("\n}\n"));
    expect(rule).toMatch(/\.appbar__bell/);
    expect(rule).toMatch(/\.appbar__contents/);
    expect(rule).toMatch(/min-width:\s*var\(--touch\)/);
    expect(rule).toMatch(/min-height:\s*var\(--touch\)/);
  });
});

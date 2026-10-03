import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { AppShell, Book, SkipLink } from "./index.jsx";

describe("AppShell", () => {
  it("is the query container every phone rule keys off", () => {
    const { container } = render(<AppShell>hello</AppShell>);
    const app = container.querySelector(".app");
    expect(app).toHaveTextContent("hello");
  });

  // The base type rules are scoped to `.qb`, and every page not yet rebuilt
  // renders inside this element (lane 1), so it must not carry the class —
  // otherwise the old pages get the new headings a lane early.
  it("does not carry the base-type class", () => {
    const { container } = render(<AppShell>hello</AppShell>);
    expect(container.querySelector(".app")).not.toHaveClass("qb");
  });

  it("takes a class and the rest of its props", () => {
    const { container } = render(<AppShell className="tablemode" data-testid="shell" />);
    const app = container.querySelector(".app");
    expect(app).toHaveClass("tablemode");
    expect(app).toHaveAttribute("data-testid", "shell");
  });
});

describe("Book", () => {
  it("is one column with no rail", () => {
    const { container } = render(<Book>the page</Book>);
    const book = container.querySelector(".book");
    expect(book).not.toHaveClass("book--rail");
    expect(screen.getByRole("main")).toHaveTextContent("the page");
  });

  it("becomes the rail grid when given a rail, with the rail before the document", () => {
    const { container } = render(
      <Book rail={<nav aria-label="Contents">the rail</nav>}>the page</Book>,
    );
    expect(container.querySelector(".book")).toHaveClass("book--rail");
    const book = container.querySelector(".book");
    expect(book.firstElementChild.tagName).toBe("NAV");
    // The scroller holds the main, and whatever foot comes after it.
    expect(book.lastElementChild).toHaveClass("book__scroll");
    expect(book.lastElementChild.firstElementChild).toBe(screen.getByRole("main"));
  });

  it("puts a foot after the main inside the scroller, as its sibling, not inside it", () => {
    const { container } = render(<Book foot={<footer>the foot</footer>}>the page</Book>);
    const scroll = container.querySelector(".book__scroll");
    const main = screen.getByRole("main");
    expect(main.parentElement).toBe(scroll);
    expect(scroll.lastElementChild).toBe(screen.getByText("the foot"));
    expect(main).not.toContainElement(screen.getByText("the foot"));
    // A footer that is not in the page's landmark is the page's contentinfo.
    expect(screen.getByRole("contentinfo")).toBeInTheDocument();
  });

  it("gives the page a main landmark so a page does not have to", () => {
    render(<Book>the page</Book>);
    expect(screen.getByRole("main")).toHaveClass("book__main");
  });

  it("makes the main a place focus can be sent only when asked to", () => {
    const { rerender } = render(<Book>the page</Book>);
    expect(screen.getByRole("main")).not.toHaveAttribute("tabindex");
    expect(screen.getByRole("main")).not.toHaveAttribute("id");

    rerender(<Book mainId="main">the page</Book>);
    expect(screen.getByRole("main")).toHaveAttribute("id", "main");
    // Focusable, and not a stop in the tab order.
    expect(screen.getByRole("main")).toHaveAttribute("tabindex", "-1");
  });
});

describe("SkipLink", () => {
  function Frame() {
    return (
      <AppShell>
        <SkipLink target="main" />
        <nav aria-label="Contents">
          <a href="/a">A chapter</a>
        </nav>
        <Book mainId="main">
          <a href="/b">The first thing on the page</a>
        </Book>
      </AppShell>
    );
  }

  it("is the first thing a keyboard reaches, and says where it goes", async () => {
    const user = userEvent.setup();
    render(<Frame />);
    await user.tab();
    const skip = screen.getByRole("link", { name: "Skip to the page" });
    expect(skip).toHaveFocus();
    expect(skip).toHaveAttribute("href", "#main");
  });

  it("puts focus in the page when pressed, so the next Tab is the page's", async () => {
    const user = userEvent.setup();
    render(<Frame />);
    await user.tab();
    await user.keyboard("{Enter}");

    expect(screen.getByRole("main")).toHaveFocus();
    await user.tab();
    expect(screen.getByRole("link", { name: "The first thing on the page" })).toHaveFocus();
  });

  it("leaves the address alone", async () => {
    const user = userEvent.setup();
    const before = window.location.hash;
    render(<Frame />);
    await user.click(screen.getByRole("link", { name: "Skip to the page" }));
    expect(window.location.hash).toBe(before);
  });
});

// jsdom does not load a component's stylesheet, so the frame's containment
// is checked in the rules themselves (#1023): the window must not scroll under
// the frame because a `.sr-only` was positioned against `.app`.
describe("AppShell — what contains an absolutely positioned descendant (#1023)", () => {
  const rule = (css, selector) => {
    const open = css.replace(/\r/g, "").indexOf(`\n${selector} {`);
    const text = css.replace(/\r/g, "");
    return open < 0 ? "" : text.slice(open, text.indexOf("\n}", open));
  };
  it("makes the page's scroller the containing block, so the scroller clips it", () => {
    const css = readFileSync(resolve(__dirname, "AppShell.css"), "utf8");
    expect(rule(css, ".book__scroll")).toMatch(/position:\s*relative/);
    expect(rule(css, ".book__scroll")).toMatch(/overflow-y:\s*auto/);
  });
  it("keeps the frame itself from making the document taller than the window", () => {
    const css = readFileSync(resolve(__dirname, "../../shell/AppFrame.css"), "utf8");
    expect(rule(css, ".app.qb-frame")).toMatch(/overflow:\s*clip/);
  });
});

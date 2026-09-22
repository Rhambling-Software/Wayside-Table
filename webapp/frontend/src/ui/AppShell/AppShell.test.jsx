import { render, screen } from "@testing-library/react";
import { AppShell, Book } from "./index.jsx";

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
    expect(book.lastElementChild).toBe(screen.getByRole("main"));
  });

  it("gives the page a main landmark so a page does not have to", () => {
    render(<Book>the page</Book>);
    expect(screen.getByRole("main")).toHaveClass("book__main");
  });
});

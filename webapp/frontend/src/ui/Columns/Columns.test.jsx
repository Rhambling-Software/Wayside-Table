import { render, screen } from "@testing-library/react";
import { Columns } from "./index.jsx";

describe("Columns", () => {
  it("puts the side column before the page, so it is met first in reading order", () => {
    const { container } = render(
      <Columns side={<nav aria-label="Chapters">side</nav>}>
        <p>the page</p>
      </Columns>,
    );
    const [first, second] = container.firstChild.children;
    expect(first).toHaveClass("cols__side");
    expect(first).toContainElement(screen.getByRole("navigation", { name: "Chapters" }));
    expect(second).toHaveClass("cols__main");
    expect(second).toHaveTextContent("the page");
  });

  it("marks a side column that exists only beside the page", () => {
    const { container } = render(
      <Columns side={<span>side</span>} sideWhen="beside">
        page
      </Columns>,
    );
    expect(container.querySelector(".cols__side")).toHaveClass("cols__side--beside");
  });

  it("draws a side column that is always there without the beside-only class", () => {
    const { container } = render(<Columns side={<span>side</span>}>page</Columns>);
    expect(container.querySelector(".cols__side")).not.toHaveClass("cols__side--beside");
  });

  it("is only the page when there is no side column, so no empty column is held open", () => {
    const { container } = render(<Columns side={null}>page</Columns>);
    expect(container.firstChild).toHaveClass("cols", "cols--solo");
    expect(container.querySelector(".cols__side")).toBeNull();
    expect(container.querySelector(".cols__main")).toHaveTextContent("page");
  });

  it("passes a class through", () => {
    const { container } = render(
      <Columns className="qb-story__cols" side={<span>side</span>}>
        page
      </Columns>,
    );
    expect(container.firstChild).toHaveClass("cols", "qb-story__cols");
  });
});

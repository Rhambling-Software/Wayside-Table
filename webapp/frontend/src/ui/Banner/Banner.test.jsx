import { render, screen } from "@testing-library/react";
import { Banner } from "./index.jsx";

describe("Banner", () => {
  it("is a status by default, an alert when it warns", () => {
    render(<Banner title="Saved">All good.</Banner>);
    expect(screen.getByRole("status")).toHaveTextContent("Saved");
    render(<Banner kind="warn" title="Not saved" />);
    expect(screen.getByRole("alert")).toHaveTextContent("Not saved");
  });

  it("wears its kind and the kind's icon", () => {
    const { container } = render(<Banner kind="live" title="Playing" />);
    expect(container.firstChild).toHaveClass("banner", "banner--live");
    expect(container.querySelector('svg[data-icon="live"]')).toBeInTheDocument();
  });

  it("can go without an icon", () => {
    const { container } = render(<Banner icon={false} title="Plain" />);
    expect(container.querySelector("svg")).toBeNull();
  });

  it("puts actions after the body", () => {
    render(
      <Banner title="Unpinned Pike" actions={<button type="button">Undo</button>}>
        He stays on the sheet.
      </Banner>,
    );
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });
});

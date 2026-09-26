import { render, screen } from "@testing-library/react";
import { Doc, Section, KV, StatRow } from "./index.jsx";

describe("Doc", () => {
  it("renders the label, title, lead and meta", () => {
    render(
      <Doc label="This week" title="Session 14" lead="Dana is running it." meta={<span>in 3 days</span>}>
        Body
      </Doc>,
    );
    expect(screen.getByText("This week")).toHaveClass("label");
    expect(screen.getByRole("heading", { level: 1, name: "Session 14" })).toBeInTheDocument();
    expect(screen.getByText("Dana is running it.")).toBeInTheDocument();
    expect(screen.getByText("in 3 days")).toBeInTheDocument();
    expect(screen.getByText("Body")).toBeInTheDocument();
  });
});

describe("Doc · the frame (D110)", () => {
  it("is the centred frame by default", () => {
    const { container } = render(<Doc title="Sessions">Body</Doc>);
    expect(container.firstChild).toHaveClass("doc");
    expect(container.firstChild).not.toHaveClass("doc--full");
  });

  it("takes the whole width and the long measure when full", () => {
    const { container } = render(
      <Doc full title="This week">
        Body
      </Doc>,
    );
    expect(container.firstChild).toHaveClass("doc", "doc--full");
  });
});

describe("Section", () => {
  it("renders a plain h2 title with no head", () => {
    render(<Section title="The table">Rows</Section>);
    expect(screen.getByRole("heading", { level: 2, name: "The table" })).toBeInTheDocument();
  });

  it("wraps the title with extra head content in .sec__head", () => {
    const { container } = render(
      <Section title="The story" head={<button type="button">Add a chapter</button>}>
        Body
      </Section>,
    );
    expect(container.querySelector(".sec__head")).toContainElement(
      screen.getByRole("heading", { level: 2, name: "The story" }),
    );
    expect(screen.getByRole("button", { name: "Add a chapter" })).toBeInTheDocument();
  });

  it("marks the first section with sec--first", () => {
    const { container } = render(<Section first title="The table" />);
    expect(container.firstChild).toHaveClass("sec", "sec--first");
  });
});

describe("KV", () => {
  it("renders term/value pairs", () => {
    render(<KV rows={[["GM", "Dana"], ["System", "Pathfinder 2e"]]} />);
    expect(screen.getByText("GM")).toBeInTheDocument();
    expect(screen.getByText("Dana")).toBeInTheDocument();
    expect(screen.getByText("System")).toBeInTheDocument();
    expect(screen.getByText("Pathfinder 2e")).toBeInTheDocument();
  });
});

describe("StatRow", () => {
  it("renders each stat's value and label", () => {
    render(<StatRow stats={[{ value: 14, label: "sessions" }, { value: 11, label: "played" }]} />);
    expect(screen.getByText("14")).toBeInTheDocument();
    expect(screen.getByText("sessions")).toBeInTheDocument();
    expect(screen.getByText("11")).toBeInTheDocument();
    expect(screen.getByText("played")).toBeInTheDocument();
  });
});

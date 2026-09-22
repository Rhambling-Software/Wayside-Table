import { render, screen, within } from "@testing-library/react";
import { CampCard, CampGrid } from "./index.jsx";

describe("CampCard", () => {
  it("names the campaign as a heading", () => {
    render(<CampCard name="The Amberwake Accord" />);
    expect(screen.getByRole("heading", { name: /The Amberwake Accord/ })).toBeInTheDocument();
  });

  it("draws This week and Last time as a definition list", () => {
    render(
      <CampCard
        name="Hollow & Ash"
        week={[
          ["This week", "Nothing scheduled yet"],
          ["Last time", "No recap yet"],
        ]}
      />,
    );
    const dl = document.querySelector(".camp__week");
    expect(dl.tagName).toBe("DL");
    expect(within(dl).getByText("This week")).toBeInTheDocument();
    expect(within(dl).getByText("Nothing scheduled yet")).toBeInTheDocument();
    expect(within(dl).getByText("Last time")).toBeInTheDocument();
  });

  it("leaves out the week list, the recap line and the buttons when there are none", () => {
    render(<CampCard name="Bare" />);
    expect(document.querySelector(".camp__week")).toBeNull();
    expect(document.querySelector(".camp__last")).toBeNull();
    expect(document.querySelector(".row-wrap")).toBeNull();
  });

  it("dims an archived card without that being the only sign", () => {
    render(<CampCard name="Summer one-shot" chips={<span>Archived</span>} dim />);
    expect(document.querySelector(".camp--dim")).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
  });

  it("is an article, so a card is a piece of content and not a div", () => {
    render(<CampCard name="Hollow & Ash" />);
    expect(screen.getByRole("article")).toHaveClass("camp");
  });

  it("puts its cards in the grid", () => {
    render(
      <CampGrid>
        <CampCard name="One" />
        <CampCard name="Two" />
      </CampGrid>,
    );
    expect(document.querySelectorAll(".campgrid > .camp")).toHaveLength(2);
  });
});

import { render, screen } from "@testing-library/react";
import { Fold } from "./index.jsx";

describe("Fold", () => {
  it("is closed by default", () => {
    render(<Fold summary="1 archived">Archived campaigns</Fold>);
    const details = screen.getByText("1 archived").closest("details");
    expect(details).not.toHaveAttribute("open");
  });

  it("opens when told to", () => {
    render(
      <Fold summary="1 archived" open>
        Archived campaigns
      </Fold>,
    );
    const details = screen.getByText("1 archived").closest("details");
    expect(details).toHaveAttribute("open");
    expect(screen.getByText("Archived campaigns")).toBeInTheDocument();
  });

  it("shows the more icon beside the summary", () => {
    render(<Fold summary="1 archived" />);
    expect(document.querySelector('svg[data-icon="more"]')).toBeInTheDocument();
  });
});

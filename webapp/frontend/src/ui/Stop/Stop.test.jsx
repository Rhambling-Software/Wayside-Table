import { render, screen } from "@testing-library/react";
import { Stop } from "./index.jsx";

describe("Stop", () => {
  it("is an alert with the voice line as its heading and the plain line after", () => {
    render(<Stop label="Not found" voice="No such place." plain="Nothing lives here." />);
    expect(screen.getByRole("alert")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("No such place.");
    expect(screen.getByText("Nothing lives here.")).toBeInTheDocument();
    expect(screen.getByText("Not found")).toHaveClass("label");
  });

  it("folds what the server said behind a summary", () => {
    render(<Stop voice="Gone." said="502 Bad Gateway" />);
    expect(screen.getByText("What it said")).toBeInTheDocument();
    expect(screen.getByText("502 Bad Gateway")).toBeInTheDocument();
  });
});

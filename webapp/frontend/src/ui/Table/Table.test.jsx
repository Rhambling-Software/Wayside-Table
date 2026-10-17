import { render, screen } from "@testing-library/react";
import { Table } from "./index.jsx";

const columns = [
  { key: "n", label: "Session" },
  { key: "date", label: "Date" },
];
const rows = [
  { n: 14, date: "Mon 22 Sep" },
  { n: 13, date: "Mon 15 Sep" },
];

describe("Table", () => {
  it("is a table with column headers and row cells", () => {
    render(<Table columns={columns} rows={rows} />);
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Session" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Date" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "14" })).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "Mon 22 Sep" })).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(3); // header + 2 rows
  });

  it("shows a caption when given one", () => {
    render(<Table columns={columns} rows={rows} caption="Session log" />);
    expect(screen.getByText("Session log")).toBeInTheDocument();
  });

  it("makes the scroll container a focusable, named region only when asked", () => {
    const { container, unmount } = render(<Table columns={columns} rows={rows} />);
    expect(screen.queryByRole("region")).toBeNull();
    expect(container.querySelector(".scroll-x")).not.toHaveAttribute("tabindex");
    unmount();
    render(<Table columns={columns} rows={rows} label="Session log" />);
    expect(screen.getByRole("region", { name: "Session log" })).toHaveAttribute("tabindex", "0");
  });

  it("wraps in a scroll-x container", () => {
    const { container } = render(<Table columns={columns} rows={rows} />);
    expect(container.querySelector(".scroll-x")).toContainElement(screen.getByRole("table"));
  });
});

describe("Table stack", () => {
  it("labels each cell with its column and marks the table for stacking on a phone", () => {
    render(<Table columns={[...columns, { key: "x", label: "Actions", bare: true }]} rows={[{ n: 1, date: "Mon", x: "Go" }]} stack />);
    expect(screen.getByRole("table")).toHaveClass("tbl--stack");
    expect(screen.getByRole("cell", { name: "1" })).toHaveAttribute("data-label", "Session");
    expect(screen.getByRole("cell", { name: "Go" })).not.toHaveAttribute("data-label");
  });

  it("adds no labels when not stacked", () => {
    render(<Table columns={columns} rows={rows} />);
    expect(screen.getByRole("cell", { name: "14" })).not.toHaveAttribute("data-label");
  });
});

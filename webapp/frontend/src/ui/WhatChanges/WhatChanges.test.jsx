import { render, screen, within } from "@testing-library/react";
import { WhatChanges } from "./index.jsx";

const ROWS = [
  { label: "Hit points", before: "68", after: "78", why: "Con 2 x 3" },
  { label: "Speed", before: "25 ft", after: "30 ft", why: "Fleet" },
];

describe("WhatChanges", () => {
  it("is a table with the two levels as column headings", () => {
    render(<WhatChanges rows={ROWS} beforeLabel="Level 6" afterLabel="Level 7" />);
    expect(screen.getByRole("table", { name: "What changes" })).toBeInTheDocument();
    ["What", "Level 6", "Level 7", "Why"].forEach((h) => expect(screen.getByRole("columnheader", { name: h })).toBeInTheDocument());
  });

  it("draws a row per change, with why", () => {
    render(<WhatChanges rows={ROWS} beforeLabel="Level 6" afterLabel="Level 7" />);
    const row = screen.getByRole("row", { name: /Hit points/ });
    expect(within(row).getByText("68")).toBeInTheDocument();
    expect(within(row).getByText("78")).toBeInTheDocument();
    // The reason is in the Why cell, and under the label for a narrow box.
    expect(within(row).getAllByRole("cell").at(-1)).toHaveTextContent("Con 2 x 3");
    expect(row.querySelector(".chg__why")).toHaveTextContent("Con 2 x 3");
  });

  it("says a dash where a row has nothing before it", () => {
    render(<WhatChanges rows={[{ label: "Every other skill", before: "", after: "+1", why: "the level" }]} beforeLabel="Level 6" afterLabel="Level 7" />);
    const row = screen.getByRole("row", { name: /Every other skill/ });
    expect(within(row).getAllByRole("cell").slice(1).map((c) => c.textContent)).toEqual(["—", "+1", "the level"]);
  });

  it("scrolls in a region a keyboard can reach, named as the table is", () => {
    render(<WhatChanges rows={ROWS} beforeLabel="Level 6" afterLabel="Level 7" caption="What changes for Ossian Vale" />);
    const region = screen.getByRole("region", { name: "What changes for Ossian Vale" });
    expect(region).toHaveAttribute("tabindex", "0");
    expect(region).toContainElement(screen.getByRole("table", { name: "What changes for Ossian Vale" }));
  });

  it("draws with one row", () => {
    render(<WhatChanges rows={ROWS.slice(0, 1)} beforeLabel="Level 1" afterLabel="Level 2" />);
    expect(screen.getAllByRole("row")).toHaveLength(2);
  });
});

/**
 * The imported banner, and what it says when sheets stayed behind (#991,
 * IS-469). Home's and Admin's import both show it; their own tests cover the
 * form around it (`pages/NewCampaign.test.jsx`, `pages/admin/AdminImport.test.jsx`).
 */

import { render, screen, within } from "@testing-library/react";
import { ImportedBanner } from "./ImportCampaignForm.jsx";

const imported = { id: "c7", name: "The Amberwake Accord", unlinked_member_count: 4 };

describe("ImportedBanner", () => {
  it("says nothing about sheets when every sheet came over", () => {
    const { rerender } = render(<ImportedBanner imported={{ ...imported, sheets_left_out: [] }} />);
    expect(screen.getByText("Imported “The Amberwake Accord”")).toBeInTheDocument();
    expect(screen.queryByText(/did not come over/)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();

    // An older server's answer has no such list at all.
    rerender(<ImportedBanner imported={imported} />);
    expect(screen.queryByText(/did not come over/)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
  });

  it("names the one sheet that stayed behind, and the rules it needs", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          sheets_left_out: [{ page: "The harbour pilot", rules: "Saltmaw creature, version 2" }],
        }}
      />,
    );
    // The import itself is still said to have worked.
    expect(
      screen.getByText(
        "4 members are waiting to be claimed. Each is asked to link up when they next sign in.",
      ),
    ).toBeInTheDocument();

    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("1 sheet did not come over")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "Its page came over, with the stat block it printed. The sheet needs rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheet comes with it.",
      ),
    ).toBeInTheDocument();

    const rows = within(
      screen.getByRole("list", { name: "Sheets that did not come over" }),
    ).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(within(rows[0]).getByText("The harbour pilot")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Needs Saltmaw creature, version 2")).toBeInTheDocument();
  });

  it("lists several, in the order the import gave them, and counts them", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          sheets_left_out: [
            { page: "The harbour pilot", rules: "Saltmaw creature, version 2" },
            { page: "Void Skiff", rules: "Starfall creature, version 1" },
            // Two pages of one name are two sheets, and two rows.
            { page: "Void Skiff", rules: "Starfall creature, version 1" },
          ],
        }}
      />,
    );
    expect(screen.getByText("3 sheets did not come over")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Their pages came over, each with the stat block it printed. The sheets need rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheets come with it.",
      ),
    ).toBeInTheDocument();
    const rows = within(
      screen.getByRole("list", { name: "Sheets that did not come over" }),
    ).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "The harbour pilotNeeds Saltmaw creature, version 2",
      "Void SkiffNeeds Starfall creature, version 1",
      "Void SkiffNeeds Starfall creature, version 1",
    ]);
  });
});

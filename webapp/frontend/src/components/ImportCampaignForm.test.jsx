/**
 * The imported banner, and what it says when sheets stayed behind (#991,
 * IS-469). Home's and Admin's import both show it; their own tests cover the
 * form around it (`pages/NewCampaign.test.jsx`, `pages/admin/AdminImport.test.jsx`).
 */

import { render, screen, within } from "@testing-library/react";
import { ApiError } from "../api/client.js";
import { ImportedBanner, ImportFailedBanner } from "./ImportCampaignForm.jsx";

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

describe("ImportFailedBanner (#991 part 2)", () => {
  const OURS = "Something went wrong on our side. Nothing was saved — try again.";

  it("says what the server said about a file over the limit", () => {
    const detail =
      "This file is larger than the 1,024 MB this server takes in an import. An administrator can raise that in Admin, under Import a campaign.";
    render(<ImportFailedBanner error={new ApiError(detail, 413, { detail })} />);
    expect(screen.getByText("The file was not imported")).toBeInTheDocument();
    expect(screen.getByText(detail)).toBeInTheDocument();
    expect(screen.queryByText(OURS)).toBeNull();
  });

  it("has words of its own for a 413 that came with none", () => {
    // A proxy in front of Quest Board answers with a page, not with JSON.
    render(<ImportFailedBanner error={new ApiError("Import failed", 413, {})} />);
    expect(
      screen.getByText("The file is larger than this server accepts. Nothing was imported."),
    ).toBeInTheDocument();
  });

  it("says what the server said about a file it would not read", () => {
    const detail = "This archive is password-protected, and an import cannot read it. Import the export as Quest Board made it.";
    render(<ImportFailedBanner error={new ApiError(detail, 422, { detail })} />);
    expect(screen.getByText(detail)).toBeInTheDocument();
  });

  it.each([
    [503, "Another import is in progress on this server. Try again in a few minutes."],
    [429, "You already have an import in progress. Wait for it to finish before starting another."],
    [408, "The upload stopped partway and was not received in time. Nothing was imported. Try again."],
  ])("shows the server's sentence for a %i (#991 part 2)", (status, detail) => {
    render(<ImportFailedBanner error={new ApiError(detail, status, { detail })} />);
    expect(screen.getByText(detail)).toBeInTheDocument();
    expect(screen.queryByText(OURS)).toBeNull();
  });

  it("does not print a refusal that is not a sentence", () => {
    const detail = [{ loc: ["body", "file"], msg: "Field required" }];
    render(<ImportFailedBanner error={new ApiError("Import failed", 422, { detail })} />);
    expect(screen.getByText(OURS)).toBeInTheDocument();
  });

  it("says it is ours for anything else", () => {
    const { rerender } = render(<ImportFailedBanner error={new Error("nope")} />);
    expect(screen.getByText(OURS)).toBeInTheDocument();
    rerender(<ImportFailedBanner error={new ApiError("Internal Server Error", 500, { detail: "Internal Server Error" })} />);
    expect(screen.getByText(OURS)).toBeInTheDocument();
    expect(screen.queryByText("Internal Server Error")).toBeNull();
  });
});

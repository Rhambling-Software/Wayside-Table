/**
 * The imported banner, and what it says when sheets stayed behind (#991,
 * IS-469). Home's and Admin's import both show it; their own tests cover the
 * form around it (`pages/NewCampaign.test.jsx`, `pages/admin/AdminImport.test.jsx`).
 */

import { render, screen, within } from "@testing-library/react";
import { ApiError } from "../api/client.js";
import {
  fileLeftOutLine,
  ImportedBanner,
  ImportFailedBanner,
  ImportUnderWay,
  ruleLinksNote,
} from "./ImportCampaignForm.jsx";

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
        "4 members are waiting to be claimed. Quest Board asks each of them to link their account when they next sign in.",
      ),
    ).toBeInTheDocument();

    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("1 sheet didn’t come over")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "Its page came over, with the stat block it printed. The sheet needs rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheet comes with it.",
      ),
    ).toBeInTheDocument();

    const rows = within(
      screen.getByRole("list", { name: "Sheets that didn’t come over" }),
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
    expect(screen.getByText("3 sheets didn’t come over")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Their pages came over, each with the stat block it printed. The sheets need rules this server does not have. Once an administrator has loaded them as a content pack, import the file again and the sheets come with it.",
      ),
    ).toBeInTheDocument();
    const rows = within(
      screen.getByRole("list", { name: "Sheets that didn’t come over" }),
    ).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "The harbour pilotNeeds Saltmaw creature, version 2",
      "Void SkiffNeeds Starfall creature, version 1",
      "Void SkiffNeeds Starfall creature, version 1",
    ]);
  });
});

describe("ImportedBanner: the files that did not come (#991 part 2, IS-488)", () => {
  it("says nothing about files when every file came over", () => {
    const { rerender } = render(<ImportedBanner imported={{ ...imported, files_left_out: [] }} />);
    expect(screen.queryByText(/did not come over/)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();

    // An older server's answer has no such list at all.
    rerender(<ImportedBanner imported={imported} />);
    expect(screen.queryByText(/did not come over/)).toBeNull();
  });

  it("names the one file that stayed behind, with its map, its size and why", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          files_left_out: [
            { kind: "map", name: "The Amber Coast", reason: "limit", size_bytes: 64 * 1024 * 1024 + 52429 },
          ],
        }}
      />,
    );
    // The import itself is still said to have worked.
    expect(screen.getByText("Imported “The Amberwake Accord”")).toBeInTheDocument();
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("1 file didn’t come over")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "Everything else came over: the page or map below is here, without the file. An administrator can raise a server’s import limit in Admin, under Import a campaign.",
      ),
    ).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Files that didn’t come over" })).getAllByRole("listitem");
    expect(rows).toHaveLength(1);
    expect(within(rows[0]).getByText("The Amber Coast")).toBeInTheDocument();
    expect(
      within(rows[0]).getByText(
        "This map’s picture (64.1 MB). With it, this import would have gone over this server’s limit.",
      ),
    ).toBeInTheDocument();
  });

  it("lists several in the order the import gave them, each with its page or map and its reason", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          files_left_out: [
            { kind: "picture", name: "Sister Quill", reason: "export", size_bytes: null },
            { kind: "attachment", name: "The harbourmaster’s letter", reason: "export", size_bytes: 7_340_032 },
            // Two files on one page are two rows.
            { kind: "attachment", name: "The harbourmaster’s letter", reason: "limit", size_bytes: 2048 },
            { kind: "map", name: "The Drowned Halls", reason: "pixels", size_bytes: 300 },
          ],
        }}
      />,
    );
    expect(screen.getByText("4 files didn’t come over")).toBeInTheDocument();
    const rows = within(screen.getByRole("list", { name: "Files that didn’t come over" })).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "Sister QuillThis page’s picture. The export left it out, to stay within the import limit of the server that made it.",
      "The harbourmaster’s letterA file on this page (7.0 MB). The export left it out, to stay within the import limit of the server that made it.",
      "The harbourmaster’s letterA file on this page (2 KB). With it, this import would have gone over this server’s limit.",
      "The Drowned HallsThis map’s picture (1 KB). It has more pixels than this server checks.",
    ]);
  });

  it("does not point at the limit when no file was left out for one", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          files_left_out: [{ kind: "map", name: "The Drowned Halls", reason: "pixels", size_bytes: 9_000_000 }],
        }}
      />,
    );
    expect(
      screen.getByText("Everything else came over: the page or map below is here, without the file."),
    ).toBeInTheDocument();
    expect(screen.queryByText(/import limit in Admin/)).toBeNull();
  });

  it("shows the sheets and the files that stayed behind as two lists", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          sheets_left_out: [{ page: "The harbour pilot", rules: "Saltmaw creature, version 2" }],
          files_left_out: [{ kind: "attachment", name: "The harbour pilot", reason: "limit", size_bytes: 5000 }],
        }}
      />,
    );
    expect(screen.getByRole("list", { name: "Sheets that didn’t come over" })).toBeInTheDocument();
    expect(screen.getByRole("list", { name: "Files that didn’t come over" })).toBeInTheDocument();
    expect(screen.getAllByRole("alert")).toHaveLength(2);
  });

  it("says why for a file over a cap and for one past the count, without pointing at the limit", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          files_left_out: [
            { kind: "attachment", name: "The harbourmaster’s letter", reason: "too_large", size_bytes: 9 * 1024 * 1024 },
            { kind: "map", name: "Map 201", reason: "count", size_bytes: null },
            { kind: "picture", name: "Sister Quill", reason: "pixels", size_bytes: 4096 },
          ],
        }}
      />,
    );
    const rows = within(screen.getByRole("list", { name: "Files that didn’t come over" })).getAllByRole("listitem");
    expect(rows.map((row) => row.textContent)).toEqual([
      "The harbourmaster’s letterA file on this page (9.0 MB). It’s larger than a server takes for 1 file of its kind.",
      "Map 201This map’s picture. The export file holds more of these than one import brings.",
      "Sister QuillThis page’s picture (4 KB). It has more pixels than this server checks.",
    ]);
    expect(screen.queryByText(/import limit in Admin/)).toBeNull();
  });

  it("has words for a kind or a reason a newer server might send", () => {
    expect(fileLeftOutLine({ kind: "tiles", name: "x", reason: "weather" })).toBe("A file. It was left out.");
  });
});

describe("ImportFailedBanner (#991 part 2)", () => {
  const OURS = "Something went wrong on our side. Nothing was saved — try again.";

  it("says what the server said about a file over the limit", () => {
    const detail =
      "This file is larger than the 1,024 MB limit on imports. An administrator can raise it in Admin → Import a campaign.";
    render(<ImportFailedBanner error={new ApiError(detail, 413, { detail })} />);
    expect(screen.getByText("Quest Board didn’t import the file")).toBeInTheDocument();
    expect(screen.getByText(detail)).toBeInTheDocument();
    expect(screen.queryByText(OURS)).toBeNull();
  });

  it("has words of its own for a 413 that came with none", () => {
    // A proxy in front of Quest Board answers with a page, not with JSON.
    render(<ImportFailedBanner error={new ApiError("Import failed", 413, {})} />);
    expect(
      screen.getByText("The file is larger than this server accepts, so Quest Board imported nothing."),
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
    [408, "The upload stopped partway. Nothing was imported. Try again."],
  ])("shows the server's sentence for a %i (#991 part 2)", (status, detail) => {
    render(<ImportFailedBanner error={new ApiError(detail, status, { detail })} />);
    expect(screen.getByText(detail)).toBeInTheDocument();
    expect(screen.queryByText(OURS)).toBeNull();
  });

  it("names the kind, the count and the bound of a file that holds too much (#1105)", () => {
    // As it comes from the import's job (`useCampaignImport`'s `jobError`):
    // the job's own sentence, never "holds more than this server can read"
    // and never the line for something going wrong on our side.
    const detail =
      "This file has 80,000 sessions; the most taken in one import is 5,000. Nothing was imported.";
    const error = Object.assign(new Error(detail), { status: 422, body: { detail }, fromJob: true });
    render(<ImportFailedBanner error={error} />);
    expect(screen.getByText("Quest Board didn’t import the file")).toBeInTheDocument();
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

describe("what became of the rules (#1070, IS-491)", () => {
  const none = { relinked: 0, other_version: 0, left_alone: 0, no_pack: 0, no_entry: 0 };

  it("says nothing when the file had no rules, or the server is an older one", () => {
    const { rerender } = render(<ImportedBanner imported={{ ...imported, rule_links: none }} />);
    expect(screen.queryByText(/content pack/)).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();

    rerender(<ImportedBanner imported={imported} />);
    expect(screen.queryByText(/content pack/)).toBeNull();
    expect(ruleLinksNote(undefined)).toBeNull();
    expect(ruleLinksNote(null)).toBeNull();
  });

  it("says how many rules found their pack, quietly, when all of them did", () => {
    const { rerender } = render(
      <ImportedBanner imported={{ ...imported, rule_links: { ...none, relinked: 3 } }} />,
    );
    expect(screen.getByText("3 rules are linked to their content packs again")).toBeInTheDocument();
    expect(
      screen.getByText("Each opens its entry in the pack, as it did before."),
    ).toBeInTheDocument();
    // Good news is not an alert.
    expect(screen.queryByRole("alert")).toBeNull();

    rerender(<ImportedBanner imported={{ ...imported, rule_links: { ...none, relinked: 1 } }} />);
    expect(screen.getByText("1 rule is linked to its content pack again")).toBeInTheDocument();
    expect(screen.getByText("It opens its entry in the pack, as it did before.")).toBeInTheDocument();
  });

  it("says when a linked rule found another version of its pack", () => {
    expect(ruleLinksNote({ ...none, relinked: 4, other_version: 1 }).lines).toEqual([
      "Each opens its entry in the pack, as it did before.",
      "1 linked rule found a pack that isn’t known to be the version this campaign used, so its entry may read differently.",
    ]);
    expect(ruleLinksNote({ ...none, relinked: 4, other_version: 4 }).lines[1]).toBe(
      "4 linked rules found a pack that isn’t known to be the version this campaign used, so their entries may read differently.",
    );
  });

  it("says a rule stands alone because this server has no such pack, and what to do", () => {
    render(
      <ImportedBanner
        imported={{ ...imported, rule_links: { ...none, left_alone: 1, no_pack: 1 } }}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("1 rule isn’t linked to a content pack")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "It came over with its own copy of the rule, and reads as it did. It can’t open the pack’s entry. This server doesn’t have the content pack for it. Once an administrator has loaded it, import the file again and Quest Board links Quest Board links the rule is linked.",
      ),
    ).toBeInTheDocument();
    // The import itself is still said to have worked.
    expect(screen.getByText("Imported “The Amberwake Accord”")).toBeInTheDocument();
  });

  it("says a rule stands alone because the pack here has no such entry", () => {
    expect(ruleLinksNote({ ...none, left_alone: 2, no_entry: 2 })).toEqual({
      kind: "warn",
      title: "2 rules aren’t linked to a content pack",
      lines: [
        "Each came over with its own copy of the rule, and reads as it did. They can’t open the pack’s entry.",
        "The content pack here has no entry by the name of these rules.",
      ],
    });
  });

  it("counts each reason, and the rules that were linked, when there are both", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          rule_links: { relinked: 5, other_version: 2, left_alone: 4, no_pack: 3, no_entry: 1 },
        }}
      />,
    );
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("4 rules aren’t linked to a content pack")).toBeInTheDocument();
    expect(
      within(alert).getByText(
        "Each came over with its own copy of the rule, and reads as it did. They can’t open the pack’s entry. This server doesn’t have the content pack for 3 rules. Once an administrator has loaded it, import the file again and Quest Board links Quest Board links the rules are linked. The content pack here has no entry by the name of 1 rule. 5 other rules are linked to their content packs again. 2 linked rules found a pack that isn’t known to be the version this campaign used, so their entries may read differently.",
      ),
    ).toBeInTheDocument();
  });

  it("gives no reason for a rule left alone for neither (a second card of one rule on a shelf)", () => {
    expect(ruleLinksNote({ ...none, relinked: 1, left_alone: 1 }).lines).toEqual([
      "It came over with its own copy of the rule, and reads as it did. It can’t open the pack’s entry.",
      "1 other rule is linked to its content pack again.",
    ]);
  });

  it("stands beside the sheets and the files that did not come", () => {
    render(
      <ImportedBanner
        imported={{
          ...imported,
          sheets_left_out: [{ page: "The harbour pilot", rules: "Saltmaw creature, version 2" }],
          files_left_out: [{ kind: "attachment", name: "The harbour pilot", reason: "limit", size_bytes: 5000 }],
          rule_links: { ...none, left_alone: 1, no_pack: 1 },
        }}
      />,
    );
    expect(screen.getAllByRole("alert")).toHaveLength(3);
    expect(screen.getByText("1 sheet didn’t come over")).toBeInTheDocument();
    expect(screen.getByText("1 file didn’t come over")).toBeInTheDocument();
    expect(screen.getByText("1 rule isn’t linked to a content pack")).toBeInTheDocument();
  });
});

describe("ImportUnderWay (IS-492, #1054)", () => {
  it("says the file is waiting its turn, as a status and with no number", () => {
    render(<ImportUnderWay phase="waiting" />);
    const line = screen.getByRole("status");
    expect(line).toHaveTextContent(
      "The file is in, and waiting to be read. You can leave this page: the import carries on.",
    );
    expect(line).not.toHaveTextContent(/%|\d/);
  });

  it("says the file is being read", () => {
    render(<ImportUnderWay phase="reading" />);
    expect(screen.getByRole("status")).toHaveTextContent(
      "Reading the file. You can leave this page: the import carries on.",
    );
  });
});

describe("ImportUnderWay — the server stopped answering (#1054)", () => {
  it("says the import could not be checked, that it carries on, and offers to try again", async () => {
    const onRetry = vi.fn();
    render(<ImportUnderWay phase="reading" lost onRetry={onRetry} />);
    const alert = screen.getByRole("alert");
    expect(within(alert).getByText("Quest Board couldn’t check the import")).toBeInTheDocument();
    expect(
      within(alert).getByText("The server didn’t answer. The import carries on without this page."),
    ).toBeInTheDocument();
    // Not the line that says it is being read: the form does not know that.
    expect(screen.queryByText(/Reading the file/)).toBeNull();
    within(alert).getByRole("button", { name: "Try again" }).click();
    expect(onRetry).toHaveBeenCalledTimes(1);
  });
});

describe("ImportFailedBanner — what the worker said (#1054)", () => {
  const fromJob = (status, detail) =>
    Object.assign(new Error(detail), { status, body: { detail }, fromJob: true });

  it("shows a job's sentence whatever its status", () => {
    const died =
      "The server stopped while it was reading this file. Nothing was imported. Try again; if it stops again, the file holds more than this server can read.";
    const { rerender } = render(<ImportFailedBanner error={fromJob(500, died)} />);
    expect(screen.getByText(died)).toBeInTheDocument();
    const full =
      "This server ran out of room while storing the campaign's files. Nothing was imported.";
    rerender(<ImportFailedBanner error={fromJob(507, full)} />);
    expect(screen.getByText(full)).toBeInTheDocument();
    expect(screen.queryByText(/Something went wrong on our side/)).toBeNull();
  });

  it("still does not show a 500 that is not a job's", () => {
    const error = Object.assign(new Error("x"), { status: 500, body: { detail: "Internal Server Error" } });
    render(<ImportFailedBanner error={error} />);
    expect(screen.getByText(/Something went wrong on our side/)).toBeInTheDocument();
    expect(screen.queryByText("Internal Server Error")).toBeNull();
  });
});

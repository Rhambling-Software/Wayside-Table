/**
 * Update to version n (#958, D83, IS-423): offered to the GM when a newer
 * version exists, with what changes; never without the confirmation; and
 * nothing at all for anyone it isn't theirs to do.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { UpdateToVersion, changeRow, valueText } from "./UpdateToVersion.jsx";

const api = vi.hoisted(() => ({ previewSheetUpgrade: vi.fn() }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));

const SHEET = {
  id: "sheet-1",
  status: "active",
  version: 7,
  system: { short_name: "Pathfinder 2e" },
  definition: { version: 1, latest_version: 2 },
  access: { can_upgrade: true },
};

const PREVIEW = {
  from_version: 1,
  to_version: 2,
  summary: "1 renamed, 1 dropped, 1 filled in",
  steps: [{ from_version: 1, to_version: 2, note: null }],
  changes: [
    { op: "rename", path: "background", label: "Background", from_path: "concept", from_label: "Concept", before: "A thief", after: "A thief", rows: 0, dropped: false, note: null },
    { op: "drop", path: "legacy_bonus", label: "Legacy bonus", from_path: null, from_label: null, before: 3, after: null, rows: 0, dropped: true, note: null },
    { op: "default", path: "speed", label: "Speed", from_path: null, from_label: null, before: null, after: 25, rows: 0, dropped: false, note: null },
  ],
  dropped: [{ op: "drop", path: "legacy_bonus", label: "Legacy bonus", before: 3, dropped: true, rows: 0 }],
};

const open = (sheet = SHEET, onUpdate = vi.fn().mockResolvedValue(true)) => {
  render(<UpdateToVersion campaignId="c-1" sheet={sheet} onUpdate={onUpdate} />);
  return onUpdate;
};

beforeEach(() => {
  api.previewSheetUpgrade.mockReset();
  api.previewSheetUpgrade.mockResolvedValue(PREVIEW);
});

describe("when it is offered", () => {
  it("says which version the sheet is on, and what the update would do", async () => {
    open();
    expect(await screen.findByText("Saved against version 1 of the Pathfinder 2e sheet")).toBeInTheDocument();
    expect(screen.getByText(/It would change: 1 renamed, 1 dropped, 1 filled in\./)).toBeInTheDocument();
    expect(screen.getByText(/Nothing is lost: the sheet reads as it is until you update it\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Update to version 2" })).toBeInTheDocument();
    expect(api.previewSheetUpgrade).toHaveBeenCalledWith("c-1", "sheet-1", 2);
  });

  it("shows what changes as a table, with the dropped value kept in the history", async () => {
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "What changes" }));
    const table = screen.getByRole("table");
    expect(within(table).getByText("Background")).toBeInTheDocument();
    // The reason is drawn twice; WhatChanges' CSS shows the one that fits.
    expect(within(table).getAllByText("Renamed from Concept.").length).toBeGreaterThan(0);
    expect(within(table).getByText("Dropped")).toBeInTheDocument();
    expect(within(table).getByText("25")).toBeInTheDocument();
    expect(screen.getByText(/The dropped value stays in the sheet’s history, under Versions/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "What changes" })).toHaveAttribute("aria-expanded", "true");
  });

  it("asks first, then updates, and nothing is sent until it is confirmed", async () => {
    const user = userEvent.setup();
    const onUpdate = open();
    await user.click(await screen.findByRole("button", { name: "Update to version 2" }));
    expect(onUpdate).not.toHaveBeenCalled();
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/How it is now is kept as a version first/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Update to version 2" }));
    await waitFor(() => expect(onUpdate).toHaveBeenCalledWith(2));
  });

  it("keeps the dialog open while the sheet saves and the preview is asked again", async () => {
    const user = userEvent.setup();
    const onUpdate = vi.fn();
    const view = render(<UpdateToVersion campaignId="c-1" sheet={SHEET} onUpdate={onUpdate} />);
    await user.click(await screen.findByRole("button", { name: "Update to version 2" }));
    api.previewSheetUpgrade.mockReturnValue(new Promise(() => {}));
    view.rerender(<UpdateToVersion campaignId="c-1" sheet={{ ...SHEET, version: 8 }} onUpdate={onUpdate} />);
    await waitFor(() => expect(api.previewSheetUpgrade).toHaveBeenCalledTimes(2));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
  });

  it("says the server's sentence when the update is refused, and the sheet stays as it is", async () => {
    const user = userEvent.setup();
    const onUpdate = vi.fn().mockRejectedValue(new Error("Someone else changed this sheet. Read it again."));
    open(SHEET, onUpdate);
    await user.click(await screen.findByRole("button", { name: "Update to version 2" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Update to version 2" }));
    expect(await within(dialog).findByText("Someone else changed this sheet. Read it again.")).toBeInTheDocument();
  });

  it("with nothing to change, says so and still offers the version", async () => {
    api.previewSheetUpgrade.mockResolvedValue({ ...PREVIEW, changes: [], dropped: [], summary: "" });
    open();
    expect(await screen.findByRole("button", { name: "Update to version 2" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "What changes" })).toBeNull();
    expect(screen.getByText(/Version 2 is ready\. Nothing on this sheet needs to change\./)).toBeInTheDocument();
  });

  it("opens what changes as one named region, not two of the same name", async () => {
    const user = userEvent.setup();
    open();
    await user.click(await screen.findByRole("button", { name: "What changes" }));
    expect(screen.getAllByRole("region", { name: "What changes in version 2" })).toHaveLength(1);
  });
});

describe("when it is not offered", () => {
  it.each([
    ["the viewer may not apply it", { ...SHEET, access: { can_upgrade: false } }],
    ["the sheet is on the newest version", { ...SHEET, definition: { version: 2, latest_version: 2 } }],
    ["the sheet is still being started", { ...SHEET, status: "creating" }],
  ])("shows nothing when %s", async (_why, sheet) => {
    open(sheet);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/Saved against version/)).toBeNull();
    expect(api.previewSheetUpgrade).not.toHaveBeenCalled();
  });

  it("shows nothing when the server has no way to update from this version (422)", async () => {
    api.previewSheetUpgrade.mockRejectedValue(Object.assign(new Error("No way."), { status: 422 }));
    open();
    await waitFor(() => expect(api.previewSheetUpgrade).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByText(/Saved against version/)).toBeNull();
    expect(screen.queryByText("Wayside Table couldn’t check the update")).toBeNull();
  });

  it("says it could not check, with Try again, when the read fails for any other reason", async () => {
    api.previewSheetUpgrade.mockRejectedValueOnce(Object.assign(new Error("Down."), { status: 500 }));
    const user = userEvent.setup();
    open();
    expect(await screen.findByText("Wayside Table couldn’t check the update")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Saved against version 1 of the Pathfinder 2e sheet")).toBeInTheDocument();
  });
});

describe("the rows", () => {
  it("shows a moved list as how many rows went where", () => {
    const row = changeRow({ op: "move", label: "Stash", from_label: "Inventory", rows: 2, dropped: false, note: null }, 1, 2);
    expect(row).toMatchObject({ before: "2 rows in Inventory", after: "2 rows in Stash", why: "Moved from Inventory." });
  });

  it("reads a value as short text", () => {
    expect(valueText(null)).toBe("");
    expect(valueText(true)).toBe("Yes");
    expect(valueText([1, 2])).toBe("2 rows");
    expect(valueText("x".repeat(100)).length).toBe(60);
  });
});

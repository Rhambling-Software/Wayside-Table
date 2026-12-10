/**
 * Update to version n on the sheet page (#958, D83): the notice sits on a
 * sheet whose definition has a newer version, for the GM; applying it reads
 * the sheet again (it is on another definition now) and says it was done.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import SheetPage from "./SheetPage.jsx";
import { MEMBER, buildSheet } from "./sheetFixtures.js";

const api = vi.hoisted(() => ({ fetchLoreEntry: vi.fn(), fetchMembers: vi.fn(), fetchCampaigns: vi.fn() }));
const sheets = vi.hoisted(() => ({
  fetchSheet: vi.fn(),
  fetchSheetDefinition: vi.fn(),
  previewSheetUpgrade: vi.fn(),
  applySheetUpgrade: vi.fn(),
}));

vi.mock("../../api/campaigns.js", async (importOriginal) => ({ ...(await importOriginal()), ...api }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheets }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "u-dana" } }) }));

const ENTRY = {
  id: "entry-1",
  entry_type: "player_character",
  title: "Ossian Vale",
  can_edit: true,
  sheet: { id: "sheet-ossian-vale-level-6", entity_kind: "character", system_key: "pf2e", system_short_name: "PF2e", status: "active", can_edit: true },
};

const PREVIEW = {
  from_version: 1,
  to_version: 2,
  summary: "1 renamed",
  steps: [{ from_version: 1, to_version: 2, note: null }],
  changes: [
    { op: "rename", path: "background", label: "Background", from_path: "concept", from_label: "Concept", before: "x", after: "x", rows: 0, dropped: false, note: null },
  ],
  dropped: [],
  sheet_version: 3,
};

function older(changes = {}) {
  const built = buildSheet("pf2e", "ossian-vale-level-6", { changes });
  built.sheet.definition = { ...built.sheet.definition, latest_version: 2 };
  return built;
}

function serve(built) {
  api.fetchLoreEntry.mockResolvedValue({ entry: ENTRY });
  api.fetchMembers.mockResolvedValue([]);
  api.fetchCampaigns.mockResolvedValue([{ id: "campaign-1", my_role: "gm" }]);
  sheets.fetchSheet.mockResolvedValue(built.sheet);
  sheets.fetchSheetDefinition.mockResolvedValue({ definition: built.definition });
  sheets.previewSheetUpgrade.mockResolvedValue(PREVIEW);
}

const open = () =>
  render(
    <MemoryRouter initialEntries={["/campaigns/campaign-1/wiki/entry-1/sheet"]}>
      <Routes>
        <Route path="/campaigns/:id/wiki/:entryId/sheet" element={<SheetPage />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => vi.clearAllMocks());

// The notice waits on the sheet, its definition, the campaign and the preview;
// on a busy runner the paper page takes longer than the default second to draw.
const WAIT = { timeout: 5000 };

it("offers the GM the update on an older sheet, and applies it on the version the sheet is at", async () => {
  const built = older();
  serve(built);
  const newer = older();
  newer.sheet.definition = { ...newer.sheet.definition, version: 2 };
  sheets.applySheetUpgrade.mockImplementation(async () => {
    sheets.fetchSheet.mockResolvedValue(newer.sheet);
    return newer.sheet;
  });
  const user = userEvent.setup();
  open();
  expect(await screen.findByText(/Saved against version 1 of the Pathfinder 2e sheet/, {}, WAIT)).toBeInTheDocument();
  expect(sheets.previewSheetUpgrade).toHaveBeenCalledWith("campaign-1", built.sheet.id, 2);
  await user.click(screen.getByRole("button", { name: "Update to version 2" }));
  const dialog = await screen.findByRole("dialog");
  await user.click(within(dialog).getByRole("button", { name: "Update to version 2" }));
  await waitFor(() => expect(sheets.applySheetUpgrade).toHaveBeenCalledWith("campaign-1", built.sheet.id, 2, built.sheet.version));
  expect(await screen.findByText("Updated to version 2")).toBeInTheDocument();
  expect(sheets.fetchSheet).toHaveBeenCalledTimes(2);
});

it("offers nothing to someone who is not the GM", async () => {
  const built = older({ access: MEMBER });
  serve(built);
  open();
  await screen.findByRole("heading", { level: 1, name: "Ossian Vale" });
  expect(screen.queryByText(/Saved against version/)).toBeNull();
  expect(sheets.previewSheetUpgrade).not.toHaveBeenCalled();
});

it("offers nothing on a sheet that is on the newest version", async () => {
  const built = buildSheet("pf2e", "ossian-vale-level-6");
  serve(built);
  open();
  await screen.findByRole("heading", { level: 1, name: "Ossian Vale" });
  expect(screen.queryByText(/Saved against version/)).toBeNull();
});

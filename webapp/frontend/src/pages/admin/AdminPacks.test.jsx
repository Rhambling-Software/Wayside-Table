/**
 * ADMIN-11 · Content packs, instance scope — the shared list and load form
 * (`contentPacksShared.jsx`, taken from CAMP-15) at instance scope, plus what
 * only the instance view adds: starter packs, and "Every member" as the
 * default rather than a campaign's "GM only".
 *
 * The shared pieces' own states (a pack still loading, a licence, turning one
 * off, the affirmation re-arming on a 422…) are `CampaignSettingsPacks.test.jsx`'s
 * to cover in full — duplicating them here would be two tests drifting apart
 * on the very thing extracting `contentPacksShared.jsx` was for. This file
 * covers only what is different at this scope, plus the "opens instance-scope
 * content packs, starters included" behaviour moved from `pages/Admin.test.jsx`
 * (deleted with the legacy page, lane 9 page 4d).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminPacks from "./AdminPacks.jsx";

const packsApi = vi.hoisted(() => ({
  listPacks: vi.fn(),
  getPack: vi.fn(),
  fetchAffirmation: vi.fn(),
  fetchFormats: vi.fn(),
  importInstancePack: vi.fn(),
  listStarters: vi.fn(),
  importStarter: vi.fn(),
  affirmationFromError: vi.fn(() => null),
  exportPackUrl: vi.fn(() => "/api/admin/content-packs/p1/export"),
}));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({
  ...(await importOriginal()),
  ...packsApi,
}));

const authApi = vi.hoisted(() => ({ fetchAdminUsers: vi.fn() }));
vi.mock("../../api/auth.js", () => authApi);
vi.mock("../../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(() => Promise.resolve([{ id: "g1", key: "pf2e", short_name: "PF2e" }])),
}));
const sheetsApi = vi.hoisted(() => ({ fetchAdminSheetDefinitions: vi.fn() }));
vi.mock("../../api/sheets.js", async (importOriginal) => ({ ...(await importOriginal()), ...sheetsApi }));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const AFFIRMATION = { version: "3", text: "I confirm this is Wayside Table's own." };

function renderPage() {
  render(
    <MemoryRouter>
      <AdminPacks />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  packsApi.listPacks.mockResolvedValue([]);
  packsApi.fetchAffirmation.mockResolvedValue(AFFIRMATION);
  packsApi.fetchFormats.mockResolvedValue([]);
  packsApi.listStarters.mockResolvedValue([]);
  authApi.fetchAdminUsers.mockResolvedValue([]);
  sheetsApi.fetchAdminSheetDefinitions.mockResolvedValue([]);
});

afterEach(() => {
  vi.clearAllMocks();
});

it("reads the instance's packs, not one campaign's", async () => {
  renderPage();
  await screen.findByText("Nothing loaded yet.", { exact: false });
  expect(packsApi.listPacks).toHaveBeenCalledWith({ scope: "instance" });
});

it("defaults the load form's visibility to Every member, in the instance's own words", async () => {
  renderPage();
  const group = await screen.findByRole("radiogroup", { name: "Who can look things up in it" });
  expect(within(group).getAllByRole("radio").map((r) => r.textContent)).toEqual(["Only GMs", "Every member"]);
  expect(within(group).getByRole("radio", { name: "Every member" })).toHaveAttribute("aria-checked", "true");
});

describe("starter packs", () => {
  it("says none are available yet, empty by default", async () => {
    renderPage();
    expect(await screen.findByText("Starter packs")).toBeInTheDocument();
    expect(await screen.findByText("No starter packs are available yet.")).toBeInTheDocument();
  });

  it("lists a starter, and adds it once affirmed", async () => {
    packsApi.listStarters.mockResolvedValue([
      { key: "srd-bestiary", name: "SRD Bestiary", system_key: "pf2e", licence: { name: "CC BY 4.0" } },
    ]);
    packsApi.importStarter.mockResolvedValue({ pack: { name: "SRD Bestiary" }, mode: "imported", warnings: [] });
    const user = userEvent.setup();
    renderPage();

    const row = (await screen.findByText("SRD Bestiary")).closest("li");
    const findAdd = () => within(row).getByRole("button", { name: "Add" });
    expect(findAdd()).toHaveAttribute("aria-disabled", "true");

    await user.click(await screen.findByRole("checkbox", { name: /I affirm the statement above/ }));
    // `Button` drops its "why" wrapper once enabled, remounting the element —
    // re-query rather than reuse the reference from before affirming.
    const add = findAdd();
    expect(add).not.toHaveAttribute("aria-disabled");

    await user.click(add);
    await waitFor(() =>
      expect(packsApi.importStarter).toHaveBeenCalledWith("srd-bestiary", { affirmed: true, affirmationVersion: "3" }),
    );
    expect(await screen.findByText("SRD Bestiary is in")).toBeInTheDocument();
    // Affirming a starter is per import, same rule as the load form's.
    expect(screen.getByRole("checkbox", { name: /I affirm the statement above/ })).not.toBeChecked();
  });

  it("doesn't call a starter ready while the pack is turned off (#1739)", async () => {
    packsApi.listStarters.mockResolvedValue([{ key: "srd", name: "SRD Bestiary", system_key: "pf2e", licence: {} }]);
    packsApi.importStarter.mockResolvedValue({
      pack: { name: "SRD Bestiary", status: "disabled" },
      mode: "imported",
      warnings: [],
    });
    const user = userEvent.setup();
    renderPage();
    const row = (await screen.findByText("SRD Bestiary")).closest("li");
    await user.click(await screen.findByRole("checkbox", { name: /I affirm the statement above/ }));
    await user.click(within(row).getByRole("button", { name: "Add" }));
    expect(await screen.findByText("SRD Bestiary is loaded, and still turned off")).toBeInTheDocument();
    expect(screen.queryByText(/Ready to look up/)).toBeNull();
  });
});

/* ── Sheet definitions (IS-430, lane 11 PR 14) ────────────────────────────── */

const PLAYER_CORE = {
  id: "p-core",
  name: "Pathfinder Player Core",
  status: "active",
  system_key: "pf2e",
  licence: { id: "orc", name: "ORC" },
  counts: { records: 1204 },
  imported_at: "2026-09-14T10:00:00Z",
};
const definition = (over) => ({
  id: "d",
  system_key: "pf2e",
  entity_kind: "character",
  version: 1,
  status: "active",
  source: "builtin",
  name: "Pathfinder 2e character (Remaster)",
  pack: null,
  sheets_count: 0,
  fixtures: { passed: 0, failed: 0, failures: [] },
  ...over,
});
const DEFINITIONS = [
  definition({ id: "d-c2", version: 2, source: "pack", pack: { id: "p-core", name: "Pathfinder Player Core" }, sheets_count: 3, fixtures: { passed: 4, failed: 0, failures: [] } }),
  definition({ id: "d-c1", version: 1, status: "deprecated", source: "pack", pack: { id: "p-core", name: "Pathfinder Player Core" }, sheets_count: 2, fixtures: { passed: 2, failed: 0, failures: [] } }),
  definition({ id: "d-k1", entity_kind: "creature", name: "Pathfinder 2e creature", sheets_count: 14, fixtures: { passed: 6, failed: 0, failures: [] } }),
];

describe("sheet definitions", () => {
  it("lists every definition, built in or from a pack, with its status", async () => {
    sheetsApi.fetchAdminSheetDefinitions.mockResolvedValue(DEFINITIONS);
    renderPage();
    const section = (await screen.findByRole("heading", { name: "Sheet definitions" })).closest("section");
    const table = await within(section).findByRole("table");
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(3);
    expect(rows[0]).toHaveTextContent("Pathfinder 2e character (Remaster) · PF2e");
    expect(rows[0]).toHaveTextContent("v2");
    expect(within(rows[0]).getByText("Active")).toBeInTheDocument();
    expect(rows[0]).toHaveTextContent("Pathfinder Player Core");
    expect(within(rows[1]).getByText("Deprecated")).toBeInTheDocument();
    expect(rows[2]).toHaveTextContent("Built in");
    expect(rows[2]).toHaveTextContent("14");
    expect(rows[2]).toHaveTextContent("6 pass");
  });

  it("shows a pack's own definitions on its row, and which sheets are on an old version", async () => {
    packsApi.listPacks.mockResolvedValue([PLAYER_CORE]);
    sheetsApi.fetchAdminSheetDefinitions.mockResolvedValue(DEFINITIONS);
    renderPage();
    const row = (await screen.findByText("Pathfinder Player Core", { selector: ".pk__name" })).closest("li");
    const defs = await within(row).findByTestId("pack-definitions");
    expect(defs).toHaveTextContent("character v2 (active, 3 sheets; v1 deprecated, 2 sheets still on it)");
    // The built-in creature definition is nobody's pack's.
    expect(defs).not.toHaveTextContent("creature");
    expect(defs).toHaveTextContent("6 samples evaluate to their expected values");
  });

  it("says so when the definitions would not load, and reads them again", async () => {
    sheetsApi.fetchAdminSheetDefinitions.mockRejectedValueOnce(new Error("boom")).mockResolvedValue(DEFINITIONS);
    const user = userEvent.setup();
    renderPage();
    expect(await screen.findByText("Wayside Table couldn’t load the sheet definitions.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Try again/ }));
    expect(await screen.findByText("Built in")).toBeInTheDocument();
  });

  it("shows the upload's report: an error stops the definition, the content still went in", async () => {
    packsApi.importInstancePack.mockResolvedValue({
      pack: { name: "Mothership 1e", counts: { records: 312 } },
      mode: "sync",
      warnings: [
        "sheets/character.json: this sheet definition was not activated (1 problem). The pack's content was imported.",
        "2 records had no licence.",
      ],
      sheet_definitions: [
        {
          file: "sheets/character.json",
          entity_kind: "character",
          version: 1,
          status: "refused",
          field_count: 41,
          errors: [
            {
              code: "unknown_path",
              message: "@saves.fear is not a field of this definition",
              where: "stress.max_expr",
              suggestion: "@saves.fear.value",
            },
          ],
          warnings: [
            { code: "no_reminders", message: "reminders is empty", where: "reminders" },
            { code: "no_heading", message: "the block view has no heading", where: "views.block" },
          ],
          fixtures: {
            passed: 2,
            failed: 1,
            failures: [{ file: "fixtures/android.json", path: "wounds.max", expected: 3, got: 2 }],
          },
        },
        {
          file: "sheets/creature.json",
          entity_kind: "creature",
          version: 1,
          status: "activated",
          field_count: 18,
          errors: [],
          warnings: [],
          fixtures: { passed: 1, failed: 0, failures: [] },
        },
      ],
    });
    const user = userEvent.setup();
    renderPage();
    await userEvent.upload(await screen.findByLabelText("The file"), new File(["{}"], "mothership-1e.qbpack"));
    await user.click(await screen.findByRole("checkbox", { name: /I have the right to load this/ }));
    await user.click(screen.getByRole("button", { name: "Load the pack" }));

    const report = await screen.findByRole("region", { name: "Sheet definitions in this pack" });
    const [character, creature] = within(report).getAllByTestId("sheet-report-entry");
    expect(character).toHaveTextContent("sheets/character.json: character v1; 41 fields, not activated");
    expect(character).toHaveTextContent("1 error:");
    expect(character).toHaveTextContent(
      "stress.max_expr @saves.fear is not a field of this definition (did you mean @saves.fear.value?)",
    );
    expect(character).toHaveTextContent("2 warnings:");
    expect(character).toHaveTextContent("reminders is empty");
    expect(character).toHaveTextContent("fixtures: 2 of 3 pass");
    expect(character).toHaveTextContent("fixtures/android.json expects wounds.max 3, got 2");
    expect(creature).toHaveTextContent("sheets/creature.json: creature v1; 18 fields, activated");
    expect(creature).toHaveTextContent("fixtures: the one sample evaluates to its expected values");
    expect(report).toHaveTextContent("The pack’s content went in.");
    // The report says the refusal; the plain list keeps only the rest.
    expect(screen.getByText("2 records had no licence.")).toBeInTheDocument();
    expect(screen.queryByText(/this sheet definition was not activated/)).toBeNull();
    // The list and the definitions are read again.
    await waitFor(() => expect(sheetsApi.fetchAdminSheetDefinitions).toHaveBeenCalledTimes(2));
  });
});

/* ── Browse (ADMIN-11b, #1241) ────────────────────────────────────────────── */

it("says a pack removed here goes from every campaign (#1753)", async () => {
  packsApi.listPacks.mockResolvedValue([PLAYER_CORE]);
  renderPage();
  await userEvent.click(within(await screen.findByTestId("pack-row")).getByRole("button", { name: "Remove" }));
  expect(screen.getByRole("dialog")).toHaveTextContent("go from every campaign’s look-ups and from the table.");
});

describe("Browse", () => {
  it("is a link on each pack, active or switched off, to that pack's records", async () => {
    packsApi.listPacks.mockResolvedValue([PLAYER_CORE, { ...PLAYER_CORE, id: "p-off", name: "Old pack", status: "disabled" }]);
    renderPage();
    const rows = await screen.findAllByTestId("pack-row");
    expect(within(rows[0]).getByRole("link", { name: "Browse" })).toHaveAttribute("href", "/admin/packs/p-core/browse");
    expect(within(rows[1]).getByRole("link", { name: "Browse" })).toHaveAttribute("href", "/admin/packs/p-off/browse");
  });

  it("is not offered for a pack that is still loading", async () => {
    packsApi.listPacks.mockResolvedValue([{ ...PLAYER_CORE, status: "importing" }]);
    renderPage();
    const row = await screen.findByTestId("pack-row");
    expect(within(row).queryByRole("link", { name: "Browse" })).not.toBeInTheDocument();
  });
});

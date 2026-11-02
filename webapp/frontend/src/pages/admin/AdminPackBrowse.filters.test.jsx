/**
 * ADMIN-11b · Admin's browse of one pack with a system's own filters (#1242):
 * the pack's fetchers carry the filters, the sort and the pack's id.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import AdminPackBrowse from "./AdminPackBrowse.jsx";

const packsApi = vi.hoisted(() => ({
  getPack: vi.fn(),
  enablePack: vi.fn(),
  fetchPackKinds: vi.fn(),
  fetchPackPage: vi.fn(),
  fetchPackFilters: vi.fn(),
  fetchPackEntry: vi.fn(),
}));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/auth.js", () => ({ fetchAdminUsers: vi.fn(() => Promise.resolve([])) }));
vi.mock("../../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(() => Promise.resolve([{ id: "g1", key: "pf2e", short_name: "Pathfinder 2e" }])),
}));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "a1", is_admin: true } }) }));

const ROW = {
  id: "e1",
  kind: "creature",
  name: "Kelp strangler",
  level: 4,
  traits: [],
  summary: "Fronds.",
  visibility: "gm",
  source: { pack_name: "Pathfinder 2e core" },
};
const FILTERS = {
  filters: [
    {
      key: "size",
      label: "Size",
      type: "choice",
      unit: null,
      replaces: null,
      choices: [
        { value: "medium", label: "Medium", count: 14 },
        { value: "large", label: "Large", count: 6 },
      ],
      range: null,
      count: null,
    },
  ],
  sorts: [
    { key: "name", label: "A–Z" },
    { key: "level", label: "Level" },
  ],
};

beforeEach(() => {
  vi.clearAllMocks();
  packsApi.getPack.mockResolvedValue({
    id: "p1",
    name: "Pathfinder 2e core",
    status: "active",
    system_key: "pf2e",
    licence: { name: "ORC licence" },
    counts: { records: 5157 },
    imported_at: "2026-10-26T10:00:00Z",
    imported_by: "u-dana",
  });
  packsApi.fetchPackKinds.mockResolvedValue({
    kinds: [{ kind: "creature", label: "Creatures", count: 20, gm_only: 0 }],
    packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
    gm_only_total: 0,
  });
  packsApi.fetchPackPage.mockResolvedValue({
    total: 20,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: 1, max: 20 },
    items: [ROW],
  });
  packsApi.fetchPackFilters.mockResolvedValue(FILTERS);
});

it("uses the pack's own filters and page routes", async () => {
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={["/admin/packs/p1/browse?kind=creature"]}>
      <Routes>
        <Route path="/admin/packs/:packId/browse" element={<AdminPackBrowse />} />
      </Routes>
    </MemoryRouter>,
  );
  await user.click(await screen.findByRole("button", { name: "Medium 14" }));
  await waitFor(() => expect(packsApi.fetchPackPage.mock.calls.at(-1)[1]).toMatchObject({ fvals: { size: "medium" } }));
  expect(packsApi.fetchPackPage.mock.calls.at(-1)[0]).toBe("p1");
  await waitFor(() => expect(packsApi.fetchPackFilters.mock.calls.at(-1)[1]).toMatchObject({ kind: "creature", fvals: { size: "medium" } }));
  expect(packsApi.fetchPackFilters.mock.calls.at(-1)[0]).toBe("p1");
  expect(screen.getByRole("combobox", { name: "Sort" })).toBeInTheDocument();
  expect(await screen.findByText("· 1 set")).toBeInTheDocument();
});

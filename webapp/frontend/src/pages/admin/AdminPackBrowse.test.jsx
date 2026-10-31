/**
 * ADMIN-11b · Browsing one pack (#1241): its details, the switched-off banner,
 * its kinds, a kind, and a record with no actions.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router";
import AdminPackBrowse from "./AdminPackBrowse.jsx";

const packsApi = vi.hoisted(() => ({
  getPack: vi.fn(),
  enablePack: vi.fn(),
  fetchPackKinds: vi.fn(),
  fetchPackPage: vi.fn(),
  fetchPackEntry: vi.fn(),
}));
vi.mock("../../api/contentPacks.js", async (importOriginal) => ({ ...(await importOriginal()), ...packsApi }));
vi.mock("../../api/auth.js", () => ({
  fetchAdminUsers: vi.fn(() => Promise.resolve([{ id: "u-dana", effective_display_name: "Dana" }])),
}));
vi.mock("../../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(() => Promise.resolve([{ id: "g1", key: "pf2e", short_name: "Pathfinder 2e" }])),
}));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: { id: "a1", is_admin: true } }) }));

const PACK = {
  id: "p1",
  name: "Pathfinder 2e core",
  status: "active",
  system_key: "pf2e",
  licence: { name: "ORC licence" },
  counts: { records: 5157 },
  imported_at: "2026-10-26T10:00:00Z",
  imported_by: "u-dana",
};
const KINDS = {
  kinds: [
    { kind: "creature", label: "Creatures", count: 1152, gm_only: 2 },
    { kind: "feat", label: "Feats", count: 1, gm_only: 0 },
  ],
  packs: [{ id: "p1", name: "Pathfinder 2e core", scope: "instance" }],
  gm_only_total: 2,
};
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

const renderPage = (url = "/admin/packs/p1/browse") =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/admin/packs/:packId/browse" element={<AdminPackBrowse />} />
      </Routes>
    </MemoryRouter>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  packsApi.getPack.mockResolvedValue(PACK);
  packsApi.fetchPackKinds.mockResolvedValue(KINDS);
  packsApi.fetchPackPage.mockResolvedValue({
    total: 1152,
    page: 1,
    per_page: 50,
    capped: false,
    level_range: { min: 1, max: 20 },
    items: [ROW],
  });
  packsApi.fetchPackEntry.mockResolvedValue({ ...ROW, body_md: "Lies flat on the water." });
  packsApi.enablePack.mockResolvedValue({});
});

it("names the pack, its status and what it is, with a way back to the list", async () => {
  renderPage();
  expect(await screen.findByRole("heading", { level: 1, name: "Pathfinder 2e core" })).toBeInTheDocument();
  expect(screen.getByText("Admin · Content packs")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: /Content packs/ })).toHaveAttribute("href", "/admin/packs");
  expect(screen.getByText("In use")).toBeInTheDocument();
  expect(await screen.findByText(/Pathfinder 2e · ORC licence · 5,157 records · loaded October 26 by Dana/)).toBeInTheDocument();
  expect(screen.queryByText("This pack is switched off")).not.toBeInTheDocument();
});

it("reads the pack's own kinds, with GM-only entries counted", async () => {
  renderPage();
  expect(await screen.findByRole("heading", { level: 2, name: "What it holds" })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: /Creatures\s*1,152/ })).toBeInTheDocument();
  expect(packsApi.fetchPackKinds).toHaveBeenCalledWith("p1", expect.anything());
  expect(screen.getByText("Counts include 2 entries only GMs see.")).toBeInTheDocument();
});

it("opens a kind with the library's list and filters, and a record with no actions", async () => {
  const user = userEvent.setup();
  renderPage();
  await user.click(await screen.findByRole("button", { name: /Creatures/ }));
  expect(await screen.findByLabelText("Lowest level")).toBeInTheDocument();
  expect(screen.getByLabelText(/Search creatures/)).toBeInTheDocument();
  expect(packsApi.fetchPackPage).toHaveBeenLastCalledWith("p1", expect.objectContaining({ kind: "creature", page: 1 }));
  expect(screen.getByText("GMs only")).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Kelp strangler" }));
  expect(await screen.findByText("Lies flat on the water.")).toBeInTheDocument();
  expect(packsApi.fetchPackEntry).toHaveBeenCalledWith("p1", "e1", expect.anything());
  expect(screen.queryByRole("button", { name: /Use it in a campaign|Make it ours|Copy a link/ })).not.toBeInTheDocument();
});

describe("a pack that is switched off", () => {
  beforeEach(() => packsApi.getPack.mockResolvedValue({ ...PACK, status: "disabled" }));

  it("says so in a chip and a warning, and still lists what it holds", async () => {
    renderPage();
    const banner = await screen.findByRole("alert");
    expect(within(banner).getByText("This pack is switched off")).toBeInTheDocument();
    expect(
      within(banner).getByText(
        "Nothing from it shows in campaigns or the library. Browsing it here is only for checking what it holds.",
      ),
    ).toBeInTheDocument();
    expect(screen.getByText("Switched off")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Creatures/ })).toBeInTheDocument();
  });

  it("switches it on, then reads the pack again", async () => {
    const user = userEvent.setup();
    renderPage();
    await user.click(await screen.findByRole("button", { name: "Switch it on" }));
    expect(packsApi.enablePack).toHaveBeenCalledWith("p1");
    await waitFor(() => expect(packsApi.getPack).toHaveBeenCalledTimes(2));
  });
});

it("offers to try again when the pack does not load", async () => {
  packsApi.getPack.mockRejectedValueOnce(new Error("boom"));
  const user = userEvent.setup();
  renderPage();
  await user.click(await screen.findByRole("button", { name: /Try again/ }));
  expect(await screen.findByRole("heading", { level: 1, name: "Pathfinder 2e core" })).toBeInTheDocument();
});

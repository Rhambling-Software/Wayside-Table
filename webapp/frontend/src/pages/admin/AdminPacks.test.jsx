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
vi.mock("../../api/gameSystems.js", () => ({ fetchGameSystems: vi.fn(() => Promise.resolve([])) }));
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const AFFIRMATION = { version: "3", text: "I confirm this is Quest Board's own." };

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
});

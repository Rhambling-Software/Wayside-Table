/**
 * Admin's index (§2.1) — D142's setup-leftovers box, and page 4d's own gate:
 * Plans & entitlements is `built: true` in `adminSections.js` but also
 * `hostedOnly`, so it stays off the index (and out of the Contents,
 * `useContents.test.js`'s own job) on every server that is not hosted.
 *
 * The leftovers box is moved from `pages/Admin.test.jsx`'s "names the steps
 * that were skipped, with a way back to them" group (deleted with the legacy
 * page, lane 9 page 4d) — the old banner pointed at `?tab=`; this one links
 * straight to the rebuilt section's address.
 */

import { cleanup, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminIndex from "./AdminIndex.jsx";

const adminApi = vi.hoisted(() => ({
  fetchAdminOverview: vi.fn(),
  fetchServerOwner: vi.fn(),
  acceptServerOwnershipOffer: vi.fn(),
  declineServerOwnershipOffer: vi.fn(),
}));
vi.mock("../../api/admin.js", () => adminApi);

const planApi = vi.hoisted(() => ({ fetchMyPlan: vi.fn() }));
vi.mock("../../api/plan.js", () => planApi);
const addonApi = vi.hoisted(() => ({ fetchAddon: vi.fn() }));
vi.mock("../../api/addon.js", () => addonApi);

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

function overview(overrides = {}) {
  return {
    user_count: 3,
    admin_count: 1,
    owner_name: "Dana",
    campaign_count: 2,
    campaign_failing_count: 0,
    recordings_on_disk: 0,
    recordings_failed: 0,
    last_backup_status: null,
    last_backup_at: null,
    pack_count: 0,
    pack_failed_count: 0,
    pack_importing_count: 0,
    open_notices: 0,
    ai_gap_counts: {},
    asr_configured: false,
    llm_configured: false,
    usage_runs_this_month: 0,
    bot_reachable: null,
    bot_key_ok: null,
    email_configured: false,
    email_from_address: null,
    any_secret_unreadable: false,
    audit_total: 0,
    skipped_setup_steps: [],
    ...overrides,
  };
}

function renderPage() {
  render(
    <MemoryRouter>
      <AdminIndex />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  adminApi.fetchServerOwner.mockResolvedValue({ owner_name: "Dana", open_offer: null });
  planApi.fetchMyPlan.mockResolvedValue({ hosted: false });
  addonApi.fetchAddon.mockResolvedValue({ pages: [] });
});

afterEach(() => {
  vi.clearAllMocks();
});

it("names the steps that were skipped, with a link to each rebuilt section", async () => {
  adminApi.fetchAdminOverview.mockResolvedValue(
    overview({ skipped_setup_steps: [{ step: "backups" }, { step: "ai" }] }),
  );
  renderPage();

  expect(await screen.findByText(/Setting this server up skipped 2 steps\./)).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Set up backups" })).toHaveAttribute("href", "/admin/backup");
  expect(screen.getByRole("link", { name: "Set up the models" })).toHaveAttribute("href", "/admin/ai");
});

it("says nothing when nothing was skipped", async () => {
  adminApi.fetchAdminOverview.mockResolvedValue(overview());
  renderPage();

  await screen.findByText("Users");
  expect(screen.queryByText(/skipped/)).not.toBeInTheDocument();
});

it("lists every built section except Plans & entitlements on a self-hosted instance", async () => {
  adminApi.fetchAdminOverview.mockResolvedValue(overview());
  renderPage();

  expect(await screen.findByText("Content packs")).toBeInTheDocument();
  expect(screen.queryByText("Plans & entitlements")).not.toBeInTheDocument();
});

it("adds Plans & entitlements once the instance is hosted", async () => {
  planApi.fetchMyPlan.mockResolvedValue({ hosted: true });
  adminApi.fetchAdminOverview.mockResolvedValue(overview());
  renderPage();

  expect(await screen.findByText("Plans & entitlements")).toBeInTheDocument();
});

it("lists an add-on's own admin pages, and nothing without one (#1143)", async () => {
  adminApi.fetchAdminOverview.mockResolvedValue(overview());
  renderPage();
  await screen.findByText("Content packs");
  expect(screen.queryByText("Added to this server")).not.toBeInTheDocument();
  cleanup();

  addonApi.fetchAddon.mockResolvedValue({
    pages: [
      { slot: "account", path: "things", label: "Your things" },
      { slot: "admin", path: "all-things", label: "Everyone’s things" },
    ],
  });
  renderPage();
  expect(await screen.findByRole("link", { name: /Everyone’s things/ })).toHaveAttribute("href", "/addon/all-things");
  expect(screen.queryByText("Your things")).not.toBeInTheDocument();
});

// #1680: this row said "Nothing stuck" whatever was stuck.
it.each([
  [{}, "Every secret can be read"],
  [{ ai_queue_backed_up: true }, "Work is waiting for the AI"],
  [{ ai_queue_backed_up: true, any_secret_unreadable: true }, "A secret can’t be read"],
])("says of the server’s health only what it has checked: %j", async (over, words) => {
  adminApi.fetchAdminOverview.mockResolvedValue(overview(over));
  renderPage();
  expect(await screen.findByText(words)).toBeInTheDocument();
});

it("gives the reason an offer wasn’t accepted (#1680)", async () => {
  adminApi.fetchAdminOverview.mockResolvedValue(overview());
  adminApi.fetchServerOwner.mockResolvedValue({
    owner_name: "Dana",
    open_offer: { id: "offer-1", to_user_id: "admin-1" },
  });
  adminApi.acceptServerOwnershipOffer.mockRejectedValue(
    Object.assign(new Error("This offer has run out."), { status: 409 }),
  );
  const user = userEvent.setup();
  renderPage();

  await user.click(await screen.findByRole("button", { name: "Accept" }));
  expect(await screen.findByText("This offer has run out.")).toBeInTheDocument();
});

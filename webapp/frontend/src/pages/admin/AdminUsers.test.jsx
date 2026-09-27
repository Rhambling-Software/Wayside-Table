/**
 * ADMIN-1 · Users — the list, and the two destructive actions (delete gated
 * behind the typed name, D12; make/remove administrator).
 *
 * Moved from `pages/Admin.test.jsx`'s Users-tab and delete-user groups
 * (deleted with the legacy page, lane 9 page 4d) — the words changed (kit
 * `Modal`s rather than the old page's own dialog), but the behaviour these
 * covered (typing the exact name to enable Delete permanently, and a 409
 * naming the campaigns blocking it) is this page's now, so it is tested here.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminUsers from "./AdminUsers.jsx";

const api = vi.hoisted(() => ({
  fetchAdminUsers: vi.fn(),
  setAdminStatus: vi.fn(),
  adminDeleteUser: vi.fn(),
}));
vi.mock("../../api/auth.js", () => api);

const admin = vi.hoisted(() => ({
  fetchServerOwner: vi.fn(),
  fetchMemberSearchScope: vi.fn(),
}));
vi.mock("../../api/admin.js", () => ({
  ...admin,
  offerServerOwnership: vi.fn(),
  cancelServerOwnershipOffer: vi.fn(),
  saveMemberSearchScope: vi.fn(),
}));

vi.mock("../../api/sessions.js", () => ({ fetchAdminUserDetail: vi.fn() }));

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true, is_server_owner: false } }),
}));

function buildUser(overrides = {}) {
  return {
    id: "user-2",
    display_name: "Alice",
    display_name_override: false,
    effective_display_name: "Alice",
    email: "alice@example.com",
    is_admin: false,
    is_server_owner: false,
    last_login_at: null,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

async function renderPage() {
  admin.fetchServerOwner.mockResolvedValue({ owner_name: "Dana", open_offer: null });
  admin.fetchMemberSearchScope.mockResolvedValue({ scope: "anyone" });
  render(
    <MemoryRouter>
      <AdminUsers />
    </MemoryRouter>,
  );
  await screen.findByText("Alice");
}

beforeEach(() => {
  api.fetchAdminUsers.mockResolvedValue([buildUser()]);
});

afterEach(() => {
  vi.clearAllMocks();
});

it("lists every account", async () => {
  await renderPage();
  expect(screen.getByText("Alice")).toBeInTheDocument();
  expect(screen.getByText("alice@example.com")).toBeInTheDocument();
});

describe("deleting an account", () => {
  it("gates Delete the account behind typing the name exactly", async () => {
    const user = userEvent.setup();
    await renderPage();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Alice's account?" });
    const confirm = within(dialog).getByRole("button", { name: "Delete the account" });
    expect(confirm).toHaveAttribute("aria-disabled", "true");

    await user.type(within(dialog).getByLabelText(/Type/), "Alic");
    expect(confirm).toHaveAttribute("aria-disabled", "true");
    await user.type(within(dialog).getByLabelText(/Type/), "e");
    expect(confirm).not.toHaveAttribute("aria-disabled");

    api.adminDeleteUser.mockResolvedValue(null);
    await user.click(confirm);
    await waitFor(() => expect(api.adminDeleteUser).toHaveBeenCalledWith("user-2"));
    await waitFor(() => expect(screen.queryByText("Alice")).not.toBeInTheDocument());
  });

  it("names the campaigns blocking a delete on a 409, and keeps the account", async () => {
    const err = Object.assign(new Error("You own one or more campaigns."), {
      status: 409,
      body: { campaigns: [{ id: "camp-1", name: "The Salt Crown" }] },
    });
    api.adminDeleteUser.mockRejectedValue(err);
    const user = userEvent.setup();
    await renderPage();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Type/), "Alice");
    await user.click(within(dialog).getByRole("button", { name: "Delete the account" }));

    const blocked = await screen.findByRole("dialog", { name: /owns a campaign/ });
    expect(blocked).toHaveTextContent("The Salt Crown");
    expect(screen.getByText("Alice")).toBeInTheDocument();
  });
});

describe("administrator status", () => {
  it("asks before making somebody an administrator", async () => {
    api.setAdminStatus.mockResolvedValue(null);
    const user = userEvent.setup();
    await renderPage();

    await user.click(screen.getByRole("button", { name: "Make administrator" }));
    const dialog = await screen.findByRole("dialog", { name: "Make Alice an administrator?" });
    await user.click(within(dialog).getByRole("button", { name: "Make administrator" }));

    await waitFor(() => expect(api.setAdminStatus).toHaveBeenCalledWith("user-2", true));
  });

  it("removes an administrator instantly, with an undo", async () => {
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    api.setAdminStatus.mockResolvedValue(null);
    const user = userEvent.setup();
    await renderPage();

    await user.click(screen.getByRole("button", { name: "Remove administrator" }));
    await waitFor(() => expect(api.setAdminStatus).toHaveBeenCalledWith("user-2", false));
    expect(await screen.findByText("Alice is no longer an administrator")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(api.setAdminStatus).toHaveBeenLastCalledWith("user-2", true));
  });
});

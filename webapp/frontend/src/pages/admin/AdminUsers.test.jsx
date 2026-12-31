/**
 * ADMIN-1 · Users — the list, and the two destructive actions (delete gated
 * behind the typed name, D12; make/remove administrator).
 *
 * Moved from `pages/Admin.test.jsx`'s Users-tab and delete-user groups
 * (deleted with the legacy page, lane 9 page 4d) — the words changed (kit
 * `Modal`s rather than the old page's own dialog), but the behaviour these
 * covered (typing the exact name to enable Delete permanently, and a 409
 * naming the campaigns blocking it) is this page's now, so it is tested here.
 *
 * While writing this, `Modal`'s "typed" tier turned out to be untested here
 * before: `MakeAdminModal` and `HandServerModal` passed `confirmLabel` and
 * `onConfirm` without a `tier`, which defaults to "ask" — a tier that draws
 * only whatever `actions` node is passed, ignoring `confirmLabel`/`onConfirm`
 * entirely. Both dialogs drew no buttons at all. Fixed alongside these tests
 * (`AdminUsers.jsx`, plus the same miss in `AdminCampaigns.jsx`'s
 * `HandOnModal`), with `tier="confirm"` on all three.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminUsers from "./AdminUsers.jsx";

const api = vi.hoisted(() => ({
  fetchAdminUsers: vi.fn(),
  fetchAdministrators: vi.fn(),
  setAdminStatus: vi.fn(),
  adminDeleteUser: vi.fn(),
  fetchWays: vi.fn(async () => ({ email: false, provider: true, provider_name: "" })),
}));
vi.mock("../../api/auth.js", () => api);
const signIn = vi.hoisted(() => ({ setSignInAddress: vi.fn() }));
vi.mock("../../api/signIn.js", () => signIn);

const admin = vi.hoisted(() => ({
  fetchServerOwner: vi.fn(),
  fetchMemberSearchScope: vi.fn(),
  fetchSignUps: vi.fn(),
  pauseSignUps: vi.fn(),
  offerServerOwnership: vi.fn(),
  cancelServerOwnershipOffer: vi.fn(),
  saveMemberSearchScope: vi.fn(),
}));
vi.mock("../../api/admin.js", () => admin);

vi.mock("../../api/sessions.js", () => ({ fetchAdminUserDetail: vi.fn(async () => ({ campaigns: [] })) }));

const me = vi.hoisted(() => ({ id: "admin-1", is_admin: true, is_server_owner: false }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: me }) }));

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

// Scoped to the table row: Alice's name can also sit in a hidden dialog's
// <select> (an admin, once promoted, is a candidate to hand the server to),
// and a bare `findByText("Alice")` would then match both.
async function renderPage() {
  render(
    <MemoryRouter>
      <AdminUsers />
    </MemoryRouter>,
  );
  return screen.findByRole("row", { name: /Alice/ });
}

beforeEach(() => {
  me.is_server_owner = false;
  admin.fetchServerOwner.mockResolvedValue({ owner_name: "Dana", open_offer: null });
  admin.fetchMemberSearchScope.mockResolvedValue({ scope: "anyone" });
  admin.fetchSignUps.mockResolvedValue({ paused: false });
  api.fetchAdminUsers.mockResolvedValue([buildUser()]);
  api.fetchAdministrators.mockResolvedValue([]);
});

afterEach(() => {
  vi.clearAllMocks();
});

it("lists every account", async () => {
  const row = await renderPage();
  expect(within(row).getByText("alice@example.com")).toBeInTheDocument();
});

it("scrolls inside a named, keyboard-reachable region, on a table with a width of its own (#872)", async () => {
  await renderPage();
  const region = screen.getByRole("region", { name: "Everyone on this server" });
  expect(region).toHaveAttribute("tabindex", "0");
  expect(region).toHaveClass("tscroll");
  expect(region.querySelector("table")).toHaveClass("atbl--wide");
});

describe("deleting an account", () => {
  it("gates Delete the account behind typing the name exactly", async () => {
    const user = userEvent.setup();
    const row = await renderPage();

    await user.click(within(row).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog", { name: "Delete Alice's account?" });
    const input = within(dialog).getByLabelText(/Type/);
    const confirmDisabled = () => within(dialog).getByRole("button", { name: "Delete the account" });
    expect(confirmDisabled()).toHaveAttribute("aria-disabled", "true");

    await user.type(input, "Alic");
    expect(confirmDisabled()).toHaveAttribute("aria-disabled", "true");
    await user.type(input, "e");
    // The button's own DOM node changes here: `Button` drops its "why" wrapper
    // once it is no longer disabled, so the live element has to be re-queried
    // rather than re-checking a reference taken before this render.
    const confirm = confirmDisabled();
    expect(confirm).not.toHaveAttribute("aria-disabled");

    api.adminDeleteUser.mockResolvedValue(null);
    api.fetchAdminUsers.mockResolvedValue([]);
    await user.click(confirm);
    await waitFor(() => expect(api.adminDeleteUser).toHaveBeenCalledWith("user-2"));
    await waitFor(() => expect(screen.queryByRole("row", { name: /Alice/ })).not.toBeInTheDocument());
  });

  it("names the campaigns blocking a delete on a 409, and keeps the account", async () => {
    const err = Object.assign(new Error("You own one or more campaigns."), {
      status: 409,
      body: { campaigns: [{ id: "camp-1", name: "The Salt Crown" }] },
    });
    api.adminDeleteUser.mockRejectedValue(err);
    const user = userEvent.setup();
    const row = await renderPage();

    await user.click(within(row).getByRole("button", { name: "Delete" }));
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText(/Type/), "Alice");
    await user.click(within(dialog).getByRole("button", { name: "Delete the account" }));

    const blocked = await screen.findByRole("dialog", { name: /owns a campaign/ });
    expect(blocked).toHaveTextContent("The Salt Crown");
    expect(await screen.findByRole("row", { name: /Alice/ })).toBeInTheDocument();
  });
});

describe("pausing new accounts (#1152)", () => {
  it("saves at once, and says so", async () => {
    admin.pauseSignUps.mockResolvedValue({ paused: true });
    renderPage();
    const pause = await screen.findByRole("switch", { name: "Pause new accounts" });
    expect(pause).not.toBeChecked();
    await userEvent.click(pause);
    await waitFor(() => expect(pause).toBeChecked());
    expect(admin.pauseSignUps).toHaveBeenCalledWith(true);
  });

  it("stays as it was when it can't be saved", async () => {
    admin.pauseSignUps.mockRejectedValue(new TypeError("Failed to fetch"));
    renderPage();
    const pause = await screen.findByRole("switch", { name: "Pause new accounts" });
    await userEvent.click(pause);
    expect(await screen.findByText(/didn’t save it/)).toBeInTheDocument();
    expect(pause).not.toBeChecked();
  });
});

describe("administrator status", () => {
  it("asks before making somebody an administrator", async () => {
    api.setAdminStatus.mockResolvedValue(null);
    const user = userEvent.setup();
    const row = await renderPage();

    await user.click(within(row).getByRole("button", { name: "Make administrator" }));
    const dialog = await screen.findByRole("dialog", { name: "Make Alice an administrator?" });
    await user.click(within(dialog).getByRole("button", { name: "Make administrator" }));

    await waitFor(() => expect(api.setAdminStatus).toHaveBeenCalledWith("user-2", true));
  });

  it("removes an administrator instantly, with an undo", async () => {
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    api.setAdminStatus.mockResolvedValue(null);
    const user = userEvent.setup();
    const row = await renderPage();

    await user.click(within(row).getByRole("button", { name: "Remove administrator" }));
    await waitFor(() => expect(api.setAdminStatus).toHaveBeenCalledWith("user-2", false));
    expect(await screen.findByText("Alice is no longer an administrator")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(api.setAdminStatus).toHaveBeenLastCalledWith("user-2", true));
  });
});

/* #1680: each of these failed without a word, or waited for ever. */
it("offers the server to the administrator chosen, not the first in the list (#1683)", async () => {
  me.is_server_owner = true;
  const everyone = [
    buildUser({
      id: "admin-1",
      display_name: "Dana",
      effective_display_name: "Dana",
      email: "dana@example.com",
      is_admin: true,
      is_server_owner: true,
    }),
    buildUser({ is_admin: true }),
    buildUser({ id: "user-3", display_name: "Marcus", effective_display_name: "Marcus", email: "marcus@example.com", is_admin: true }),
  ];
  api.fetchAdminUsers.mockResolvedValue(everyone);
  api.fetchAdministrators.mockResolvedValue(everyone);
  admin.offerServerOwnership.mockResolvedValue({});
  const user = userEvent.setup();
  await renderPage();

  await user.click(screen.getByRole("button", { name: "Hand the server on…" }));
  const dialog = await screen.findByRole("dialog", { name: "Hand this server on" });
  await user.selectOptions(within(dialog).getByLabelText("New owner"), "user-3");
  await user.click(within(dialog).getByRole("button", { name: "Offer it" }));
  await waitFor(() => expect(admin.offerServerOwnership).toHaveBeenCalledWith("user-3"));
});

describe("when something fails", () => {
  const down = () => new TypeError("Failed to fetch");

  it("still lists everyone when it can’t tell whether the server is on offer", async () => {
    me.is_server_owner = true;
    admin.fetchServerOwner.mockRejectedValueOnce(down());
    const user = userEvent.setup();
    await renderPage();

    const said = "Wayside Table couldn’t check whether you’ve offered this server to someone.";
    expect(screen.getByText(said)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText(said)).toBeNull());
  });

  it("says when Undo didn’t work, and still offers it", async () => {
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    api.setAdminStatus.mockResolvedValueOnce(null);
    api.setAdminStatus.mockRejectedValueOnce(down());
    const user = userEvent.setup();
    const row = await renderPage();

    await user.click(within(row).getByRole("button", { name: "Remove administrator" }));
    await user.click(await screen.findByRole("button", { name: "Undo" }));

    expect(await screen.findByText(/^Alice is still not an administrator\./)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toBeInTheDocument();
  });

  it("says the offer still stands when it wasn’t withdrawn", async () => {
    me.is_server_owner = true;
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    admin.fetchServerOwner.mockResolvedValue({
      owner_name: "Dana",
      open_offer: { id: "offer-1", to_user_id: "user-2" },
    });
    admin.cancelServerOwnershipOffer.mockRejectedValue(new TypeError("Failed to fetch"));
    const user = userEvent.setup();
    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Withdraw the offer" }));
    expect(await screen.findByText(/^The offer still stands\./)).toBeInTheDocument();
  });

  it("says when the search setting won’t load, and tries again", async () => {
    admin.fetchMemberSearchScope.mockRejectedValueOnce(down());
    const user = userEvent.setup();
    await renderPage();

    expect(await screen.findByText("Wayside Table couldn’t load this setting.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(screen.queryByText("Wayside Table couldn’t load this setting.")).toBeNull());
    expect(admin.fetchMemberSearchScope).toHaveBeenCalledTimes(2);
  });

  it("gives the server’s own reason when it refuses", async () => {
    api.setAdminStatus.mockRejectedValue(
      Object.assign(new Error("That account has been deleted."), { status: 409 }),
    );
    const user = userEvent.setup();
    const row = await renderPage();
    await user.click(within(row).getByRole("button", { name: "Make administrator" }));
    const dialog = await screen.findByRole("dialog", { name: "Make Alice an administrator?" });
    await user.click(within(dialog).getByRole("button", { name: "Make administrator" }));

    expect(await within(dialog).findByText("That account has been deleted.")).toBeInTheDocument();
  });
});

describe("by keyboard and by ear (#1686)", () => {
  it("names the arrow and the columns that had no name", async () => {
    const row = await renderPage();
    expect(within(row).getByRole("button", { name: "Details for Alice" })).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByRole("columnheader", { name: "Role" })).toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Actions" })).toBeInTheDocument();
  });

  it("goes back to their row once Undo has taken itself away", async () => {
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    api.setAdminStatus.mockResolvedValue(null);
    const user = userEvent.setup();
    const row = await renderPage();
    await user.click(within(row).getByRole("button", { name: "Remove administrator" }));
    await user.click(await screen.findByRole("button", { name: "Undo" }));

    await waitFor(() => expect(screen.getByRole("button", { name: "Details for Alice" })).toHaveFocus());
  });

  it("takes the offer’s banner away with the offer, and moves to the table", async () => {
    me.is_server_owner = true;
    api.fetchAdminUsers.mockResolvedValue([buildUser({ is_admin: true })]);
    admin.fetchServerOwner.mockResolvedValue({
      owner_name: "Dana",
      open_offer: { id: "offer-1", to_user_id: "user-2" },
    });
    admin.cancelServerOwnershipOffer.mockResolvedValue(null);
    const user = userEvent.setup();
    await renderPage();
    admin.fetchServerOwner.mockReturnValue(new Promise(() => {}));

    await user.click(await screen.findByRole("button", { name: "Withdraw the offer" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Withdraw the offer" })).toBeNull());
    const table = screen.getByRole("region", { name: "Everyone on this server" });
    await waitFor(() => expect(table).toHaveFocus());
  });

  it("keeps the table while the list is read again, and when that fails", async () => {
    api.setAdminStatus.mockResolvedValue(null);
    api.fetchAdminUsers.mockResolvedValueOnce([buildUser({ is_admin: true })]);
    let fail;
    api.fetchAdminUsers.mockReturnValueOnce(new Promise((_, reject) => (fail = reject)));
    const user = userEvent.setup();
    const row = await renderPage();
    await user.click(within(row).getByRole("button", { name: "Remove administrator" }));
    await waitFor(() => expect(api.fetchAdminUsers).toHaveBeenCalledTimes(2));
    expect(row).toBeInTheDocument();

    fail(new TypeError("Failed to fetch"));
    expect(await screen.findByText(/may be out of date/)).toBeInTheDocument();
    expect(row).toBeInTheDocument();
  });
});

describe("a server with more accounts than one read (#1670)", () => {
  const many = Array.from({ length: 150 }, (_, i) => buildUser({ id: `u${i}`, display_name: `P${i}`, effective_display_name: `P${i}` }));

  it("shows the first hundred, and the rest on Show more, leaving the keyboard on the table", async () => {
    api.fetchAdminUsers.mockImplementation(({ limit }) => Promise.resolve(many.slice(0, limit)));
    const user = userEvent.setup();
    render(<MemoryRouter><AdminUsers /></MemoryRouter>);
    expect(await screen.findByText("P99")).toBeInTheDocument();
    expect(screen.queryByText("P100")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Show more" }));
    expect(await screen.findByText("P149")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    await waitFor(() => expect(screen.getByRole("region", { name: "Everyone on this server" })).toHaveFocus());
  });
});

it("says the administrators couldn’t be loaded, rather than that there are none (#1670)", async () => {
  me.is_server_owner = true;
  api.fetchAdminUsers.mockResolvedValue([buildUser({ id: "admin-1", is_admin: true, is_server_owner: true })]);
  api.fetchAdministrators.mockRejectedValueOnce(new Error("no"));
  const user = userEvent.setup();
  render(<MemoryRouter><AdminUsers /></MemoryRouter>);
  await user.click(await screen.findByRole("button", { name: "Hand the server on…" }));
  const dialog = await screen.findByRole("dialog", { name: "Hand this server on" });
  expect(within(dialog).queryByText(/no other administrator/)).toBeNull();
  api.fetchAdministrators.mockResolvedValue([buildUser({ id: "user-3", effective_display_name: "Marcus", is_admin: true })]);
  await user.click(within(dialog).getByRole("button", { name: "Try again" }));
  expect(await within(dialog).findByRole("option", { name: "Marcus" })).toBeInTheDocument();
});

describe("a new address for someone locked out (#1148)", () => {
  it("is offered only where people sign in with a code, and never for the owner", async () => {
    api.fetchWays.mockResolvedValueOnce({ email: true, provider: false, provider_name: "" });
    api.fetchAdminUsers.mockResolvedValue([
      buildUser({ sign_in_email: "alice@example.com" }),
      buildUser({ id: "user-3", effective_display_name: "Olga", is_server_owner: true }),
      buildUser({ id: "user-4", effective_display_name: "Omar", is_admin: true }),
    ]);
    signIn.setSignInAddress.mockResolvedValue(buildUser({ sign_in_email: "new@example.com" }));
    render(
      <MemoryRouter>
        <AdminUsers />
      </MemoryRouter>,
    );
    // The owner's address is the owner's, and another administrator's is for the owner to set.
    await userEvent.click(await screen.findByRole("button", { name: "Details for Omar" }));
    expect(screen.queryByRole("button", { name: "Set a new address" })).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole("button", { name: "Details for Olga" }));
    expect(screen.queryByRole("button", { name: "Set a new address" })).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Details for Alice" }));
    await userEvent.click(await screen.findByRole("button", { name: "Set a new address" }));
    const dialog = screen.getByRole("dialog", { name: "Set a new address for Alice" });
    expect(dialog).toHaveTextContent("signs Alice out everywhere, removes their passkeys, and emails alice@example.com.");
    await userEvent.type(within(dialog).getByLabelText("New email address"), "new@example.com");
    await userEvent.click(within(dialog).getByRole("button", { name: "Set a new address" }));
    expect(signIn.setSignInAddress).toHaveBeenCalledWith("user-2", "new@example.com");
    expect(await screen.findByText("Alice has a new address")).toBeInTheDocument();
  });
});

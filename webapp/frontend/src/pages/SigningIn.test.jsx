/** Profile → Signing in, and the page an old address's email leads to (#1148). */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { ApiError } from "../api/client.js";
import RestoreAddress from "./RestoreAddress.jsx";
import { SigningIn } from "./SigningIn.jsx";

const auth = vi.hoisted(() => ({ fetchWays: vi.fn() }));
vi.mock("../api/auth.js", () => auth);
vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: null }) }));
vi.mock("../api/meta.js", () => ({ fetchMeta: () => new Promise(() => {}) }));
const api = vi.hoisted(() => ({
  fetchHowISignIn: vi.fn(),
  askForNewAddress: vi.fn(),
  takeNewAddress: vi.fn(),
  signOutEverywhere: vi.fn(),
  lookAtRestoreLink: vi.fn(),
  restoreAddress: vi.fn(),
}));
vi.mock("../api/signIn.js", () => api);

const keys = vi.hoisted(() => ({
  fetchPasskeys: vi.fn(),
  addPasskey: vi.fn(),
  renamePasskey: vi.fn(),
  removePasskey: vi.fn(),
}));
vi.mock("../api/passkeys.js", () => keys);
const device = vi.hoisted(() => ({ canUsePasskeys: vi.fn(), deviceName: vi.fn() }));
vi.mock("../passkeys.js", async () => ({ ...(await vi.importActual("../passkeys.js")), ...device }));

const PHONE = { id: "p1", name: "Priya’s phone", created_at: "2026-12-27T18:00:00Z", last_used_at: null };
const CODES = { email: "priya@example.com", confirmed_at: "2026-12-27T18:00:00Z", provider: false, provider_used_at: null };
const PROVIDER = { email: null, confirmed_at: null, provider: true, provider_used_at: "2026-12-26T18:00:00Z" };
const assign = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  auth.fetchWays.mockResolvedValue({ email: true, provider: true, provider_name: "Amberwake ID" });
  api.fetchHowISignIn.mockResolvedValue(CODES);
  vi.stubGlobal("location", { ...window.location, hash: "#the-token", assign });
});
afterEach(() => vi.unstubAllGlobals());

describe("Profile → Signing in", () => {
  it("changes the address with a code sent to the new one", async () => {
    api.askForNewAddress.mockResolvedValue({ email: "priya.k@example.com", in_log: false });
    api.takeNewAddress
      .mockRejectedValueOnce(new ApiError("Another account signs in with that address.", 409, {}))
      .mockResolvedValueOnce({ ...CODES, email: "priya.k@example.com" });
    render(<SigningIn />);
    expect(await screen.findByText(/^priya@example.com · confirmed /)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Change address" }));
    const dialog = screen.getByRole("dialog", { name: "Change address" });
    await userEvent.type(within(dialog).getByLabelText("New email address"), "priya.k@example.com{Enter}");
    const code = await within(dialog).findByLabelText("Code");
    await userEvent.type(code, "48217703{Enter}");
    expect(await within(dialog).findByText("Another account signs in with that address.")).toBeInTheDocument();
    await userEvent.type(code, "{Enter}");

    expect(await screen.findByText("Your address is saved")).toBeInTheDocument();
    expect(screen.getByText(/^priya.k@example.com · confirmed /)).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it.each([
    [{ restorable: true }, /a link that can restore it for 7 days/],
    [{ restorable: false }, /It also tells the old address\.$/],
    [{ restorable: true, by_provider: true }, /removes your passkeys and signs out your other devices/],
  ])("says what the old address gets: %j", async (more, words) => {
    api.fetchHowISignIn.mockResolvedValue({ ...CODES, ...more });
    render(<SigningIn />);
    await userEvent.click(await screen.findByRole("button", { name: "Change address" }));
    expect(screen.getByText(words)).toBeInTheDocument();
  });

  it("offers someone from the provider an address", async () => {
    api.fetchHowISignIn.mockResolvedValue(PROVIDER);
    render(<SigningIn />);
    expect(await screen.findByText("Amberwake ID")).toBeInTheDocument();
    expect(screen.getByText(/^Last used /)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Add an email address" }));
    expect(screen.getByRole("dialog", { name: "Add an email address" })).toBeInTheDocument();
  });

  it("offers no address where the server sends no codes", async () => {
    auth.fetchWays.mockResolvedValue({ email: false, provider: true, provider_name: "" });
    api.fetchHowISignIn.mockResolvedValue(PROVIDER);
    render(<SigningIn />);
    expect(await screen.findByText("Your identity provider")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /address/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign out everywhere" })).toBeInTheDocument();
  });

  it("signs out everywhere, after asking", async () => {
    api.signOutEverywhere.mockResolvedValue({ redirect: "/login" });
    render(<SigningIn />);
    await userEvent.click(await screen.findByRole("button", { name: "Sign out everywhere" }));
    expect(api.signOutEverywhere).not.toHaveBeenCalled();
    const dialog = screen.getByRole("dialog", { name: "Sign out everywhere" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Sign out everywhere" }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith("/login"));
  });
});

describe("Restore this address", () => {
  const draw = () =>
    render(
      <MemoryRouter>
        <RestoreAddress />
      </MemoryRouter>,
    );

  it("says what it does, and does it only when pressed", async () => {
    api.lookAtRestoreLink.mockResolvedValue({ email: "priya@example.com" });
    api.restoreAddress.mockResolvedValue({ email: "priya@example.com" });
    draw();
    await userEvent.click(await screen.findByRole("button", { name: "Restore this address" }));
    expect(api.lookAtRestoreLink).toHaveBeenCalledWith("the-token");
    expect(api.restoreAddress).toHaveBeenCalledWith("the-token");
    expect(await screen.findByText("Your address is restored")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute("href", "/login");
  });

  it("says when the link has run out", async () => {
    api.lookAtRestoreLink.mockRejectedValue(new ApiError("old", 410, {}));
    draw();
    expect(await screen.findByText("This link has run out")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Restore this address" })).not.toBeInTheDocument();
  });
});

describe("Profile → Signing in → Passkeys", () => {
  beforeEach(() => {
    auth.fetchWays.mockResolvedValue({ email: true, provider: false, provider_name: "", passkeys: true });
    keys.fetchPasskeys.mockResolvedValue([PHONE]);
    device.canUsePasskeys.mockReturnValue(true);
    device.deviceName.mockReturnValue("Mac");
  });

  it("adds one, named after the device", async () => {
    keys.fetchPasskeys.mockResolvedValue([]);
    keys.addPasskey
      .mockRejectedValueOnce(new DOMException("", "InvalidStateError"))
      .mockResolvedValueOnce({ ...PHONE, name: "Mac" });
    render(<SigningIn />);
    expect(await screen.findByText("You have no passkeys.")).toBeInTheDocument();
    const add = screen.getByRole("button", { name: "Add a passkey" });
    await userEvent.click(add);
    expect(await screen.findByText("This device already has a passkey for your account.")).toBeInTheDocument();
    await userEvent.click(add);
    expect(await screen.findByText("Mac")).toBeInTheDocument();
    expect(screen.getByText(/^Added .* · never used$/)).toBeInTheDocument();
    expect(keys.addPasskey).toHaveBeenLastCalledWith("Mac");
  });

  it("renames one", async () => {
    keys.renamePasskey
      .mockRejectedValueOnce(new ApiError("Enter a name.", 400, {}))
      .mockResolvedValueOnce({ ...PHONE, name: "Old phone" });
    render(<SigningIn />);
    await userEvent.click(await screen.findByRole("button", { name: "Rename passkey “Priya’s phone”" }));
    const field = within(screen.getByRole("dialog", { name: "Rename passkey" })).getByLabelText("Name");
    await userEvent.clear(field);
    await userEvent.type(field, "{Enter}");
    expect(await screen.findByText("Enter a name.")).toBeInTheDocument();
    await userEvent.type(field, "Old phone{Enter}");
    expect(await screen.findByText("Old phone")).toBeInTheDocument();
    expect(keys.renamePasskey).toHaveBeenLastCalledWith("p1", "Old phone");
  });

  it("removes one, even if it is gone already", async () => {
    keys.removePasskey.mockRejectedValue(new ApiError("Your account doesn't have that passkey any more.", 404, {}));
    render(<SigningIn />);
    await userEvent.click(await screen.findByRole("button", { name: "Remove passkey “Priya’s phone”" }));
    const dialog = screen.getByRole("dialog", { name: "Remove passkey “Priya’s phone”" });
    expect(within(dialog).getByText(/will need a code to sign in/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove passkey" }));
    expect(await screen.findByText("You have no passkeys.")).toBeInTheDocument();
  });

  it("says why a browser can't add one", async () => {
    device.canUsePasskeys.mockReturnValue(false);
    render(<SigningIn />);
    await screen.findByText("Priya’s phone");
    expect(screen.getByText("This browser can’t add passkeys here.")).toBeInTheDocument();
  });

  it("isn't there on a server without them", async () => {
    auth.fetchWays.mockResolvedValue({ email: true, provider: false, provider_name: "", passkeys: false });
    render(<SigningIn />);
    await screen.findByText("Email address");
    expect(screen.queryByText("Passkeys")).not.toBeInTheDocument();
    expect(keys.fetchPasskeys).not.toHaveBeenCalled();
  });
});

import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import Profile from "./Profile.jsx";
import * as authApi from "../api/auth.js";
import * as usersApi from "../api/users.js";

let mockUser = {
  id: "user-1",
  display_name: "Alice",
  display_name_override: null,
  timezone: null,
  recap_email_opt_in: false,
  refreshUser: vi.fn(),
};

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser, refreshUser: mockUser.refreshUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/auth.js", () => ({
  updateMe: vi.fn(),
}));

vi.mock("../api/users.js", () => ({
  addPlatformLink: vi.fn(),
  fetchPlatformLinks: vi.fn(),
  removePlatformLink: vi.fn(),
}));

async function renderPage() {
  usersApi.fetchPlatformLinks.mockResolvedValue([]);

  await act(async () => {
    render(
      <MemoryRouter>
        <Profile />
      </MemoryRouter>
    );
  });
}

describe("Profile", () => {
  beforeEach(() => {
    mockUser = {
      id: "user-1",
      display_name: "Alice",
      display_name_override: null,
      timezone: null,
      recap_email_opt_in: false,
      refreshUser: vi.fn(),
    };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // ── Page rendering ─────────────────────────────────────────────────────────

  it("renders the profile heading", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Your Profile" })).toBeInTheDocument();
  });

  it("shows the user's OIDC display name", async () => {
    await renderPage();

    expect(await screen.findByText("Alice")).toBeInTheDocument();
  });

  it("shows the Save changes button", async () => {
    await renderPage();

    expect(await screen.findByRole("button", { name: "Save changes" })).toBeInTheDocument();
  });

  // ── Profile form save ──────────────────────────────────────────────────────

  it("calls updateMe and shows Saved! on successful save", async () => {
    authApi.updateMe.mockResolvedValue({});
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(authApi.updateMe).toHaveBeenCalledOnce();
      expect(screen.getByText("Saved!")).toBeInTheDocument();
    });
  });

  it("shows an error message when updateMe fails", async () => {
    authApi.updateMe.mockRejectedValue(new Error("Network error"));
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Save changes" }));

    expect(await screen.findByText("Network error")).toBeInTheDocument();
  });

  it("sends the typed display name override to updateMe", async () => {
    authApi.updateMe.mockResolvedValue({});
    const user = userEvent.setup();

    await renderPage();

    const nameInput = await screen.findByPlaceholderText("Alice");
    await user.clear(nameInput);
    await user.type(nameInput, "Alyx");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(authApi.updateMe).toHaveBeenCalledWith(
        expect.objectContaining({ display_name_override: "Alyx" })
      );
    });
  });

  // ── Platform links ─────────────────────────────────────────────────────────

  it("shows Connected Accounts section", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Connected Accounts" })).toBeInTheDocument();
  });

  it("shows Discord as unlinked when no links exist", async () => {
    await renderPage();

    expect(
      await screen.findByText(/Link Discord from the bot using its account-linking flow/i)
    ).toBeInTheDocument();
  });

  it("shows a verified Discord account when a verified link exists", async () => {
    usersApi.fetchPlatformLinks.mockResolvedValue([
      { platform: "discord", platform_user_id: "123456789", verified_at: "2026-01-01T00:00:00Z" },
    ]);

    await act(async () => {
      render(<MemoryRouter><Profile /></MemoryRouter>);
    });

    expect(await screen.findByText("123456789")).toBeInTheDocument();
    expect(screen.getByText("verified")).toBeInTheDocument();
  });

  it("shows an Unlink button for a linked Discord account", async () => {
    usersApi.fetchPlatformLinks.mockResolvedValue([
      { platform: "discord", platform_user_id: "123456789", verified_at: null },
    ]);

    await act(async () => {
      render(<MemoryRouter><Profile /></MemoryRouter>);
    });

    expect(await screen.findByRole("button", { name: "Unlink" })).toBeInTheDocument();
  });

  it("calls removePlatformLink when Unlink is clicked", async () => {
    usersApi.fetchPlatformLinks.mockResolvedValue([
      { platform: "discord", platform_user_id: "123456789", verified_at: null },
    ]);
    usersApi.removePlatformLink.mockResolvedValue({});
    const user = userEvent.setup();

    await act(async () => {
      render(<MemoryRouter><Profile /></MemoryRouter>);
    });

    await user.click(await screen.findByRole("button", { name: "Unlink" }));

    expect(usersApi.removePlatformLink).toHaveBeenCalledWith("discord");
  });

  it("calls addPlatformLink when a Matrix ID is submitted", async () => {
    usersApi.addPlatformLink.mockResolvedValue({
      platform: "matrix",
      platform_user_id: "@alice:matrix.org",
      verified_at: null,
    });
    const user = userEvent.setup();

    await renderPage();

    const input = await screen.findByPlaceholderText("Matrix user ID");
    await user.type(input, "@alice:matrix.org");
    await user.click(screen.getByRole("button", { name: "Link" }));

    await waitFor(() => {
      expect(usersApi.addPlatformLink).toHaveBeenCalledWith("matrix", "@alice:matrix.org");
    });
  });
});

import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Profile from "./Profile.jsx";
import * as authApi from "../api/auth.js";
import * as usersApi from "../api/users.js";
import * as availabilityApi from "../api/availability.js";
import * as calendarApi from "../api/calendar.js";
import * as campaignsApi from "../api/campaigns.js";

let mockUser = {
  id: "user-1",
  display_name: "Alice",
  display_name_override: null,
  timezone: null,
  recap_email_opt_in: false,
  calendar_invite_opt_in: false,
  refreshUser: vi.fn(),
};

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser, refreshUser: mockUser.refreshUser }),
}));

vi.mock("../api/auth.js", () => ({
  updateMe: vi.fn(),
  deleteMe: vi.fn(),
}));

vi.mock("../api/users.js", () => ({
  addPlatformLink: vi.fn(),
  fetchPlatformLinks: vi.fn(),
  removePlatformLink: vi.fn(),
}));

vi.mock("../api/availability.js", () => ({
  fetchMyAvailability: vi.fn(),
  replaceMyAvailability: vi.fn(),
  fetchMyAbsences: vi.fn(),
  createMyAbsence: vi.fn(),
  deleteMyAbsence: vi.fn(),
}));

vi.mock("../api/calendar.js", () => ({
  fetchMyCalendarFeed: vi.fn(),
  generateMyCalendarFeed: vi.fn(),
  revokeMyCalendarFeed: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchCampaigns: vi.fn(),
  exportCampaign: vi.fn(),
}));

async function renderPage() {
  usersApi.fetchPlatformLinks.mockResolvedValue([]);
  // fetchMyAvailability/fetchMyAbsences defaults are set in beforeEach, so a
  // caller that overrides them before calling renderPage() isn't clobbered here.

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
    availabilityApi.fetchMyAvailability.mockResolvedValue({ windows: [] });
    availabilityApi.fetchMyAbsences.mockResolvedValue([]);
    calendarApi.fetchMyCalendarFeed.mockResolvedValue({ token: null, feed_url: null });
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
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

  it("sends calendar_invite_opt_in to updateMe", async () => {
    authApi.updateMe.mockResolvedValue({});
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByLabelText("Email me calendar invites"));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => {
      expect(authApi.updateMe).toHaveBeenCalledWith(
        expect.objectContaining({ calendar_invite_opt_in: true })
      );
    });
  });

  // ── Platform links ─────────────────────────────────────────────────────────

  it("shows Connected Accounts section", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Connected Accounts" })).toBeInTheDocument();
  });

  it("names /link and how to finish it when Discord is not linked", async () => {
    // The old copy said a linking flow existed without naming the command,
    // so the one thing a player had to know lived only in the docs (#392).
    usersApi.fetchPlatformLinks.mockResolvedValue([]);
    await renderPage();

    // Exact match, so this is the <code>/link</code> itself rather than any
    // ancestor whose text happens to contain it.
    expect(screen.getByText("/link")).toBeInTheDocument();
    expect(screen.getByText(/DM you a link/i)).toBeInTheDocument();
  });

  it("does not repeat the /link instruction once the account is linked", async () => {
    // renderPage() resets fetchPlatformLinks to [], so this renders directly.
    usersApi.fetchPlatformLinks.mockResolvedValue([
      {
        platform: "discord",
        platform_user_id: "123456",
        verified_at: "2026-01-01T00:00:00Z",
      },
    ]);

    await act(async () => {
      render(<MemoryRouter><Profile /></MemoryRouter>);
    });

    expect(await screen.findByText("123456")).toBeInTheDocument();
    expect(screen.queryByText(/DM you a link/i)).not.toBeInTheDocument();
  });

  it("shows Discord as unlinked when no links exist", async () => {
    await renderPage();

    expect(
      await screen.findByText(/Discord IDs cannot be entered by hand/i)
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

  // ── Availability ────────────────────────────────────────────────────────────

  it("shows the Availability heading", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Availability" })).toBeInTheDocument();
  });

  it("renders existing weekly windows from fetchMyAvailability", async () => {
    availabilityApi.fetchMyAvailability.mockResolvedValue({
      windows: [{ weekday: 1, start_time: "18:00:00", end_time: "22:00:00" }],
    });

    await renderPage();

    expect(await screen.findByDisplayValue("18:00")).toBeInTheDocument();
    expect(screen.getByDisplayValue("22:00")).toBeInTheDocument();
  });

  it("adds a window and saves the full set via replaceMyAvailability", async () => {
    availabilityApi.replaceMyAvailability.mockResolvedValue({
      windows: [{ weekday: 0, start_time: "18:00:00", end_time: "22:00:00" }],
    });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "+ Add window" }));
    await user.click(screen.getByRole("button", { name: "Save availability" }));

    await waitFor(() => {
      expect(availabilityApi.replaceMyAvailability).toHaveBeenCalledWith([
        { weekday: 0, start_time: "18:00", end_time: "22:00" },
      ]);
    });
  });

  it("removes a window row", async () => {
    availabilityApi.fetchMyAvailability.mockResolvedValue({
      windows: [{ weekday: 0, start_time: "18:00:00", end_time: "22:00:00" }],
    });
    const user = userEvent.setup();

    await renderPage();

    await screen.findByDisplayValue("18:00");
    await user.click(screen.getByText("✕"));

    expect(screen.queryByDisplayValue("18:00")).not.toBeInTheDocument();
  });

  // ── Absences ────────────────────────────────────────────────────────────────

  it("shows the Absences heading", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Absences" })).toBeInTheDocument();
  });

  it("renders existing absences from fetchMyAbsences", async () => {
    availabilityApi.fetchMyAbsences.mockResolvedValue([
      { id: "abs-1", start_date: "2026-08-01", end_date: "2026-08-10", note: "Vacation" },
    ]);

    await renderPage();

    expect(await screen.findByText("Vacation")).toBeInTheDocument();
    expect(screen.getByText("2026-08-01 – 2026-08-10")).toBeInTheDocument();
  });

  it("creates an absence via the add-absence form", async () => {
    availabilityApi.createMyAbsence.mockResolvedValue({
      id: "abs-2",
      start_date: "2026-09-01",
      end_date: "2026-09-05",
      note: null,
    });
    const user = userEvent.setup();

    await renderPage();

    await user.type(screen.getByLabelText("Start date"), "2026-09-01");
    await user.type(screen.getByLabelText("End date"), "2026-09-05");
    await user.click(screen.getByRole("button", { name: "Add absence" }));

    await waitFor(() => {
      expect(availabilityApi.createMyAbsence).toHaveBeenCalledWith({
        start_date: "2026-09-01",
        end_date: "2026-09-05",
        note: null,
      });
    });
  });

  it("deletes an absence when Delete is clicked", async () => {
    availabilityApi.fetchMyAbsences.mockResolvedValue([
      { id: "abs-1", start_date: "2026-08-01", end_date: "2026-08-10", note: null },
    ]);
    availabilityApi.deleteMyAbsence.mockResolvedValue(null);
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Delete" }));

    expect(availabilityApi.deleteMyAbsence).toHaveBeenCalledWith("abs-1");
  });

  // ── Calendar subscription (issue #107 Phase A) ────────────────────────────

  it("shows the Calendar subscription heading", async () => {
    await renderPage();

    expect(
      await screen.findByRole("heading", { name: "Calendar subscription" })
    ).toBeInTheDocument();
  });

  it("shows a Generate calendar feed button when no feed exists", async () => {
    await renderPage();

    expect(
      await screen.findByRole("button", { name: "Generate calendar feed" })
    ).toBeInTheDocument();
  });

  it("generates a feed and displays the URL with Regenerate/Revoke actions", async () => {
    calendarApi.generateMyCalendarFeed.mockResolvedValue({
      token: "tok-1",
      feed_url: "http://test/calendar/feed/tok-1.ics",
    });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Generate calendar feed" }));

    expect(await screen.findByDisplayValue("http://test/calendar/feed/tok-1.ics")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Regenerate" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Revoke" })).toBeInTheDocument();
  });

  it("shows the existing feed URL when one was already generated", async () => {
    calendarApi.fetchMyCalendarFeed.mockResolvedValue({
      token: "tok-existing",
      feed_url: "http://test/calendar/feed/tok-existing.ics",
    });

    await renderPage();

    expect(
      await screen.findByDisplayValue("http://test/calendar/feed/tok-existing.ics")
    ).toBeInTheDocument();
  });

  it("revokes the feed after confirmation", async () => {
    calendarApi.fetchMyCalendarFeed.mockResolvedValue({
      token: "tok-1",
      feed_url: "http://test/calendar/feed/tok-1.ics",
    });
    calendarApi.revokeMyCalendarFeed.mockResolvedValue(null);
    vi.stubGlobal("confirm", vi.fn(() => true));
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Revoke" }));

    await waitFor(() => {
      expect(calendarApi.revokeMyCalendarFeed).toHaveBeenCalledOnce();
    });
    expect(
      await screen.findByRole("button", { name: "Generate calendar feed" })
    ).toBeInTheDocument();

    vi.unstubAllGlobals();
  });

  it("does not revoke the feed when the confirmation is dismissed", async () => {
    calendarApi.fetchMyCalendarFeed.mockResolvedValue({
      token: "tok-1",
      feed_url: "http://test/calendar/feed/tok-1.ics",
    });
    vi.stubGlobal("confirm", vi.fn(() => false));
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Revoke" }));

    expect(calendarApi.revokeMyCalendarFeed).not.toHaveBeenCalled();

    vi.unstubAllGlobals();
  });

  // ── Account deletion (#117) ────────────────────────────────────────────────

  it("shows the Danger zone section with a Delete account button", async () => {
    await renderPage();

    expect(await screen.findByRole("heading", { name: "Danger zone" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete account" })).toBeInTheDocument();
  });

  it("shows GM campaign export links in the danger zone", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "camp-1", name: "Lost Mines", my_role: "gm" },
      { id: "camp-2", name: "Player Only", my_role: "player" },
    ]);
    const user = userEvent.setup();

    await renderPage();

    expect(await screen.findByText("Lost Mines")).toBeInTheDocument();
    expect(screen.queryByText("Player Only")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Export" }));
    expect(campaignsApi.exportCampaign).toHaveBeenCalledWith("camp-1", "Lost Mines");
  });

  it("gates the Delete permanently button behind typing the exact display name", async () => {
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Delete account" }));

    const confirmButton = screen.getByRole("button", { name: "Delete permanently" });
    expect(confirmButton).toBeDisabled();

    const input = screen.getByLabelText("Type your display name to confirm account deletion");
    await user.type(input, "Ali");
    expect(confirmButton).toBeDisabled();

    await user.type(input, "ce");
    expect(confirmButton).toBeEnabled();
  });

  it("calls deleteMe and redirects to /auth/logout on success", async () => {
    authApi.deleteMe.mockResolvedValue(null);
    const originalLocation = window.location;
    delete window.location;
    window.location = { ...originalLocation, href: "" };
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Delete account" }));
    await user.type(
      screen.getByLabelText("Type your display name to confirm account deletion"),
      "Alice"
    );
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));

    await waitFor(() => {
      expect(authApi.deleteMe).toHaveBeenCalledOnce();
      expect(window.location.href).toBe("/auth/logout");
    });

    window.location = originalLocation;
  });

  it("lists the campaigns the user owns on a 409 and keeps the account", async () => {
    const err = new Error("You own one or more campaigns.");
    err.status = 409;
    err.body = { campaigns: [{ id: "camp-1", name: "Lost Mines" }] };
    authApi.deleteMe.mockRejectedValue(err);
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Delete account" }));
    await user.type(
      screen.getByLabelText("Type your display name to confirm account deletion"),
      "Alice"
    );
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));

    expect(await screen.findByText(/Transfer ownership of each/)).toBeInTheDocument();
    // Each owned campaign links to its page, where the transfer control is (#644).
    expect(screen.getByRole("link", { name: "Lost Mines" })).toHaveAttribute(
      "href",
      "/campaigns/camp-1"
    );
    expect(screen.getByRole("button", { name: "Delete permanently" })).toBeInTheDocument();
  });
});

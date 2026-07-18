import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import Admin from "./Admin.jsx";
import * as authApi from "../api/auth.js";
import * as sessionsApi from "../api/sessions.js";

const mockNavigate = vi.fn();
let mockUser = { id: "admin-1", display_name: "Admin", is_admin: true };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
}));

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/auth.js", () => ({
  fetchAdminUsers: vi.fn(),
  setAdminStatus: vi.fn(),
  adminDeleteUser: vi.fn(),
}));

vi.mock("../api/sessions.js", () => ({
  adminRestoreAudio: vi.fn(),
  adminRetryAudio: vi.fn(),
  fetchAdminRecordings: vi.fn(),
  fetchAdminUserDetail: vi.fn(),
  fetchAudioRetention: vi.fn(),
  fetchAuditLog: vi.fn(),
  fetchBackupConfig: vi.fn(),
  fetchBackupLogs: vi.fn(),
  fetchLorePipelineMode: vi.fn(),
  fetchNotificationSettings: vi.fn(),
  fetchRetentionPolicy: vi.fn(),
  saveBackupConfig: vi.fn(),
  saveNotificationSettings: vi.fn(),
  sendTestEmail: vi.fn(),
  setAudioRetention: vi.fn(),
  setLorePipelineMode: vi.fn(),
  triggerBackup: vi.fn(),
  updateRetentionPolicy: vi.fn(),
}));

vi.mock("../api/users.js", () => ({
  fetchBotSettings: vi.fn(),
  pingBot: vi.fn(),
  regenerateBotApiKey: vi.fn(),
  saveBotSettings: vi.fn(),
  sendTestNotify: vi.fn(),
  testLlm: vi.fn(),
  testWhisper: vi.fn(),
}));

function buildUser(overrides = {}) {
  return {
    id: "user-2",
    effective_display_name: "Alice",
    email: "alice@example.com",
    is_admin: false,
    last_login: null,
    ...overrides,
  };
}

async function renderPage() {
  authApi.fetchAdminUsers.mockResolvedValue([buildUser()]);

  await act(async () => {
    render(
      <MemoryRouter>
        <Admin />
      </MemoryRouter>
    );
  });
}

describe("Admin", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "admin-1", display_name: "Admin", is_admin: true };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // ── Auth guard ─────────────────────────────────────────────────────────────

  it("redirects non-admin users to the dashboard", async () => {
    mockUser = { id: "user-1", display_name: "Player", is_admin: false };
    authApi.fetchAdminUsers.mockResolvedValue([]);

    await act(async () => {
      render(
        <MemoryRouter>
          <Admin />
        </MemoryRouter>
      );
    });

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true });
    });
  });

  it("does not redirect admin users", async () => {
    await renderPage();

    expect(mockNavigate).not.toHaveBeenCalled();
  });

  // ── Users tab ──────────────────────────────────────────────────────────────

  it("lists users in the users tab", async () => {
    await renderPage();

    expect(await screen.findByText("Alice")).toBeInTheDocument();
  });

  it("shows the Users tab as the default active tab", async () => {
    await renderPage();

    const usersTab = await screen.findByRole("button", { name: "Users" });
    expect(usersTab).toBeInTheDocument();
    expect(await screen.findByText("Alice")).toBeInTheDocument();
  });

  // ── Delete user (#117) ────────────────────────────────────────────────────

  it("shows a Delete action on each user row", async () => {
    await renderPage();

    await screen.findByText("Alice");
    expect(screen.getByRole("button", { name: "Delete" })).toBeInTheDocument();
  });

  it("gates the Delete permanently button behind typing the target's exact name", async () => {
    const user = userEvent.setup();

    await renderPage();
    await screen.findByText("Alice");

    await user.click(screen.getByRole("button", { name: "Delete" }));

    const confirmButton = screen.getByRole("button", { name: "Delete permanently" });
    expect(confirmButton).toBeDisabled();

    const input = screen.getByLabelText("Type user name to confirm deletion");
    await user.type(input, "Alic");
    expect(confirmButton).toBeDisabled();

    await user.type(input, "e");
    expect(confirmButton).toBeEnabled();
  });

  it("calls adminDeleteUser and removes the row on success", async () => {
    authApi.adminDeleteUser.mockResolvedValue(null);
    const user = userEvent.setup();

    await renderPage();
    await screen.findByText("Alice");

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.type(screen.getByLabelText("Type user name to confirm deletion"), "Alice");
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));

    await waitFor(() => {
      expect(authApi.adminDeleteUser).toHaveBeenCalledWith("user-2");
    });
    await waitFor(() => {
      expect(screen.queryByText("Alice")).not.toBeInTheDocument();
    });
  });

  it("shows the sole-GM blocking message on a 409 and keeps the row", async () => {
    const err = new Error("You are the only GM of one or more campaigns.");
    err.status = 409;
    err.body = { campaigns: [{ id: "camp-1", name: "Lost Mines" }] };
    authApi.adminDeleteUser.mockRejectedValue(err);
    const user = userEvent.setup();

    await renderPage();
    await screen.findByText("Alice");

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.type(screen.getByLabelText("Type user name to confirm deletion"), "Alice");
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));

    expect(await screen.findByText(/sole GM of: Lost Mines/)).toBeInTheDocument();
    expect(screen.getByText("alice@example.com")).toBeInTheDocument();
  });

  // ── Lore Pipeline tab ──────────────────────────────────────────────────────

  it("shows the Lore Pipeline tab button", async () => {
    await renderPage();

    expect(await screen.findByRole("button", { name: "Lore Pipeline" })).toBeInTheDocument();
  });

  it("loads and displays the current pipeline mode on the Lore Pipeline tab", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Lore Pipeline" }));

    expect(await screen.findByText("Multi-pass (recommended)")).toBeInTheDocument();
    expect(screen.getByText("Single-pass (fallback)")).toBeInTheDocument();
  });

  it("calls setLorePipelineMode when a pipeline mode button is clicked", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    sessionsApi.setLorePipelineMode.mockResolvedValue({ mode: "single_pass" });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Lore Pipeline" }));
    await user.click(await screen.findByRole("button", { name: /single.pass/i }));

    await waitFor(() => {
      expect(sessionsApi.setLorePipelineMode).toHaveBeenCalledWith("single_pass");
    });
  });

  it("shows a success message after saving a pipeline mode", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    sessionsApi.setLorePipelineMode.mockResolvedValue({ mode: "single_pass" });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Lore Pipeline" }));
    await user.click(await screen.findByRole("button", { name: /single.pass/i }));

    expect(await screen.findByText("Pipeline mode saved.")).toBeInTheDocument();
  });

  it("shows an error message when saving a pipeline mode fails", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    sessionsApi.setLorePipelineMode.mockRejectedValue(new Error("Server error"));
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Lore Pipeline" }));
    await user.click(await screen.findByRole("button", { name: /single.pass/i }));

    expect(await screen.findByText("Server error")).toBeInTheDocument();
  });

  // ── Data retention tab (#119) ─────────────────────────────────────────────

  it("shows the Data retention tab button", async () => {
    await renderPage();

    expect(await screen.findByRole("button", { name: "Data retention" })).toBeInTheDocument();
  });

  it("loads and displays the current retention policy on the Data retention tab", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "retain_days",
      audio_days: 14,
      transcript_mode: "retain_months",
      transcript_months: 3,
    });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Data retention" }));

    const modeSelects = await screen.findAllByLabelText("Mode");
    expect(modeSelects[0]).toHaveValue("retain_days");
    expect(modeSelects[1]).toHaveValue("retain_months");
    expect(screen.getByLabelText("Days")).toHaveValue(14);
    expect(screen.getByLabelText("Months")).toHaveValue(3);
  });

  it("hides the days/months inputs when modes don't need a count, and warns for delete_after_processing", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "delete_after_processing",
      audio_days: 30,
      transcript_mode: "retain_indefinitely",
      transcript_months: 6,
    });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Data retention" }));
    await screen.findAllByLabelText("Mode");

    expect(screen.queryByLabelText("Days")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Months")).not.toBeInTheDocument();
    expect(
      screen.getByText(/Raw audio is deleted right after transcription/)
    ).toBeInTheDocument();
  });

  it("saves the retention policy via PUT with the right body", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "delete_after_processing",
      audio_days: 30,
      transcript_mode: "retain_indefinitely",
      transcript_months: 6,
    });
    sessionsApi.updateRetentionPolicy.mockResolvedValue({
      audio_mode: "retain_days",
      audio_days: 14,
      transcript_mode: "retain_indefinitely",
      transcript_months: 6,
    });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Data retention" }));

    const modeSelects = await screen.findAllByLabelText("Mode");
    await user.selectOptions(modeSelects[0], "retain_days");
    const daysInput = await screen.findByLabelText("Days");
    await user.clear(daysInput);
    await user.type(daysInput, "14");
    await user.click(screen.getByRole("button", { name: "Save Settings" }));

    await waitFor(() => {
      expect(sessionsApi.updateRetentionPolicy).toHaveBeenCalledWith({
        audio_mode: "retain_days",
        audio_days: 14,
        transcript_mode: "retain_indefinitely",
        transcript_months: 6,
      });
    });
    expect(await screen.findByText("Retention policy saved.")).toBeInTheDocument();
  });

  it("shows a 422 error message inline when saving the retention policy fails", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "delete_after_processing",
      audio_days: 30,
      transcript_mode: "retain_indefinitely",
      transcript_months: 6,
    });
    sessionsApi.updateRetentionPolicy.mockRejectedValue(new Error("audio_days must be >= 1"));
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Data retention" }));
    await screen.findAllByLabelText("Mode");
    await user.click(screen.getByRole("button", { name: "Save Settings" }));

    expect(await screen.findByText("audio_days must be >= 1")).toBeInTheDocument();
  });

  // ── Audit log tab (#120) ──────────────────────────────────────────────────

  function buildAuditEntry(overrides = {}) {
    return {
      id: "audit-1",
      created_at: "2026-07-15T12:00:00Z",
      actor_id: "user-9",
      event: "campaign.archived",
      description: "Campaign archived",
      context: null,
      campaign_id: "camp-1",
      target_type: "campaign",
      target_id: "camp-1",
      ...overrides,
    };
  }

  it("shows the Audit log tab button", async () => {
    await renderPage();

    expect(await screen.findByRole("button", { name: "Audit log" })).toBeInTheDocument();
  });

  it("renders audit log rows when the tab is opened", async () => {
    sessionsApi.fetchAuditLog.mockResolvedValue({ entries: [buildAuditEntry()], total: 1 });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Audit log" }));

    expect(await screen.findByText("campaign.archived")).toBeInTheDocument();
    expect(screen.getByText("Campaign archived")).toBeInTheDocument();
  });

  it("shows 'system' for entries with no actor", async () => {
    sessionsApi.fetchAuditLog.mockResolvedValue({
      entries: [buildAuditEntry({ actor_id: null })],
      total: 1,
    });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Audit log" }));

    expect(await screen.findByText("system")).toBeInTheDocument();
  });

  it("expands a row to show the context JSON blob", async () => {
    sessionsApi.fetchAuditLog.mockResolvedValue({
      entries: [buildAuditEntry({ context: { foo: "bar" } })],
      total: 1,
    });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Audit log" }));
    await user.click(await screen.findByText("campaign.archived"));

    expect(await screen.findByText(/"foo": "bar"/)).toBeInTheDocument();
  });

  it("re-fetches with the applied filter params when Filter is clicked, resetting to page 0", async () => {
    sessionsApi.fetchAuditLog.mockResolvedValue({ entries: [buildAuditEntry()], total: 1 });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Audit log" }));
    await screen.findByText("campaign.archived");

    await user.type(screen.getByPlaceholderText("campaign."), "session.");
    await user.click(screen.getByRole("button", { name: "Filter" }));

    await waitFor(() => {
      expect(sessionsApi.fetchAuditLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ event: "session.", offset: 0 }),
        expect.any(Object),
      );
    });
  });

  it("advances the offset when Next is clicked", async () => {
    sessionsApi.fetchAuditLog.mockResolvedValue({ entries: [buildAuditEntry()], total: 100 });
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Audit log" }));
    await screen.findByText("campaign.archived");

    await user.click(screen.getByRole("button", { name: "Next" }));

    await waitFor(() => {
      expect(sessionsApi.fetchAuditLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ offset: 50 }),
        expect.any(Object),
      );
    });
  });
});

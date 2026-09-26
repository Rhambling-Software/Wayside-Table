import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Admin from "./Admin.jsx";
import * as authApi from "../api/auth.js";
import * as sessionsApi from "../api/sessions.js";
import * as usersApi from "../api/users.js";

const mockNavigate = vi.fn();
let mockUser = { id: "admin-1", display_name: "Admin", is_admin: true };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return {
    ...actual,
    useNavigate: () => mockNavigate,
  };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: mockUser }),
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
  fetchAiCapabilities: vi.fn(),
  // Bot Settings mounts the AI usage panel (#357), which reads this on mount.
  // Its own behaviour is covered in AdminAiUsage.test.jsx; here it only has to
  // exist, or every Bot Settings test fails inside an unrelated component.
  fetchAiUsage: vi.fn(),
  // Likewise the hardware profile panel (#353), which reads the last stored
  // preflight on mount. Covered in AdminHardwareProfile.test.jsx.
  fetchAiPreflight: vi.fn(),
  runAiPreflight: vi.fn(),
  fetchBotSettings: vi.fn(),
  pingBot: vi.fn(),
  regenerateBotApiKey: vi.fn(),
  saveBotSettings: vi.fn(),
  testLlm: vi.fn(),
  testWhisper: vi.fn(),
}));

// The Content packs tab (#553). Its own behaviour is covered in
// ContentPacks.test.jsx; here the module only has to resolve, or opening the
// tab fails inside an unrelated component.
vi.mock("../api/contentPacks.js", () => ({
  affirmationFromError: vi.fn(() => null),
  deletePack: vi.fn(),
  disablePack: vi.fn(),
  enablePack: vi.fn(),
  exportPackUrl: vi.fn(() => "/api/admin/content-packs/pack-1/export"),
  fetchAffirmation: vi.fn(() =>
    Promise.resolve({ version: "2026-09", text: "I confirm…", text_sha256: "x" }),
  ),
  fetchFormats: vi.fn(() => Promise.resolve([])),
  getPack: vi.fn(),
  importCampaignPack: vi.fn(),
  importInstancePack: vi.fn(),
  importStarter: vi.fn(),
  listPacks: vi.fn(() => Promise.resolve([])),
  listStarters: vi.fn(() => Promise.resolve([])),
}));

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(() => Promise.resolve([])),
}));

// What setting up this server left out (`IS-258`). Nothing, by default: the
// banner is about a server somebody walked through the wizard on.
const setupApi = vi.hoisted(() => ({ fetchSetupState: vi.fn() }));
vi.mock("../api/setup.js", () => ({ fetchSetupState: setupApi.fetchSetupState }));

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

async function renderPage(at = "/admin") {
  authApi.fetchAdminUsers.mockResolvedValue([buildUser()]);

  await act(async () => {
    render(
      <MemoryRouter initialEntries={[at]}>
        <Admin />
      </MemoryRouter>
    );
  });
}

describe("Admin", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockUser = { id: "admin-1", display_name: "Admin", is_admin: true };
    usersApi.fetchAiUsage.mockResolvedValue({
      days: 30,
      sessions: [],
      campaigns: [],
      months: [],
      pricing_as_of: "2026-05-01",
    });
    // "Nobody has measured this deployment yet" — the empty case, so the panel
    // renders without making these tests depend on a preflight result.
    usersApi.fetchAiPreflight.mockResolvedValue({ ran_at: null });
    setupApi.fetchSetupState.mockResolvedValue({
      done: [],
      skipped: [],
      completed_at: null,
      steps: [],
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  // ── Auth guard ─────────────────────────────────────────────────────────────

  // ── What setting up this server left out (`IS-258`, D70) ──────────────────

  it("names the steps that were skipped, with a way back to them", async () => {
    setupApi.fetchSetupState.mockResolvedValue({
      done: ["you", "key", "retention"],
      skipped: ["backups", "ai"],
      completed_at: "2026-09-22T12:00:00Z",
      steps: [],
    });
    await renderPage();

    const banner = await screen.findByRole("alert");
    expect(within(banner).getByText("This server is not finished")).toBeInTheDocument();
    expect(
      within(banner).getByText("Skipped when this server was set up: backups and the models."),
    ).toBeInTheDocument();
    // R1-8, D108: the wizard is closed once it is finished, so each skipped
    // step links to the Admin tab that does its job — never back into /setup.
    expect(within(banner).queryByRole("link", { name: "Finish setting up" })).toBeNull();
    expect(within(banner).getByRole("link", { name: "Set up backups" })).toHaveAttribute(
      "href",
      "/admin?tab=backup",
    );
    expect(within(banner).getByRole("link", { name: "Set up the models" })).toHaveAttribute(
      "href",
      "/admin?tab=bot",
    );
    for (const link of within(banner).getAllByRole("link")) {
      expect(link.getAttribute("href")).not.toMatch(/^\/setup/);
    }
  });

  it("opens the tab a skipped step's link names", async () => {
    setupApi.fetchSetupState.mockResolvedValue({
      done: [],
      skipped: ["backups"],
      completed_at: "2026-09-22T12:00:00Z",
      steps: [],
    });
    await renderPage("/admin?tab=backup");
    expect(screen.getByRole("button", { name: "Backup" })).toHaveClass("border-indigo-500");
    expect(screen.getByRole("button", { name: "Users" })).not.toHaveClass("border-indigo-500");
  });

  // "You" and the key are only ever asked during setup, and nothing in Admin
  // does either, so a skip of one is not a row nobody can clear.
  it("does not list a skip only the wizard could have answered", async () => {
    setupApi.fetchSetupState.mockResolvedValue({
      done: [],
      skipped: ["you", "key"],
      completed_at: "2026-09-22T12:00:00Z",
      steps: [],
    });
    await renderPage();
    expect(screen.queryByText("This server is not finished")).not.toBeInTheDocument();
  });

  it("says nothing when nothing was skipped", async () => {
    setupApi.fetchSetupState.mockResolvedValue({
      done: ["you", "backups", "key", "retention", "ai", "discord"],
      skipped: [],
      completed_at: "2026-09-22T12:00:00Z",
      steps: [],
    });
    await renderPage();
    expect(screen.queryByText("This server is not finished")).not.toBeInTheDocument();
  });

  // An instance that predates the wizard has an untouched setup state, and is
  // not a server somebody left half-done — D70 reminds, it does not nag.
  it("says nothing on a server that never went through the wizard", async () => {
    setupApi.fetchSetupState.mockResolvedValue({
      done: [],
      skipped: ["backups"],
      completed_at: null,
      steps: [],
    });
    await renderPage();
    expect(screen.queryByText("This server is not finished")).not.toBeInTheDocument();
  });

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

  it("shows the owned-campaigns blocking message on a 409 and keeps the row", async () => {
    const err = new Error("You own one or more campaigns.");
    err.status = 409;
    err.body = { campaigns: [{ id: "camp-1", name: "Lost Mines" }] };
    authApi.adminDeleteUser.mockRejectedValue(err);
    const user = userEvent.setup();

    await renderPage();
    await screen.findByText("Alice");

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.type(screen.getByLabelText("Type user name to confirm deletion"), "Alice");
    await user.click(screen.getByRole("button", { name: "Delete permanently" }));

    expect(await screen.findByText(/They own: Lost Mines/)).toBeInTheDocument();
    expect(screen.getByText("alice@example.com")).toBeInTheDocument();
  });

  // ── Content packs tab (#553) ───────────────────────────────────────────────

  it("opens instance-scope content packs, starters included", async () => {
    const user = userEvent.setup();
    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Content packs" }));

    const packsApi = await import("../api/contentPacks.js");
    expect(packsApi.listPacks).toHaveBeenCalledWith(
      { scope: "instance", campaignId: null },
      expect.anything(),
    );
    // Starters are an instance action, so they belong on this tab and nowhere
    // else. Empty is the normal state until a release publishes one.
    expect(await screen.findByText("Starter packs")).toBeInTheDocument();
    expect(
      screen.getByText("No starter packs are available yet."),
    ).toBeInTheDocument();
  });

  // ── Wiki pipeline tab ──────────────────────────────────────────────────────

  it("shows the Wiki pipeline tab button", async () => {
    await renderPage();

    expect(await screen.findByRole("button", { name: "Wiki pipeline" })).toBeInTheDocument();
  });

  it("loads and displays the current pipeline mode on the Wiki pipeline tab", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Wiki pipeline" }));

    expect(await screen.findByText("Multi-pass (recommended)")).toBeInTheDocument();
    expect(screen.getByText("Single-pass (fallback)")).toBeInTheDocument();
  });

  it("calls setLorePipelineMode when a pipeline mode button is clicked", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    sessionsApi.setLorePipelineMode.mockResolvedValue({ mode: "single_pass" });
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Wiki pipeline" }));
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

    await user.click(await screen.findByRole("button", { name: "Wiki pipeline" }));
    await user.click(await screen.findByRole("button", { name: /single.pass/i }));

    expect(await screen.findByText("Pipeline mode saved.")).toBeInTheDocument();
  });

  it("shows an error message when saving a pipeline mode fails", async () => {
    sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
    sessionsApi.setLorePipelineMode.mockRejectedValue(new Error("Server error"));
    const user = userEvent.setup();

    await renderPage();

    await user.click(await screen.findByRole("button", { name: "Wiki pipeline" }));
    await user.click(await screen.findByRole("button", { name: /single.pass/i }));

    expect(await screen.findByText("Server error")).toBeInTheDocument();
  });

  // ── Backup runs: where the dump is, and where it went (#753) ──────────────

  it("shows a backup's local path and where it was shipped, and copes with either alone", async () => {
    sessionsApi.fetchBackupConfig.mockResolvedValue({
      enabled: true,
      destination_path: ".",
      retention_count: 5,
      backup_root: "/app/backups",
      remote: "s3-backups:bucket/questboard",
      include_audio: false,
      rclone_available: true,
    });
    const base = { status: "success", completed_at: null, size_bytes: 2048, error_message: null };
    sessionsApi.fetchBackupLogs.mockResolvedValue([
      {
        ...base,
        id: "both",
        started_at: "2026-09-23T03:00:00Z",
        destination: "/app/backups/questboard_20260923T030000Z.dump",
        remote_destination: "s3-backups:bucket/questboard",
      },
      {
        // Shipped before #753: the local path was never kept.
        ...base,
        id: "remote-only",
        started_at: "2026-09-22T03:00:00Z",
        destination: null,
        remote_destination: "s3-backups:bucket/questboard",
      },
      {
        ...base,
        id: "local-only",
        started_at: "2026-09-21T03:00:00Z",
        destination: "/app/backups/questboard_20260921T030000Z.dump",
        remote_destination: null,
      },
    ]);
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Backup" }));

    const rows = (await screen.findAllByRole("row")).slice(1);
    expect(rows).toHaveLength(3);
    const [both, remoteOnly, localOnly] = rows.map((r) => within(r).getAllByRole("cell")[3]);
    expect(both).toHaveTextContent("/app/backups/questboard_20260923T030000Z.dump");
    expect(both).toHaveTextContent("Shipped to s3-backups:bucket/questboard");
    expect(remoteOnly).toHaveTextContent(/^Shipped to s3-backups:bucket\/questboard$/);
    expect(localOnly).toHaveTextContent(/^\/app\/backups\/questboard_20260921T030000Z\.dump$/);
  });

  it("defaults 'Include uploaded media' on, and saves it unchecked (#795, IS-396, A6)", async () => {
    sessionsApi.fetchBackupConfig.mockResolvedValue({
      enabled: true,
      destination_path: ".",
      retention_count: 5,
      backup_root: "/app/backups",
      remote: "",
      include_audio: false,
      include_media: true,
      rclone_available: true,
    });
    sessionsApi.fetchBackupLogs.mockResolvedValue([]);
    sessionsApi.saveBackupConfig.mockResolvedValue({});
    const user = userEvent.setup();

    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Backup" }));

    const mediaCheckbox = await screen.findByRole("checkbox", {
      name: /Include uploaded media/,
    });
    expect(mediaCheckbox).toBeChecked();

    await user.click(mediaCheckbox);
    await user.click(screen.getByRole("button", { name: "Save Settings" }));

    expect(sessionsApi.saveBackupConfig).toHaveBeenCalledWith(
      expect.objectContaining({ include_media: false }),
    );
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

  it("hides the days/months inputs when modes don't need a count, and explains trash_after_processing", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "trash_after_processing",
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
      screen.getByText(/Raw audio moves to the trash once a transcript exists/)
    ).toBeInTheDocument();
  });

  it("saves the retention policy via PUT with the right body", async () => {
    sessionsApi.fetchRetentionPolicy.mockResolvedValue({
      audio_mode: "trash_after_processing",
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
      audio_mode: "trash_after_processing",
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

  // ── AI capability panel (#358) ─────────────────────────────────────────────

  function buildBotSettings(overrides = {}) {
    return {
      api_key_configured: true,
      bot_token_configured: true,
      // Empty on purpose: a configured bot URL triggers an auto-ping, which is
      // not what these tests are about.
      bot_url: "",
      whisper_configured: true,
      whisper_endpoint_url: "https://whisper.example.test",
      asr_provider: "",
      asr_provider_resolved: "local_whisper",
      asr_provider_choices: ["local_whisper", "openai"],
      asr_model: "",
      llm_configured: true,
      llm_endpoint_url: "https://llm.example.test/v1",
      llm_model: "qwen3.5",
      llm_context_tokens: 32768,
      llm_provider: "",
      llm_provider_resolved: "llamacpp",
      llm_provider_choices: ["anthropic", "llamacpp", "ollama", "openai"],
      vad_trim_enabled: false,
      vad_min_silence_ms: 2000,
      vad_noise_floor_db: -30,
      ...overrides,
    };
  }

  const SCHEMA_GAP = {
    code: "llm_schema_not_enforced",
    severity: "high",
    title: "The model is not held to the format Quest Board asks for",
    consequence: "Events can be dropped, merged or mis-attributed with nothing failing.",
  };
  const TIMESTAMP_GAP = {
    code: "asr_no_word_timestamps",
    severity: "medium",
    title: "Quote timings are estimated rather than measured",
    consequence: "Jumping to a quote lands within a few seconds rather than on it.",
  };
  const GUESSED_GAP = {
    code: "llm_provider_guessed",
    severity: "low",
    title: "The provider was guessed from the URL, not configured",
    consequence: "Set 'Provider' explicitly to stop guessing.",
  };

  function buildCapabilities(overrides = {}) {
    return {
      asr: {
        configured: true,
        detail: null,
        provider: "local_whisper",
        word_timestamps: false,
        gaps: [TIMESTAMP_GAP],
      },
      llm: {
        configured: true,
        detail: null,
        provider: "llamacpp",
        provider_pinned: false,
        model: "qwen3.5",
        context_tokens: 32768,
        gaps: [SCHEMA_GAP, GUESSED_GAP],
      },
      gaps: [SCHEMA_GAP, TIMESTAMP_GAP, GUESSED_GAP],
      ...overrides,
    };
  }

  async function openBotSettings(capabilities = buildCapabilities()) {
    usersApi.fetchBotSettings.mockResolvedValue(buildBotSettings());
    usersApi.fetchAiCapabilities.mockResolvedValue(capabilities);
    const user = userEvent.setup();
    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Bot Settings" }));
    return user;
  }

  it("lists each capability gap with its consequence and severity", async () => {
    await openBotSettings();

    expect(
      await screen.findByText("What your AI configuration can and cannot do")
    ).toBeInTheDocument();

    const schema = screen.getByTestId("capability-gap-llm_schema_not_enforced");
    expect(schema).toHaveAttribute("data-severity", "high");
    expect(schema).toHaveTextContent(SCHEMA_GAP.title);
    // The consequence, not the mechanism — that is the whole point of #358.
    expect(schema).toHaveTextContent(/Events can be dropped/);
    expect(schema).toHaveTextContent("High impact");

    expect(
      screen.getByTestId("capability-gap-asr_no_word_timestamps")
    ).toHaveAttribute("data-severity", "medium");
    expect(
      screen.getByTestId("capability-gap-llm_provider_guessed")
    ).toHaveAttribute("data-severity", "low");
  });

  it("shows the schema gap first, ahead of the lesser ones", async () => {
    await openBotSettings();

    await screen.findByTestId("capability-gap-llm_schema_not_enforced");
    const rendered = screen
      .getAllByTestId(/^capability-gap-/)
      .map((el) => el.getAttribute("data-severity"));
    expect(rendered).toEqual(["high", "medium", "low"]);
  });

  it("names the resolved providers, and says when one was only guessed", async () => {
    await openBotSettings();

    // Scoped to the panel: "llamacpp" is also an option in the provider select
    // a few fields down, and matching that would prove nothing.
    const panel = await screen.findByTestId("ai-capability-panel");
    expect(within(panel).getByText("local_whisper")).toBeInTheDocument();
    expect(within(panel).getByText("llamacpp")).toBeInTheDocument();
    expect(within(panel).getByText(/detected from the URL/)).toBeInTheDocument();
  });

  it("says so plainly when a side is not configured, instead of showing nothing", async () => {
    await openBotSettings(
      buildCapabilities({
        asr: {
          configured: false,
          detail: "No transcription endpoint is set.",
          gaps: [],
        },
        gaps: [SCHEMA_GAP],
      })
    );

    expect(
      await screen.findByText(/No transcription endpoint is set/)
    ).toBeInTheDocument();
  });

  it("reports that a fully capable configuration has no gaps", async () => {
    await openBotSettings(
      buildCapabilities({
        asr: { configured: true, detail: null, provider: "local_whisper", gaps: [] },
        llm: {
          configured: true,
          detail: null,
          provider: "anthropic",
          provider_pinned: true,
          model: "claude-opus-5",
          context_tokens: 1000000,
          gaps: [],
        },
        gaps: [],
      })
    );

    expect(await screen.findByText(/No gaps/)).toBeInTheDocument();
  });

  // ── ASR provider select (#128) ───────────────────────────────────────────

  it("round-trips the ASR provider and model through a save", async () => {
    const user = await openBotSettings();
    usersApi.saveBotSettings.mockResolvedValue(
      buildBotSettings({ asr_provider: "openai", asr_model: "whisper-large-v3" })
    );

    const heading = await screen.findByText(/Whisper \(Transcription\)/);
    const whisper = within(heading.closest("div"));

    // Unpinned shows as "Detect from the URL", so re-saving cannot silently
    // pin whatever the sniff happened to land on.
    const select = whisper.getByRole("combobox");
    expect(select).toHaveValue("auto");
    // The options come from the backend's registry list; only their labels are
    // written here, so adding an adapter needs no frontend change.
    // Exact names: the "auto" option also mentions the resolved provider by
    // label, and a loose match there would prove nothing about the list.
    expect(
      whisper.getByRole("option", { name: "Bundled WhisperX (local)" })
    ).toBeInTheDocument();
    expect(
      whisper.getByRole("option", { name: "OpenAI-compatible (OpenAI, Groq, …)" })
    ).toBeInTheDocument();

    await user.selectOptions(select, "openai");
    await user.type(
      whisper.getByPlaceholderText(/whisper-large-v3-turbo/),
      "whisper-large-v3"
    );
    await user.click(
      within(heading.closest("form")).getByRole("button", { name: "Save Settings" })
    );

    await waitFor(() =>
      expect(usersApi.saveBotSettings).toHaveBeenCalledWith(
        expect.objectContaining({
          asr_provider: "openai",
          asr_model: "whisper-large-v3",
        })
      )
    );
  });

  it("names the guessed ASR provider on the auto option rather than leaving it blank", async () => {
    usersApi.fetchBotSettings.mockResolvedValue(
      buildBotSettings({
        whisper_endpoint_url: "https://api.groq.com/openai/v1",
        asr_provider: "",
        asr_provider_resolved: "openai",
      })
    );
    usersApi.fetchAiCapabilities.mockResolvedValue(buildCapabilities());
    const user = userEvent.setup();
    await renderPage();
    await user.click(await screen.findByRole("button", { name: "Bot Settings" }));

    const heading = await screen.findByText(/Whisper \(Transcription\)/);
    const whisper = within(heading.closest("div"));
    expect(
      whisper.getByRole("option", {
        name: /Detect from the URL — currently OpenAI-compatible/,
      })
    ).toBeInTheDocument();
    // And the model field offers that host's default rather than a generic
    // example, so a blank is visibly a choice rather than an omission.
    expect(
      whisper.getByPlaceholderText("whisper-large-v3-turbo (default)")
    ).toBeInTheDocument();
  });

  it("re-reads capabilities after the LLM test button runs, and shows what it found", async () => {
    const user = await openBotSettings();
    await screen.findByText("What your AI configuration can and cannot do");
    usersApi.fetchAiCapabilities.mockClear();
    usersApi.testLlm.mockResolvedValue({
      ok: true,
      response: "pong",
      elapsed_ms: 120,
      provider: "llamacpp",
      provider_pinned: false,
      gaps: [SCHEMA_GAP, GUESSED_GAP],
    });

    const llmHeading = screen.getByText(/LLM \(Summarisation\)/);
    await user.click(
      within(llmHeading.closest("div")).getByRole("button", { name: "Test connection" })
    );

    // Reachability was only ever half the answer.
    expect(await screen.findByText(/provider: llamacpp/)).toBeInTheDocument();
    expect(screen.getByText(/2 capability gaps/)).toBeInTheDocument();
    await waitFor(() => expect(usersApi.fetchAiCapabilities).toHaveBeenCalled());
  });
});

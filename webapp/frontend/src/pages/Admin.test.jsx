import React from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import Admin from "./Admin.jsx";
import * as authApi from "../api/auth.js";
import * as sessionsApi from "../api/sessions.js";
import * as usersApi from "../api/users.js";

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
}));

vi.mock("../api/sessions.js", () => ({
  adminRestoreAudio: vi.fn(),
  adminRetryAudio: vi.fn(),
  fetchAdminRecordings: vi.fn(),
  fetchAdminUserDetail: vi.fn(),
  fetchAudioRetention: vi.fn(),
  fetchBackupConfig: vi.fn(),
  fetchBackupLogs: vi.fn(),
  fetchLorePipelineMode: vi.fn(),
  fetchNotificationSettings: vi.fn(),
  saveBackupConfig: vi.fn(),
  saveNotificationSettings: vi.fn(),
  sendTestEmail: vi.fn(),
  setAudioRetention: vi.fn(),
  setLorePipelineMode: vi.fn(),
  triggerBackup: vi.fn(),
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
});

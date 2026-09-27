/**
 * ADMIN-4 · AI models — the capability panel, the two forms, Test on typed
 * values (A10, D147), the two modes and one Save, and "who uses their own".
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminAi from "./AdminAi.jsx";

const usersApi = vi.hoisted(() => ({
  fetchAiCapabilities: vi.fn(),
  fetchBotSettings: vi.fn(),
  fetchSummarisationMode: vi.fn(),
  saveBotSettings: vi.fn(),
  saveSummarisationMode: vi.fn(),
  testLlm: vi.fn(),
  testWhisper: vi.fn(),
}));
vi.mock("../../api/users.js", () => usersApi);

const adminApi = vi.hoisted(() => ({ fetchAdminCampaigns: vi.fn() }));
vi.mock("../../api/admin.js", () => adminApi);

const sessionsApi = vi.hoisted(() => ({
  fetchLorePipelineMode: vi.fn(),
  setLorePipelineMode: vi.fn(),
}));
vi.mock("../../api/sessions.js", () => sessionsApi);

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const SETTINGS = {
  bot_url: "http://bot:8081",
  whisper_endpoint_url: "http://10.3.0.28:9000",
  whisper_configured: true,
  llm_endpoint_url: "http://10.3.0.28:8090/v1",
  llm_model: "qwen3.5-32b",
  llm_context_tokens: 32768,
  llm_configured: true,
  llm_provider: "",
  llm_provider_resolved: "llama_cpp",
  llm_provider_choices: ["llama_cpp", "ollama", "openai", "anthropic"],
  asr_provider: "",
  asr_provider_resolved: "local_whisper",
  asr_provider_choices: ["local_whisper", "openai"],
  asr_model: "large-v3",
  api_key_configured: true,
  vad_trim_enabled: false,
  vad_min_silence_ms: 2000,
  vad_noise_floor_db: -30,
  allow_campaign_ai_overrides: true,
};

const CAPABILITIES = {
  asr: { configured: true, provider: "local_whisper", provider_pinned: true, model: "large-v3" },
  llm: { configured: true, provider: "llama_cpp", provider_pinned: true, model: "qwen3.5-32b", context_tokens: 32768 },
  gaps: [],
};

function renderPage() {
  render(
    <MemoryRouter>
      <AdminAi />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  usersApi.fetchBotSettings.mockResolvedValue(SETTINGS);
  usersApi.fetchAiCapabilities.mockResolvedValue(CAPABILITIES);
  usersApi.fetchSummarisationMode.mockResolvedValue({ mode: "beats" });
  sessionsApi.fetchLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
  adminApi.fetchAdminCampaigns.mockResolvedValue([
    { id: "c1", name: "The Amberwake Accord", uses_own_ai: true },
    { id: "c2", name: "Hollow & Ash", uses_own_ai: false },
  ]);
  usersApi.saveBotSettings.mockResolvedValue(SETTINGS);
  usersApi.saveSummarisationMode.mockResolvedValue({ mode: "beats" });
  sessionsApi.setLorePipelineMode.mockResolvedValue({ mode: "multi_pass" });
});

describe("AdminAi", () => {
  it("shows what the models can do, with no gaps", async () => {
    renderPage();
    expect(await screen.findByText(/Everything Quest Board asks of them, they can do/)).toBeVisible();
  });

  it("names the campaign using its own models", async () => {
    renderPage();
    expect(await screen.findByText(/The Amberwake Accord/)).toBeVisible();
  });

  // Moved from `pages/Admin.test.jsx`'s "says so plainly when a side is not
  // configured, instead of showing nothing" (deleted with the legacy page,
  // lane 9 page 4d).
  it("says plainly when a side is not configured, instead of showing nothing", async () => {
    usersApi.fetchAiCapabilities.mockResolvedValue({
      asr: { configured: false, detail: "No transcription endpoint is set.", gaps: [] },
      llm: CAPABILITIES.llm,
      gaps: [],
    });
    renderPage();
    expect(await screen.findByText(/No transcription endpoint is set/)).toBeVisible();
  });

  it("tests the transcriber on what is typed, dropping the transcript (A11.1)", async () => {
    usersApi.testWhisper.mockResolvedValue({ ok: true, transcript: "…", elapsed_ms: 1400, provider: "local_whisper", gaps: [] });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Turning speech into text/);

    const whisperSection = screen.getByText(/Turning speech into text/).closest("section");
    await user.click(within(whisperSection).getByRole("button", { name: "Test it" }));

    await waitFor(() => expect(usersApi.testWhisper).toHaveBeenCalled());
    const verdict = await within(whisperSection).findByText(/Answered in 1400 ms/);
    expect(verdict).toBeVisible();
    expect(verdict.textContent).not.toContain("…");
  });

  it("saves the whisper, LLM, modes and override fields together", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Turning speech into text/);

    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    expect(usersApi.saveBotSettings).toHaveBeenCalledWith(expect.objectContaining({ asr_model: "large-v3" }));
    expect(usersApi.saveSummarisationMode).toHaveBeenCalledWith("beats");
    expect(sessionsApi.setLorePipelineMode).toHaveBeenCalledWith("multi_pass");
  });
});

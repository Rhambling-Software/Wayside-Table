/**
 * ADMIN-4 · AI models — the capability panel, the two forms, Test on typed
 * values (A10, D147), the two modes and one Save, and "who uses their own".
 */

import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminAi from "./AdminAi.jsx";

const usersApi = vi.hoisted(() => ({
  fetchAiCapabilities: vi.fn(),
  fetchBotSettings: vi.fn(),
  saveBotSettings: vi.fn(),
  testLlm: vi.fn(),
  testWhisper: vi.fn(),
}));
vi.mock("../../api/users.js", () => usersApi);

const adminApi = vi.hoisted(() => ({ fetchAdminCampaigns: vi.fn() }));
vi.mock("../../api/admin.js", () => adminApi);

vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const SETTINGS = {
  bot_url: "http://bot:8081",
  whisper_endpoint_url: "http://10.3.0.28:9000",
  whisper_configured: true,
  whisper_api_key_set: false,
  llm_endpoint_url: "http://10.3.0.28:8090/v1",
  llm_model: "qwen3.5-32b",
  llm_context_tokens: 32768,
  llm_configured: true,
  llm_api_key_set: true,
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
  summarisation_mode: "beats",
  lore_pipeline_mode: "multi_pass",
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
  adminApi.fetchAdminCampaigns.mockResolvedValue([
    { id: "c1", name: "The Amberwake Accord", uses_own_ai: true },
    { id: "c2", name: "Hollow & Ash", uses_own_ai: false },
  ]);
  usersApi.saveBotSettings.mockResolvedValue(SETTINGS);
});

describe("AdminAi", () => {
  it("shows what the models can do, with no gaps", async () => {
    renderPage();
    expect(await screen.findByText(/Everything Wayside Table asks of them, they can do/)).toBeVisible();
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
    expect(verdict.closest("[role=status]")).not.toBeNull();
    expect(verdict.textContent).not.toContain("…");
  });

  it("saves the whisper, LLM, modes and override fields together", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Turning speech into text/);

    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Saved")).toBeVisible());
    // One request: a second one could fail after the first had saved.
    await user.click(screen.getByRole("switch", { name: /trim/i }));
    expect(screen.queryByText("Saved")).not.toBeInTheDocument();
    expect(usersApi.saveBotSettings).toHaveBeenCalledTimes(1);
    expect(usersApi.saveBotSettings).toHaveBeenCalledWith(
      expect.objectContaining({
        asr_model: "large-v3",
        allow_campaign_ai_overrides: true,
        summarisation_mode: "beats",
        lore_pipeline_mode: "multi_pass",
      }),
    );
  });

  // #879 item 4 backfill — moved/adapted from the legacy pages/Admin.test.jsx,
  // which covered these against the old Bot Settings tab.

  it("lists capability gaps high impact first, each with its consequence and severity", async () => {
    usersApi.fetchAiCapabilities.mockResolvedValue({
      asr: CAPABILITIES.asr,
      llm: CAPABILITIES.llm,
      gaps: [
        {
          code: "llm_schema_not_enforced",
          severity: "high",
          title: "The model is not held to the format Wayside Table asks for",
          consequence: "Events can be dropped, merged or mis-attributed with nothing failing.",
        },
        {
          code: "asr_no_word_timestamps",
          severity: "medium",
          title: "Quote timings are estimated rather than measured",
          consequence: "Jumping to a quote lands within a few seconds rather than on it.",
        },
        {
          code: "llm_provider_guessed",
          severity: "low",
          title: "The provider was guessed from the URL, not configured",
          consequence: "Set 'Provider' explicitly to stop guessing.",
        },
      ],
    });
    renderPage();

    const items = await screen.findAllByRole("listitem");
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent("High impact");
    expect(items[0]).toHaveTextContent("Events can be dropped, merged or mis-attributed");
    expect(items[1]).toHaveTextContent("Worth knowing");
    expect(items[2]).toHaveTextContent("Minor");
  });

  it("notes when a side's provider was only guessed from the address, not configured", async () => {
    usersApi.fetchAiCapabilities.mockResolvedValue({
      asr: { configured: true, provider: "openai", provider_pinned: false, model: "whisper-large-v3" },
      llm: CAPABILITIES.llm,
      gaps: [],
    });
    renderPage();

    expect(await screen.findByText(/worked out from the address/)).toBeVisible();
  });

  it("round-trips the ASR provider and model through a save", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Turning speech into text/);

    const whisperSection = screen.getByText(/Turning speech into text/).closest("section");
    const select = within(whisperSection).getByRole("combobox", { name: "Kind of server" });
    expect(select).toHaveValue("auto");
    await user.selectOptions(select, "openai");
    const modelField = within(whisperSection).getByLabelText("Model");
    await user.clear(modelField);
    await user.type(modelField, "whisper-large-v3");

    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(usersApi.saveBotSettings).toHaveBeenCalledWith(
        expect.objectContaining({ asr_provider: "openai", asr_model: "whisper-large-v3" }),
      ),
    );
  });

  it("changes the wiki pipeline mode and saves it with everything else", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Wiki suggestions/);

    await user.click(screen.getByRole("radio", { name: /1 pass/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() =>
      expect(usersApi.saveBotSettings).toHaveBeenCalledWith(
        expect.objectContaining({ lore_pipeline_mode: "single_pass", asr_model: "large-v3" }),
      ),
    );
  });

  it("shows a banner when the save fails, without the server's own error", async () => {
    usersApi.saveBotSettings.mockRejectedValue(new Error("Server error"));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(/Wiki suggestions/);

    await user.click(screen.getByRole("radio", { name: /1 pass/ }));
    await user.click(screen.getByRole("button", { name: "Save" }));

    await waitFor(() => expect(screen.getByText("Not saved")).toBeVisible());
    expect(screen.getByText(/Wayside Table didn’t answer/)).toBeVisible();
    expect(screen.queryByText(/Server error/)).not.toBeInTheDocument();
  });
});

const section = (name) => screen.getByRole("heading", { name }).closest("section");
const SPEECH = /Turning speech into text/;
const refusal = (status, message) => Object.assign(new Error(message), { status });

describe("what a save sends and shows (#1679, #1622, #1623)", () => {
  const TRIMMING = { ...SETTINGS, vad_trim_enabled: true, vad_noise_floor_db: -45 };

  it("sends a cleared address as blank, and redraws from what the server kept", async () => {
    usersApi.saveBotSettings.mockResolvedValue({
      ...SETTINGS,
      whisper_endpoint_url: "",
      whisper_configured: false,
      llm_model: "kept-by-the-server",
    });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    await user.clear(within(section(SPEECH)).getByLabelText("Where it runs"));
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Saved")).toBeVisible();
    expect(usersApi.saveBotSettings).toHaveBeenCalledWith(expect.objectContaining({ whisper_endpoint_url: "" }));
    expect(within(section(SPEECH)).getByLabelText("Where it runs")).toHaveValue("");
    expect(screen.getByDisplayValue("kept-by-the-server")).toBeVisible();
  });

  it("shows the server's reason when it refuses a value", async () => {
    usersApi.saveBotSettings.mockRejectedValue(refusal(400, "That address is not allowed."));
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("That address is not allowed.")).toBeVisible();
  });

  it.each([
    ["Silence longer than", "", "Type a whole number from 100 to 60000."],
    ["Anything quieter than", "0", "Type a whole number from -60 to -10."],
    [/How much it can read at once/, "", "Type a whole number, 0 or more."],
  ])("stops at a number box it can't save: %s holding %j", async (label, typed, message) => {
    usersApi.fetchBotSettings.mockResolvedValue(TRIMMING);
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    const box = screen.getByLabelText(label);
    await user.clear(box);
    expect(box).toHaveValue(null);
    if (typed) await user.type(box, typed);
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText(message)).toBeVisible();
    expect(usersApi.saveBotSettings).not.toHaveBeenCalled();
  });

  it("sends the trim's numbers only while the trim is on", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved");
    const sent = usersApi.saveBotSettings.mock.calls[0][0];
    expect(sent.vad_trim_enabled).toBe(false);
    expect(sent).not.toHaveProperty("vad_min_silence_ms");
    expect(sent).not.toHaveProperty("vad_noise_floor_db");
  });

  it("does not pin a context window nobody typed", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    await user.click(screen.getByRole("button", { name: "Save" }));
    await screen.findByText("Saved");
    expect(usersApi.saveBotSettings.mock.calls[0][0]).not.toHaveProperty("llm_context_tokens");

    const box = screen.getByLabelText(/How much it can read at once/);
    await user.clear(box);
    await user.type(box, "8192");
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(usersApi.saveBotSettings).toHaveBeenLastCalledWith(expect.objectContaining({ llm_context_tokens: 8192 })),
    );
  });

  it("says which side has a key, not which side has an address", async () => {
    renderPage();
    await screen.findByText(SPEECH);
    const [speech, model] = screen.getAllByLabelText("Key");
    expect(speech).toHaveAttribute("placeholder", "No key set");
    expect(model).toHaveAttribute("placeholder", "A key is set. Leave blank to keep it.");
    expect(screen.queryByRole("button", { name: "Remove the transcriber key" })).not.toBeInTheDocument();
  });

  it("removes a key without saving the rest of the form", async () => {
    usersApi.saveBotSettings.mockResolvedValue({ ...SETTINGS, llm_api_key_set: false });
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    const model = screen.getByDisplayValue("qwen3.5-32b");
    await user.clear(model);
    await user.type(model, "half-typed");
    await user.click(screen.getByRole("button", { name: "Remove the summarizer key" }));

    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Remove the summarizer key" })).not.toBeInTheDocument(),
    );
    expect(usersApi.saveBotSettings).toHaveBeenCalledWith({ clear_llm_key: true });
    expect(screen.getByDisplayValue("half-typed")).toBeVisible();
  });

  it("says a new address drops the saved key, and that a new path does not", async () => {
    const user = userEvent.setup();
    renderPage();
    await screen.findByText(SPEECH);
    const address = screen.getByDisplayValue("http://10.3.0.28:8090/v1");
    await user.type(address, "/");
    expect(screen.queryByText(/The saved key is for the old address/)).not.toBeInTheDocument();
    await user.clear(address);
    await user.type(address, "https://other.example/v1");
    expect(screen.getByText(/The saved key is for the old address/)).toBeVisible();
  });
});

it("keeps a model typed while the save was on its way (#1682)", async () => {
  let finish;
  usersApi.saveBotSettings.mockImplementation(
    () =>
      new Promise((resolve) => {
        finish = () => resolve(SETTINGS);
      }),
  );
  const user = userEvent.setup();
  renderPage();

  const [box] = await screen.findAllByLabelText("Model");
  fireEvent.change(box, { target: { value: "first-model" } });
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() => expect(finish).toBeTruthy());
  fireEvent.change(screen.getAllByLabelText("Model")[0], { target: { value: "second-model" } });
  await act(async () => finish());

  expect(screen.getAllByLabelText("Model")[0]).toHaveValue("second-model");
});

// #1685: the 2 halves of this form look the same, so every box holds something
// different: a key sent to the other half's server would show here.
it("sends each side's address, model and key as its own, in the tests and in the save", async () => {
  usersApi.testWhisper.mockResolvedValue({ ok: true, elapsed_ms: 1, gaps: [] });
  usersApi.testLlm.mockResolvedValue({ ok: true, elapsed_ms: 1, gaps: [] });
  const user = userEvent.setup();
  renderPage();
  const speech = within((await screen.findByText(/Turning speech into text/)).closest("section"));
  const writing = within(screen.getByText(/Summaries, recaps and drafts/).closest("section"));
  const fill = (side, label, text) => fireEvent.change(side.getByLabelText(label), { target: { value: text } });

  fill(speech, "Where it runs", "https://speech.example/v1");
  fill(speech, "Kind of server", "openai");
  fill(speech, "Model", "speech-model");
  fill(speech, "Key", "speech-key");
  await user.click(speech.getByRole("switch", { name: "Trim silence before transcribing" }));
  fill(speech, "Silence longer than", "1500");
  fill(speech, "Anything quieter than", "-50");
  fill(writing, "Where it runs", "https://writing.example/v1");
  fill(writing, "Kind of server", "anthropic");
  fill(writing, "Model", "writing-model");
  fill(writing, "Key", "writing-key");
  fill(writing, "How much it can read at once", "64000");
  await user.click(screen.getByRole("radio", { name: /Straight to prose/ }));
  await user.click(screen.getByRole("radio", { name: /1 pass/ }));
  await user.click(screen.getByRole("switch", { name: "Let campaigns bring their own" }));

  await user.click(speech.getByRole("button", { name: "Test it" }));
  await waitFor(() =>
    expect(usersApi.testWhisper).toHaveBeenCalledWith({
      endpoint_url: "https://speech.example/v1",
      provider: "openai",
      model: "speech-model",
      api_key: "speech-key",
    }),
  );
  await user.click(writing.getByRole("button", { name: "Test it" }));
  await waitFor(() =>
    expect(usersApi.testLlm).toHaveBeenCalledWith({
      endpoint_url: "https://writing.example/v1",
      provider: "anthropic",
      model: "writing-model",
      api_key: "writing-key",
    }),
  );
  await user.click(screen.getByRole("button", { name: "Save" }));
  await waitFor(() =>
    expect(usersApi.saveBotSettings).toHaveBeenCalledWith({
      whisper_endpoint_url: "https://speech.example/v1",
      asr_provider: "openai",
      asr_model: "speech-model",
      whisper_api_key: "speech-key",
      vad_trim_enabled: true,
      vad_min_silence_ms: 1500,
      vad_noise_floor_db: -50,
      llm_endpoint_url: "https://writing.example/v1",
      llm_provider: "anthropic",
      llm_model: "writing-model",
      llm_api_key: "writing-key",
      llm_context_tokens: 64000,
      allow_campaign_ai_overrides: false,
      ask_daily_limit: 20,
      summarisation_mode: "prose",
      lore_pipeline_mode: "single_pass",
    }),
  );
});

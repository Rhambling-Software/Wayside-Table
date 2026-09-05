/**
 * CampaignAiSettings — the three properties worth a test (#128).
 *
 * 1. It is invisible, and silent, when the instance has the feature off. Not
 *    "renders a disabled form" — a GM on such an instance has no decision to
 *    make here, and a request they would get a 403 for should not be sent.
 * 2. A key round-trips without ever being rendered. The whole point of
 *    `llm_api_key_set` is that there is nothing to prefill, so a regression
 *    that helpfully filled the field would be a leak that looks like a feature.
 * 3. Blank endpoints read back as "using instance default" per side, because
 *    "my own LLM, the instance's Whisper" is an ordinary configuration.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import CampaignAiSettings from "./CampaignAiSettings.jsx";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/campaigns.js", () => ({
  fetchCampaignAiSettings: vi.fn(),
  saveCampaignAiSettings: vi.fn(),
  clearCampaignAiSettings: vi.fn(),
  testCampaignLlm: vi.fn(),
  testCampaignAsr: vi.fn(),
}));

const SECRET = "sk-never-render-me";

function buildSettings(overrides = {}) {
  return {
    llm_endpoint_url: "",
    llm_api_key_set: false,
    llm_model: "",
    llm_provider: "",
    llm_provider_choices: ["anthropic", "llamacpp", "ollama", "openai"],
    llm_context_tokens: null,
    llm_using_instance_default: true,
    asr_endpoint_url: "",
    asr_api_key_set: false,
    asr_provider: "",
    asr_provider_choices: ["local_whisper", "openai"],
    asr_model: "",
    asr_using_instance_default: true,
    updated_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
  campaignsApi.fetchCampaignAiSettings.mockResolvedValue(buildSettings());
});

test("renders nothing, and asks for nothing, when the instance has it off", () => {
  const { container } = render(
    <CampaignAiSettings campaignId="c1" enabled={false} />,
  );

  expect(container).toBeEmptyDOMElement();
  expect(campaignsApi.fetchCampaignAiSettings).not.toHaveBeenCalled();
});

test("says which side is on the instance default, per side", async () => {
  campaignsApi.fetchCampaignAiSettings.mockResolvedValue(
    buildSettings({
      llm_endpoint_url: "https://llm.mine.example/v1",
      llm_using_instance_default: false,
      asr_using_instance_default: true,
    }),
  );

  render(<CampaignAiSettings campaignId="c1" enabled />);

  await waitFor(() =>
    expect(screen.getByText("Using instance default")).toBeInTheDocument(),
  );
  expect(screen.getByText(/This campaign’s own/)).toBeInTheDocument();
});

test("round-trips a key without ever putting it on screen", async () => {
  const user = userEvent.setup();
  campaignsApi.saveCampaignAiSettings.mockResolvedValue(
    buildSettings({
      llm_endpoint_url: "https://llm.mine.example/v1",
      llm_api_key_set: true,
      llm_using_instance_default: false,
    }),
  );

  render(<CampaignAiSettings campaignId="c1" enabled />);
  // Both sides label their field "Endpoint URL", so every lookup here is
  // pinned to one input by id — an ambiguous query would pass or fail
  // depending on which block happened to render first.
  await waitFor(() =>
    screen.getByLabelText("Endpoint URL", { selector: "#campaign-llm-endpoint" }),
  );

  await user.type(
    screen.getByLabelText("Endpoint URL", { selector: "#campaign-llm-endpoint" }),
    "https://llm.mine.example/v1",
  );
  await user.type(
    screen.getByLabelText(/API key/i, { selector: "#campaign-llm-key" }),
    SECRET,
  );
  await user.click(screen.getByRole("button", { name: /Save AI settings/i }));

  await waitFor(() =>
    expect(campaignsApi.saveCampaignAiSettings).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({
        llm_endpoint_url: "https://llm.mine.example/v1",
        llm_api_key: SECRET,
      }),
    ),
  );

  // The response carries no key, so the reloaded form must not have one — and
  // the field is emptied rather than left holding what was typed.
  await waitFor(() => expect(screen.getByText(/a key is set/i)).toBeInTheDocument());
  const keyField = screen.getByLabelText(/API key/i, {
    selector: "#campaign-llm-key",
  });
  expect(keyField).toHaveValue("");
  expect(document.body.textContent).not.toContain(SECRET);
});

test("an empty context window posts null rather than an empty string", async () => {
  const user = userEvent.setup();
  campaignsApi.saveCampaignAiSettings.mockResolvedValue(buildSettings());

  render(<CampaignAiSettings campaignId="c1" enabled />);
  await waitFor(() => screen.getByRole("button", { name: /Save AI settings/i }));

  await user.click(screen.getByRole("button", { name: /Save AI settings/i }));

  await waitFor(() =>
    expect(campaignsApi.saveCampaignAiSettings).toHaveBeenCalledWith(
      "c1",
      expect.objectContaining({ llm_context_tokens: null }),
    ),
  );
});

test("the Test buttons only appear for a side this campaign actually overrides", async () => {
  campaignsApi.fetchCampaignAiSettings.mockResolvedValue(
    buildSettings({
      llm_endpoint_url: "https://llm.mine.example/v1",
      llm_using_instance_default: false,
    }),
  );

  render(<CampaignAiSettings campaignId="c1" enabled />);

  await waitFor(() =>
    expect(
      screen.getByRole("button", { name: /Test LLM connection/i }),
    ).toBeInTheDocument(),
  );
  expect(
    screen.queryByRole("button", { name: /Test transcription connection/i }),
  ).not.toBeInTheDocument();
});

test("clearing everything reloads the defaults", async () => {
  const user = userEvent.setup();
  campaignsApi.fetchCampaignAiSettings.mockResolvedValue(
    buildSettings({
      llm_endpoint_url: "https://llm.mine.example/v1",
      llm_api_key_set: true,
      llm_using_instance_default: false,
    }),
  );
  campaignsApi.clearCampaignAiSettings.mockResolvedValue(undefined);

  render(<CampaignAiSettings campaignId="c1" enabled />);
  await waitFor(() =>
    screen.getByRole("button", { name: /Clear all and use instance defaults/i }),
  );

  campaignsApi.fetchCampaignAiSettings.mockResolvedValue(buildSettings());
  await user.click(
    screen.getByRole("button", { name: /Clear all and use instance defaults/i }),
  );

  await waitFor(() =>
    expect(campaignsApi.clearCampaignAiSettings).toHaveBeenCalledWith("c1"),
  );
  await waitFor(() =>
    expect(screen.getAllByText("Using instance default")).toHaveLength(2),
  );
});

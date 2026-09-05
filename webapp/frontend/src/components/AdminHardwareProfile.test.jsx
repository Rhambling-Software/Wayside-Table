import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import AdminHardwareProfile from "./AdminHardwareProfile.jsx";
import * as usersApi from "../api/users.js";

vi.mock("../api/users.js", () => ({
  fetchAiPreflight: vi.fn(),
  runAiPreflight: vi.fn(),
}));

/** A stored preflight in the shape the backend actually returns. */
function buildResult(overrides = {}) {
  return {
    ran_at: "2026-09-04T12:00:00Z",
    profile: "workstation",
    profile_label: "Workstation-class GPU",
    timeout_profile: "gpu",
    tokens_per_second: 49.7,
    asr: {
      configured: true,
      provider: "local_whisper",
      realtime_factor: 0.081,
      retained_fraction: 0.28,
      runs: 4,
      basis: "measured over the last 4 run(s)",
      health: { reachable: true, status_code: 200, elapsed_ms: 41.2, error: "" },
    },
    llm: {
      configured: true,
      provider: "llamacpp",
      model: "qwen3.5",
      context_tokens: 131072,
    },
    expected_session: {
      hours: 3.5,
      speakers: 5,
      asr_seconds: 1429,
      llm_seconds: 242,
      total_seconds: 1671,
      complete: true,
      llm_basis: "extrapolated from 49.7 tok/s and a representative session",
      asr_basis: "measured over the last 4 run(s)",
    },
    gaps: [],
    timeouts: { configured_profile: "auto", effective_profile: "gpu" },
    ...overrides,
  };
}

beforeEach(() => {
  vi.clearAllMocks();
});

// A fresh deployment has measured nothing. That is the normal first state of
// this panel, not an error, and rendering it as one would tell an operator
// their install is broken on the day they set it up.
test("a deployment that has never run a preflight is invited to, not errored", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue({ ran_at: null });

  render(<AdminHardwareProfile />);

  expect(await screen.findByText(/Nothing measured yet/i)).toBeInTheDocument();
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("a stored result shows the profile, the rate and the expected session time", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(buildResult());

  render(<AdminHardwareProfile />);

  expect(await screen.findByTestId("profile-label")).toHaveTextContent(
    "Workstation-class GPU",
  );
  expect(screen.getByText("49.7 tok/s")).toBeInTheDocument();
  expect(screen.getByText("0.081× real time")).toBeInTheDocument();
  // 1671 s — the number a GM plans an evening around, not raw seconds.
  expect(screen.getByText("27m 51s")).toBeInTheDocument();
  expect(screen.getByText(/as measured on/i)).toBeInTheDocument();
});

// The whole point of separating "measured" from "not measured": a fresh
// deployment has no session_usage rows, so there is no real-time factor to
// report and inventing one would be worse than an empty slot.
test("an unmeasured real-time factor reads as absent rather than as zero", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      asr: {
        configured: true,
        provider: "local_whisper",
        realtime_factor: null,
        retained_fraction: null,
        runs: 0,
        basis: "not yet measured",
        health: { reachable: true, status_code: 200, elapsed_ms: 12.0, error: "" },
      },
      expected_session: {
        hours: 3.5,
        speakers: 5,
        asr_seconds: null,
        llm_seconds: 242,
        total_seconds: 242,
        complete: false,
        llm_basis: "extrapolated from 49.7 tok/s and a representative session",
        asr_basis: "not yet measured",
      },
    }),
  );

  render(<AdminHardwareProfile />);

  await screen.findByTestId("profile-label");
  expect(screen.getAllByText(/not yet measured/i).length).toBeGreaterThan(0);
  expect(screen.getByText(/partial — one half is not yet measured/i)).toBeInTheDocument();
});

test("running the preflight replaces the displayed result", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue({ ran_at: null });
  usersApi.runAiPreflight.mockResolvedValue(buildResult());

  render(<AdminHardwareProfile />);
  await screen.findByText(/Nothing measured yet/i);

  await userEvent.click(screen.getByRole("button", { name: /run preflight/i }));

  await waitFor(() =>
    expect(screen.getByTestId("profile-label")).toHaveTextContent(
      "Workstation-class GPU",
    ),
  );
  expect(usersApi.runAiPreflight).toHaveBeenCalledTimes(1);
});

// A CPU-class measurement while the process is still on GPU timings is the one
// case the panel must not render silently: the HTTP timeouts follow the
// measurement but the Celery task limits are read at worker start, so the
// operator has to pin the profile and restart.
test("a CPU-class box still on GPU timings is told to pin QB_AI_PROFILE", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      profile: "cpu",
      profile_label: "CPU-class",
      timeout_profile: "cpu",
      tokens_per_second: 0.3,
      timeouts: { configured_profile: "auto", effective_profile: "gpu" },
    }),
  );

  render(<AdminHardwareProfile />);

  expect(await screen.findByTestId("pin-profile-hint")).toHaveTextContent(
    "QB_AI_PROFILE=cpu",
  );
});

// A probe that had to be re-run took twice as long and measured a model that
// thinks before it writes. Both are worth saying: otherwise the panel reports an
// unexplained wait and a rate that looks low for the hardware (#507).
test("a probe that needed a second, larger attempt says so", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      llm: {
        configured: true,
        provider: "ollama",
        model: "qwen3",
        probe: { ok: true, retried_with_reasoning_budget: true },
      },
    }),
  );

  render(<AdminHardwareProfile />);

  expect(await screen.findByTestId("reasoning-retry-note")).toHaveTextContent(
    /measured again with a larger one/i,
  );
});

test("an ordinary probe is not explained away", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      llm: {
        configured: true,
        provider: "llamacpp",
        model: "qwen3.5",
        probe: { ok: true, visible_text: true, retried_with_reasoning_budget: false },
      },
    }),
  );

  render(<AdminHardwareProfile />);

  await screen.findByTestId("profile-label");
  expect(screen.queryByTestId("reasoning-retry-note")).not.toBeInTheDocument();
  expect(screen.queryByTestId("no-answer-note")).not.toBeInTheDocument();
});

// The bundled llama.cpp stack thinks for as many tokens as it is given, so on a
// self-hosted deployment this is the *normal* successful probe — a real rate
// from a generation that never got as far as a sentence (#507). The panel has
// to say where the number came from, or an operator reads a full-price wait
// with no visible answer as a half-broken endpoint.
test("a rate measured without a finished answer is explained, not hidden", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      llm: {
        configured: true,
        provider: "llamacpp",
        model: "qwen3.5",
        probe: {
          ok: true,
          visible_text: false,
          tokens_per_second: 33.6,
          completion_tokens: 512,
          retried_with_reasoning_budget: false,
          error: "",
        },
      },
    }),
  );

  render(<AdminHardwareProfile />);

  expect(await screen.findByTestId("no-answer-note")).toHaveTextContent(
    /measured from the tokens it did produce/i,
  );
  // And the band is still shown: the measurement succeeded.
  expect(screen.getByTestId("profile-label")).toHaveTextContent(
    "Workstation-class GPU",
  );
});

// The reassurance is about a rate that exists. A probe that measured nothing at
// all must not be dressed up as one that measured something awkwardly.
test("a probe that measured nothing is not reassured about", async () => {
  usersApi.fetchAiPreflight.mockResolvedValue(
    buildResult({
      tokens_per_second: null,
      llm: {
        configured: true,
        provider: "llamacpp",
        model: "qwen3.5",
        probe: {
          ok: false,
          visible_text: false,
          tokens_per_second: null,
          error: "LLM hit its output token limit (max_tokens)",
        },
      },
    }),
  );

  render(<AdminHardwareProfile />);

  await screen.findByTestId("profile-label");
  expect(screen.queryByTestId("no-answer-note")).not.toBeInTheDocument();
  expect(screen.getByText("probe failed")).toBeInTheDocument();
});

test("a failed preflight surfaces the error instead of a blank panel", async () => {
  usersApi.fetchAiPreflight.mockRejectedValue(new Error("Admin only"));

  render(<AdminHardwareProfile />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Admin only");
});

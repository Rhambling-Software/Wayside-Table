/**
 * ADMIN-4 · AI usage & speed — the preflight (never measured, then measured)
 * and the usage report, ported from `AdminHardwareProfile`/`AdminAiUsage`
 * into the kit (#353, #357).
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import AdminUsage from "./AdminUsage.jsx";

const api = vi.hoisted(() => ({
  fetchAiPreflight: vi.fn(),
  runAiPreflight: vi.fn(),
  fetchAiUsage: vi.fn(),
}));
vi.mock("../../api/users.js", () => api);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

const MEASURED = {
  ran_at: "2026-09-18T00:00:00Z",
  profile: "gpu",
  profile_label: "GPU",
  tokens_per_second: 38,
  llm: { model: "qwen3.5-32b" },
  asr: { realtime_factor: 12, basis: "measured from the last recordings", health: { reachable: true, status_code: 200, elapsed_ms: 80 } },
  expected_session: { total_seconds: 2460, asr_seconds: 1080, llm_seconds: 1380, complete: true, hours: 3.5, speakers: 5 },
  gaps: [],
};

function renderPage() {
  render(
    <MemoryRouter>
      <AdminUsage />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  api.fetchAiUsage.mockResolvedValue({ sessions: [], campaigns: [], months: [], pricing_as_of: "2026-09-01", days: 30 });
});

describe("AdminUsage", () => {
  it("offers to measure when nothing has run yet", async () => {
    api.fetchAiPreflight.mockResolvedValue({ ran_at: null });
    renderPage();
    expect(await screen.findByText(/Not measured yet/)).toBeVisible();
    expect(screen.getByRole("button", { name: "Measure it" })).toBeVisible();
  });

  it("runs the preflight and shows the measured figures", async () => {
    api.fetchAiPreflight.mockResolvedValue({ ran_at: null });
    api.runAiPreflight.mockResolvedValue(MEASURED);
    const user = userEvent.setup();
    renderPage();

    await user.click(await screen.findByRole("button", { name: "Measure it" }));

    await waitFor(() => expect(screen.getByText("GPU")).toBeVisible());
    expect(screen.getByText(/38 tokens a second/)).toBeVisible();
    expect(screen.getByText(/12× faster than real time/)).toBeVisible();
    // D148.2: the drawing's "a 30-second clip" is false — the preflight never
    // benchmarks a fixed clip — so this shows whatever basis the server names.
    expect(screen.getByText(/measured from the last recordings/)).toBeVisible();
  });

  it("never says 60 minutes (#1687)", async () => {
    api.fetchAiPreflight.mockResolvedValue({ ...MEASURED, expected_session: { ...MEASURED.expected_session, total_seconds: 7190 } });
    renderPage();
    expect(await screen.findByText("about 1h 59m")).toBeVisible();
  });

  it("shows nothing has run in the usage window", async () => {
    api.fetchAiPreflight.mockResolvedValue(MEASURED);
    renderPage();
    expect(await screen.findByText(/Nothing has run in the last 30 days/)).toBeVisible();
  });

  it("shows the usage tables when there is something to show", async () => {
    api.fetchAiPreflight.mockResolvedValue(MEASURED);
    api.fetchAiUsage.mockResolvedValue({
      pricing_as_of: "2026-09-01",
      months: [{ month: "2026-09", sessions: 19, est_cost_usd: null, compute_seconds: 22320 }],
      campaigns: [
        {
          campaign_id: "c1",
          name: "The Amberwake Accord",
          sessions: 12,
          audio_hours_submitted: 41,
          vad_reduction_pct: 0,
          llm_prompt_tokens: 1900000,
          llm_completion_tokens: 88000,
          llm_cached_tokens: 1200000,
          est_cost_usd: null,
          compute_seconds: 16200,
        },
      ],
      sessions: [
        {
          id: "s1",
          session_title: "Session 13",
          campaign_name: "The Amberwake Accord",
          started_at: "2026-09-08T20:00:00Z",
          status: "succeeded",
          retry_count: 0,
          asr_seconds: 220,
          audio_seconds_submitted: 13200,
          vad_reduction_pct: 0,
          asr_model: "large-v3",
          llm_calls: 14,
          llm_prompt_tokens: 160000,
          llm_completion_tokens: 9000,
          llm_model: "qwen3.5-32b",
          est_cost_usd: null,
          compute_seconds: 2460,
        },
      ],
    });
    renderPage();
    expect(await screen.findByText("By month")).toBeVisible();
    expect(screen.getByText("By campaign")).toBeVisible();
    expect(screen.getByText("The latest runs")).toBeVisible();
    expect(screen.getAllByText("The Amberwake Accord").length).toBeGreaterThan(0);
    // A table that scrolls sideways on a phone is reachable from the keyboard
    // and named (#367, scrollable-region-focusable).
    for (const name of ["Usage by month", "Usage by campaign", "The latest runs"]) {
      const region = screen.getByRole("region", { name });
      expect(region).toHaveClass("tscroll");
      expect(region).toHaveAttribute("tabindex", "0");
    }
  });

  it("names an AI feature that isn't a recording (#1143)", async () => {
    api.fetchAiPreflight.mockResolvedValue(MEASURED);
    api.fetchAiUsage.mockResolvedValue({
      months: [],
      campaigns: [],
      sessions: [
        {
          id: "u2",
          session_id: null,
          purpose: "wiki.draft",
          feature: "A wiki draft",
          campaign_name: "The Amberwake Accord",
          started_at: "2026-12-27T20:00:00Z",
          status: "succeeded",
          retry_count: 0,
          asr_seconds: 0,
          audio_seconds_submitted: 0,
          vad_reduction_pct: 0,
          llm_calls: 1,
          llm_prompt_tokens: 300,
          llm_completion_tokens: 60,
          llm_model: "qwen3.5-32b",
          est_cost_usd: null,
          compute_seconds: 12,
        },
      ],
    });
    renderPage();
    const row = (await screen.findByText("A wiki draft")).closest("tr");
    expect(row).toHaveTextContent("—");
    expect(row).not.toHaveTextContent("h in");
    expect(screen.queryByText("Untitled session")).toBeNull();
  });

  it("marks a test run as a test rather than an untitled session (D227)", async () => {
    api.fetchAiPreflight.mockResolvedValue(MEASURED);
    api.fetchAiUsage.mockResolvedValue({
      pricing_as_of: "2026-09-01",
      months: [],
      campaigns: [],
      sessions: [
        {
          id: "u1",
          session_id: null,
          purpose: "test",
          recording_test_id: "rt1",
          session_title: null,
          campaign_name: "The Amberwake Accord",
          started_at: "2026-09-08T20:00:00Z",
          status: "succeeded",
          retry_count: 0,
          asr_seconds: 12,
          audio_seconds_submitted: 30,
          vad_reduction_pct: 0,
          asr_model: "large-v3",
          llm_calls: 1,
          llm_prompt_tokens: 300,
          llm_completion_tokens: 60,
          llm_model: "qwen3.5-32b",
          est_cost_usd: null,
          compute_seconds: 15,
        },
      ],
    });
    renderPage();
    expect(await screen.findByText("Test the bot")).toBeVisible();
    expect(screen.queryByText("Untitled session")).not.toBeInTheDocument();
  });
});

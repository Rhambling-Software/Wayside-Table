import { render, screen } from "@testing-library/react";
import AdminAiUsage from "./AdminAiUsage.jsx";
import * as usersApi from "../api/users.js";

vi.mock("../api/users.js", () => ({
  fetchAiUsage: vi.fn(),
}));

function buildSession(overrides = {}) {
  return {
    id: "u1",
    session_id: "s1",
    session_title: "The Crypt of Ashes",
    campaign_id: "c1",
    campaign_name: "Ashfall",
    started_at: "2026-09-01T18:00:00Z",
    status: "succeeded",
    retry_count: 0,
    wall_clock_seconds: 900,
    audio_seconds_submitted: 18000,
    audio_seconds_transcribed: 5040,
    vad_reduction_pct: 72,
    asr_provider: "local_whisper",
    asr_seconds: 600,
    llm_provider: "anthropic",
    llm_model: "claude-haiku-4-5",
    llm_calls: 5,
    llm_prompt_tokens: 100000,
    llm_completion_tokens: 10000,
    llm_cached_tokens: 25000,
    llm_seconds: 120,
    asr_cost_usd: null,
    llm_cost_usd: 0.15,
    est_cost_usd: 0.15,
    cost_is_estimate: true,
    pricing_as_of: "2026-05-01",
    compute_seconds: 720,
    self_hosted: false,
    ...overrides,
  };
}

function buildReport(overrides = {}) {
  return {
    days: 30,
    pricing_as_of: "2026-05-01",
    sessions: [buildSession()],
    campaigns: [
      {
        campaign_id: "c1",
        name: "Ashfall",
        sessions: 1,
        audio_hours_submitted: 5,
        audio_hours_transcribed: 1.4,
        vad_reduction_pct: 72,
        llm_prompt_tokens: 100000,
        llm_completion_tokens: 10000,
        llm_cached_tokens: 25000,
        est_cost_usd: 0.15,
        compute_seconds: 720,
      },
    ],
    months: [
      { month: "2026-09", sessions: 1, est_cost_usd: 0.15, compute_seconds: 720 },
    ],
    ...overrides,
  };
}

describe("AdminAiUsage", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders the campaign rollup, the monthly line and recent runs", async () => {
    usersApi.fetchAiUsage.mockResolvedValue(buildReport());

    render(<AdminAiUsage />);

    expect(await screen.findByTestId("ai-usage-campaigns")).toBeInTheDocument();
    expect(screen.getByTestId("ai-usage-months")).toBeInTheDocument();
    expect(screen.getByTestId("ai-usage-sessions")).toBeInTheDocument();
    expect(screen.getByText("September 2026")).toBeInTheDocument();
    expect(screen.getByText("The Crypt of Ashes")).toBeInTheDocument();
    // The VAD saving is the figure the whole cost projection turns on.
    expect(screen.getAllByText("72%").length).toBeGreaterThan(0);
  });

  it("marks every dollar figure as an estimate", async () => {
    usersApi.fetchAiUsage.mockResolvedValue(buildReport());

    render(<AdminAiUsage />);

    // One per money cell: the month, the campaign and the session.
    const badges = await screen.findAllByText("est.");
    expect(badges).toHaveLength(3);
    expect(screen.getAllByText("$0.150").length).toBeGreaterThan(0);
    expect(
      screen.getByText(/estimates/i),
    ).toBeInTheDocument();
  });

  it("shows compute time instead of dollars for a self-hosted run", async () => {
    usersApi.fetchAiUsage.mockResolvedValue(
      buildReport({
        sessions: [
          buildSession({
            llm_provider: "llamacpp",
            llm_model: "qwen3-30b",
            llm_cost_usd: null,
            est_cost_usd: null,
            self_hosted: true,
          }),
        ],
        campaigns: [
          {
            campaign_id: "c1",
            name: "Ashfall",
            sessions: 1,
            audio_hours_submitted: 5,
            audio_hours_transcribed: 1.4,
            vad_reduction_pct: 72,
            llm_prompt_tokens: 100000,
            llm_completion_tokens: 10000,
            llm_cached_tokens: 25000,
            est_cost_usd: null,
            compute_seconds: 720,
          },
        ],
        months: [
          { month: "2026-09", sessions: 1, est_cost_usd: null, compute_seconds: 720 },
        ],
      }),
    );

    render(<AdminAiUsage />);

    // "$0.00" would read as "this is free"; it is not, it is unpriced.
    expect(await screen.findAllByText("12m 0s compute")).toHaveLength(3);
    expect(screen.queryByText("est.")).not.toBeInTheDocument();
    expect(screen.queryByText(/\$0\.00/)).not.toBeInTheDocument();
  });

  it("names the transcription model when the row records one (#508)", async () => {
    usersApi.fetchAiUsage.mockResolvedValue(
      buildReport({
        sessions: [buildSession({ asr_model: "large-v3-turbo" })],
      }),
    );

    render(<AdminAiUsage />);

    const table = await screen.findByTestId("ai-usage-sessions");
    expect(table).toHaveTextContent("large-v3-turbo");
  });

  it("shows no transcription model on a run that could not name one", async () => {
    // Unknown, not blank: the bundled server reports its model from /health
    // and an endpoint that never answered has told us nothing. A dangling
    // separator would read as "no model", which is a different claim.
    usersApi.fetchAiUsage.mockResolvedValue(buildReport());

    render(<AdminAiUsage />);

    const table = await screen.findByTestId("ai-usage-sessions");
    expect(table.textContent).not.toMatch(/72% trimmed ·/);
  });

  it("says so rather than rendering an empty table when nothing has run", async () => {
    usersApi.fetchAiUsage.mockResolvedValue(
      buildReport({ sessions: [], campaigns: [], months: [] }),
    );

    render(<AdminAiUsage />);

    expect(
      await screen.findByText(/Nothing has been processed in this window yet/i),
    ).toBeInTheDocument();
  });

  it("surfaces a read failure instead of showing an empty panel", async () => {
    usersApi.fetchAiUsage.mockRejectedValue(new Error("boom"));

    render(<AdminAiUsage />);

    expect(await screen.findByText(/Could not read usage — boom/)).toBeInTheDocument();
  });
});

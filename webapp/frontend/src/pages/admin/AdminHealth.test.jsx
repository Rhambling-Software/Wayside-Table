/**
 * ADMIN-14 · Instance health — the queue's own free/busy/stuck verdict
 * (API-010, #859) and which secrets this server can read (API-011, #428/#430).
 */

import { act, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import AdminHealth from "./AdminHealth.jsx";

const api = vi.hoisted(() => ({
  fetchAiQueue: vi.fn(),
  fetchSecretsHealth: vi.fn(),
}));
vi.mock("../../api/users.js", () => api);
const admin = vi.hoisted(() => ({ fetchServerLoad: vi.fn(), fetchWorkers: vi.fn() }));
vi.mock("../../api/admin.js", () => admin);
vi.mock("../../hooks/useAuth.jsx", () => ({
  useAuth: () => ({ user: { id: "admin-1", is_admin: true } }),
}));

function renderPage() {
  render(
    <MemoryRouter>
      <AdminHealth />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  admin.fetchServerLoad.mockResolvedValue({ alert_at_percent: 0, rows: [] });
  admin.fetchWorkers.mockResolvedValue({ everyday: true, recordings: true });
  api.fetchSecretsHealth.mockResolvedValue({
    encrypted: ["whisper_config", "llm_config", "bot_api_key"],
    plaintext: [],
    undecryptable: [],
    needs_attention: false,
  });
});

describe("background work (#1877)", () => {
  beforeEach(() => api.fetchAiQueue.mockResolvedValue([]));

  it("says both are running", async () => {
    renderPage();
    expect(await screen.findAllByText("Running")).toHaveLength(2);
    expect(screen.queryByText(/docker compose up/)).toBeNull();
  });

  it("says which one isn't, and how to start it", async () => {
    admin.fetchWorkers.mockResolvedValue({ everyday: true, recordings: false });
    renderPage();
    expect(await screen.findByText("Not running")).toHaveClass("bad");
    expect(screen.getByText("docker compose up -d recordings")).toBeInTheDocument();
  });

  it("claims nothing when it couldn't be checked", async () => {
    admin.fetchWorkers.mockResolvedValue({ everyday: null, recordings: null });
    renderPage();
    expect(await screen.findByText("Wayside Table couldn’t check this")).toBeInTheDocument();
    expect(screen.queryByText("Not running")).toBeNull();
  });
});

describe("how full the server is (#1152)", () => {
  const GB = 1024 ** 3;
  const rows = [
    { resource: "disk", percent: 72, used: 180 * GB, total: 250 * GB },
    { resource: "games", percent: 20, used: 2, total: 10 },
    { resource: "waiting", percent: 0, used: 0, total: 60 },
    { resource: "something-newer", percent: 5, used: 1, total: 20 },
  ];
  beforeEach(() => api.fetchAiQueue.mockResolvedValue([]));

  it("lists each part, and marks what administrators are told about", async () => {
    admin.fetchServerLoad.mockResolvedValue({ alert_at_percent: 70, rows });
    renderPage();
    expect(await screen.findByText("180 of 250 GB")).toBeInTheDocument();
    expect(screen.getByText("72%")).toHaveClass("bad");
    expect(screen.getByText("20%")).not.toHaveClass("bad");
    expect(screen.getByText("Nothing is waiting")).toBeInTheDocument();
    expect(screen.queryByText("5%")).toBeNull();
    expect(screen.getByText(/tells every administrator when one of these reaches 70%/)).toBeInTheDocument();
  });

  it("says how to be told when nobody is", async () => {
    admin.fetchServerLoad.mockResolvedValue({ alert_at_percent: 0, rows });
    renderPage();
    expect(await screen.findByText(/ALERT_AT_PERCENT/)).toBeInTheDocument();
    expect(screen.getByText("72%")).not.toHaveClass("bad");
  });
});

describe("AdminHealth", () => {
  it("says nothing has run when the queue is empty", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText(/Nothing has run against any provider yet/)).toBeVisible();
  });

  it("tells busy from stuck", async () => {
    api.fetchAiQueue.mockResolvedValue([
      {
        kind: "asr",
        provider: "local_whisper",
        host: "10.3.0.28",
        limit: 1,
        in_use: 1,
        waiting: 3,
        estimated_wait_seconds: 0,
        last_finished_at: new Date(Date.now() - 40 * 60_000).toISOString(),
        verdict: "stuck",
      },
      {
        kind: "llm",
        provider: "llama_cpp",
        host: "10.3.0.28",
        limit: 2,
        in_use: 0,
        waiting: 0,
        estimated_wait_seconds: 0,
        last_finished_at: null,
        verdict: "free",
      },
    ]);
    renderPage();
    expect(await screen.findByText(/This looks stuck, not busy/)).toBeVisible();
    expect(screen.getByText("Free")).toBeVisible();
    // Reachable and named for the keyboard when it scrolls sideways (#367).
    const region = screen.getByRole("region", { name: "Provider health by model" });
    expect(region).toHaveClass("tscroll");
    expect(region).toHaveAttribute("tabindex", "0");
  });

  it("lists the readable secrets", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText("The transcriber’s key")).toBeVisible();
    expect(screen.getByText("The summarizer’s key")).toBeVisible();
    expect(screen.getByText("The bot’s key for Wayside Table")).toBeVisible();
  });

  it("warns when a secret cannot be read", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    api.fetchSecretsHealth.mockResolvedValue({
      encrypted: ["whisper_config", "llm_config", "bot_api_key"],
      plaintext: [],
      undecryptable: ["smtp_config"],
      needs_attention: true,
    });
    renderPage();
    expect(await screen.findByText("The mail server’s password")).toBeVisible();
    expect(screen.getByText(": can’t be read")).toBeVisible();
    expect(screen.getByText(/1 or more saved secrets can’t be read/)).toBeVisible();
  });

  // #879 item 2: campaigns' own keys join the secrets list, real rather than
  // always absent.
  it("shows campaigns' own keys as readable, with the count", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    api.fetchSecretsHealth.mockResolvedValue({
      encrypted: ["whisper_config", "llm_config", "bot_api_key"],
      plaintext: [],
      undecryptable: [],
      needs_attention: false,
      campaign_keys_total: 3,
      campaign_keys_undecryptable: 0,
    });
    renderPage();
    expect(await screen.findByText("Campaigns’ own keys (3)")).toBeVisible();
    expect(screen.queryByText(": can’t be read")).not.toBeInTheDocument();
  });

  it("warns when a campaign's own key cannot be read, even with every instance secret fine", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    api.fetchSecretsHealth.mockResolvedValue({
      encrypted: ["whisper_config", "llm_config", "bot_api_key"],
      plaintext: [],
      undecryptable: [],
      needs_attention: true,
      campaign_keys_total: 2,
      campaign_keys_undecryptable: 1,
    });
    renderPage();
    const row = await screen.findByText("Campaigns’ own keys (2)");
    expect(row.closest("li")).toHaveTextContent("can’t be read");
    expect(
      screen.getByText(/1 campaign key in each campaign’s own AI settings/),
    ).toBeVisible();
  });

  it("says nothing about campaign keys when no campaign has brought its own", async () => {
    api.fetchAiQueue.mockResolvedValue([]);
    renderPage();
    await screen.findByText("The bot’s key for Wayside Table");
    expect(screen.queryByText(/Campaigns’ own keys/)).not.toBeInTheDocument();
  });
});

it("keeps the last reading while the next one is on its way (#1681)", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  try {
    const row = { kind: "llm", provider: "ollama", host: "ai:1", in_use: 0, limit: 1, waiting: 0, verdict: "free" };
    api.fetchAiQueue.mockResolvedValueOnce([row]).mockReturnValue(new Promise(() => {}));
    renderPage();
    expect(await screen.findByRole("region", { name: "Provider health by model" })).toBeVisible();

    const reads = api.fetchAiQueue.mock.calls.length;
    await act(() => vi.advanceTimersByTimeAsync(31_000));
    expect(api.fetchAiQueue.mock.calls.length).toBeGreaterThan(reads);
    expect(screen.getByRole("region", { name: "Provider health by model" })).toBeVisible();
  } finally {
    vi.useRealTimers();
  }
});

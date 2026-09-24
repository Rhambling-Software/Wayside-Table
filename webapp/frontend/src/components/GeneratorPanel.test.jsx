import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import GeneratorPanel from "./GeneratorPanel.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  fetchWorkbenchHistory: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  drawWorkbenchItem: vi.fn(),
  triggerWorkbenchPrefetch: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
}));

// Minimal fixture configs — deliberately smaller than the real
// WORKBENCH_TOOL_CONFIGS entries (see workbenchTools.jsx), just enough to
// exercise each part of the schema documented at the top of GeneratorPanel.jsx.

const SYNC_CONFIG = {
  toolId: "sync_tool",
  title: "Sync Tool",
  description: "A sync mode test tool.",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "sync",
  inputs: [{ name: "subject", label: "Subject", control: "text", default: "" }],
  validate: (values) => (!values.subject?.trim() ? "Enter a subject." : null),
  buildParams: (values) => ({ subject: values.subject.trim() }),
  renderResult: (output) => <p>{output.text}</p>,
};

const ASYNC_CONFIG = {
  toolId: "async_tool",
  title: "Async Tool",
  generateLabel: "Generate",
  busyLabel: "Generating…",
  mode: "async",
  inputs: [],
  buildParams: () => ({}),
  renderResult: (output) => <p>{output.text}</p>,
};

const DRAW_CONFIG = {
  toolId: "draw_tool",
  title: "Draw Tool",
  generateLabel: (result) => (result ? "Draw another" : "Draw"),
  busyLabel: "Drawing…",
  mode: "draw",
  inputs: [],
  emptyDrawMessage: "Nothing to draw.",
  renderResult: (output) => <p>{output.name}</p>,
};

const EMPTY_STATE_CONFIG = {
  toolId: "empty_tool",
  title: "Empty Tool",
  mode: "sync",
  inputs: [],
  emptyState: () => "Nothing to show.",
  buildParams: () => ({}),
  renderResult: () => null,
};

const NUMBER_CONFIG = {
  toolId: "number_tool",
  title: "Number Tool",
  generateLabel: "Generate",
  mode: "sync",
  inputs: [{ name: "count", label: "Count", control: "number", default: 5, min: 1, max: 12 }],
  buildParams: (values) => ({ count: values.count }),
  renderResult: (output) => <p>{output.text}</p>,
};

const SESSION_SELECT_CONFIG = {
  toolId: "session_tool",
  title: "Session Tool",
  generateLabel: "Generate",
  mode: "sync",
  inputs: [
    {
      name: "session_id",
      label: "Session",
      control: "sessionSelect",
      autoSelectFirst: true,
      optionLabel: (s) => s.title,
    },
  ],
  buildParams: (values) => ({ session_id: values.session_id }),
  restore: {
    toValues: (p, ctx) =>
      (ctx.sessions || []).some((s) => s.id === p.session_id)
        ? { session_id: p.session_id }
        : null,
    matches: (p, values) => p.session_id === values.session_id,
  },
  renderResult: (output) => <p>{output.text}</p>,
};

describe("GeneratorPanel", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    vi.clearAllMocks();
    workbenchApi.triggerWorkbenchPrefetch.mockResolvedValue({});
    // No stored runs unless a test says so — the on-mount restore (#304) reads
    // this for every config that declares `restore.matches`.
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([]);
    // None of this file's fixture configs set needsLoreEntries, but
    // GeneratorPanel imports fetchLoreEntries unconditionally — default it so
    // an accidental call never rejects.
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  it("renders the title, description, and configured inputs", () => {
    render(<MemoryRouter><GeneratorPanel config={SYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    expect(screen.getByText("Sync Tool")).toBeInTheDocument();
    expect(screen.getByText("A sync mode test tool.")).toBeInTheDocument();
    expect(screen.getByLabelText("Subject")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Generate" })).toBeInTheDocument();
  });

  it("SYNC mode: generate calls generateWorkbenchTool with buildParams and renders renderResult", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "ready",
      output: { text: "Hello world" },
    });
    render(<MemoryRouter><GeneratorPanel config={SYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.type(screen.getByLabelText("Subject"), "hi there");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "sync_tool", {
        subject: "hi there",
      }),
    );
    expect(await screen.findByText("Hello world")).toBeInTheDocument();
  });

  it("SYNC mode: a failed run surfaces run.error", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({
      status: "failed",
      error: "LLM offline",
      output: null,
    });
    render(<MemoryRouter><GeneratorPanel config={SYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.type(screen.getByLabelText("Subject"), "hi");
    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });

  it("validate() blocks generation with its message and makes no API call", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    render(<MemoryRouter><GeneratorPanel config={SYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByText("Enter a subject.")).toBeInTheDocument();
    expect(workbenchApi.generateWorkbenchTool).not.toHaveBeenCalled();
  });

  it("ASYNC mode: a pending run polls fetchWorkbenchResult until ready", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult
      .mockResolvedValueOnce({ id: "r1", status: "pending" })
      .mockResolvedValueOnce({ id: "r1", status: "ready", output: { text: "Async done" } });
    render(<MemoryRouter><GeneratorPanel config={ASYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "async_tool", {}),
    );
    expect(screen.getByRole("button", { name: "Generating…" })).toBeInTheDocument();

    // First poll (1500ms interval) — still pending, so it schedules another.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await waitFor(() => expect(workbenchApi.fetchWorkbenchResult).toHaveBeenCalledTimes(1));

    // Second poll — ready.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await waitFor(() => expect(workbenchApi.fetchWorkbenchResult).toHaveBeenCalledTimes(2));

    expect(await screen.findByText("Async done")).toBeInTheDocument();
  });

  it("DRAW mode: drawWorkbenchItem renders the item and triggerWorkbenchPrefetch fires on mount", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.drawWorkbenchItem.mockResolvedValue({ item: { name: "Drawn Thing" } });
    render(<MemoryRouter><GeneratorPanel config={DRAW_CONFIG} campaignId="c1" /></MemoryRouter>);

    await waitFor(() =>
      expect(workbenchApi.triggerWorkbenchPrefetch).toHaveBeenCalledWith("c1", "draw_tool"),
    );

    await user.click(screen.getByRole("button", { name: "Draw" }));

    await waitFor(() =>
      expect(workbenchApi.drawWorkbenchItem).toHaveBeenCalledWith("c1", "draw_tool"),
    );
    expect(await screen.findByText("Drawn Thing")).toBeInTheDocument();
  });

  it("emptyState swaps the whole body for a message", () => {
    render(<MemoryRouter><GeneratorPanel config={EMPTY_STATE_CONFIG} campaignId="c1" /></MemoryRouter>);

    expect(screen.getByText("Empty Tool")).toBeInTheDocument();
    expect(screen.getByText("Nothing to show.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Generate" })).not.toBeInTheDocument();
  });

  // ── sessionSelect ordering (#302) ──────────────────────────────────────────
  //
  // The API lists sessions newest-*created* first, and a recurring series
  // materialises its occurrences in date order — so the raw first element is
  // the occurrence months away, which is what these pickers used to default to.

  const SERIES_IN_API_ORDER = [
    { id: "week3", title: "Week 3", status: "confirmed", confirmed_time: "2026-10-01T18:00:00Z" },
    { id: "week2", title: "Week 2", status: "confirmed", confirmed_time: "2026-09-24T18:00:00Z" },
    { id: "week1", title: "Week 1", status: "confirmed", confirmed_time: "2026-09-17T18:00:00Z" },
  ];

  it("sessionSelect lists options soonest-first, not in API order", () => {
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={SESSION_SELECT_CONFIG}
          campaignId="c1"
          sessions={SERIES_IN_API_ORDER}
        />
      </MemoryRouter>,
    );

    const options = screen.getAllByRole("option").map((o) => o.textContent);
    expect(options).toEqual(["Week 1", "Week 2", "Week 3"]);
  });

  it("autoSelectFirst picks the soonest session, not the furthest out", () => {
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={SESSION_SELECT_CONFIG}
          campaignId="c1"
          sessions={SERIES_IN_API_ORDER}
        />
      </MemoryRouter>,
    );

    expect(screen.getByLabelText("Session")).toHaveValue("week1");
  });

  it("autoSelectFirst prefers an in-progress session over the soonest upcoming one", () => {
    // Same rule as AddToShelf: the session actually being played wins.
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={SESSION_SELECT_CONFIG}
          campaignId="c1"
          sessions={[
            ...SERIES_IN_API_ORDER,
            {
              id: "tonight",
              title: "Tonight",
              status: "in_progress",
              confirmed_time: "2026-11-01T18:00:00Z",
            },
          ]}
        />
      </MemoryRouter>,
    );

    expect(screen.getByLabelText("Session")).toHaveValue("tonight");
  });

  // ── restoring a run (#304) ─────────────────────────────────────────────────

  const SESSIONS = [
    { id: "s1", title: "Tuesday", status: "confirmed", confirmed_time: "2026-09-10T18:00:00Z" },
    { id: "s2", title: "Next month", status: "confirmed", confirmed_time: "2026-10-10T18:00:00Z" },
  ];

  it("initialRun seeds both the inputs and the result sheet", async () => {
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={SESSION_SELECT_CONFIG}
          campaignId="c1"
          sessions={SESSIONS}
          initialRun={{
            id: "r9",
            params: { session_id: "s2" },
            output: { text: "The restored sheet" },
          }}
        />
      </MemoryRouter>,
    );

    // Not the default (s1 is soonest) — the run's own session.
    expect(screen.getByLabelText("Session")).toHaveValue("s2");
    expect(screen.getByText("The restored sheet")).toBeInTheDocument();
    // A restored run must not be re-fetched from history on top of itself.
    expect(workbenchApi.fetchWorkbenchHistory).not.toHaveBeenCalled();
  });

  it("does not restore a run whose target no longer exists", () => {
    // `toValues` returning null is the tool saying "I cannot show this
    // faithfully" — better an empty panel than a sheet pointed somewhere else.
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={SESSION_SELECT_CONFIG}
          campaignId="c1"
          sessions={SESSIONS}
          initialRun={{
            id: "r9",
            params: { session_id: "deleted" },
            output: { text: "The restored sheet" },
          }}
        />
      </MemoryRouter>,
    );

    expect(screen.queryByText("The restored sheet")).not.toBeInTheDocument();
    expect(screen.getByLabelText("Session")).toHaveValue("s1");
  });

  it("brings back the last run on mount when it is for the selected session", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      { id: "r1", status: "ready", params: { session_id: "s1" }, output: { text: "Tuesday's sheet" } },
    ]);

    render(
      <MemoryRouter>
        <GeneratorPanel config={SESSION_SELECT_CONFIG} campaignId="c1" sessions={SESSIONS} />
      </MemoryRouter>,
    );

    expect(await screen.findByText("Tuesday's sheet")).toBeInTheDocument();
    expect(workbenchApi.fetchWorkbenchHistory).toHaveBeenCalledWith("c1", {
      tool_id: "session_tool",
    });
  });

  it("shows nothing rather than the last run when it was for a different session", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      {
        id: "r1",
        status: "ready",
        params: { session_id: "s2" },
        output: { text: "Next month's sheet" },
      },
    ]);

    render(
      <MemoryRouter>
        <GeneratorPanel config={SESSION_SELECT_CONFIG} campaignId="c1" sessions={SESSIONS} />
      </MemoryRouter>,
    );

    await waitFor(() => expect(workbenchApi.fetchWorkbenchHistory).toHaveBeenCalled());
    expect(screen.queryByText("Next month's sheet")).not.toBeInTheDocument();
  });

  it("skips a stored run that never produced output", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      { id: "r2", status: "failed", params: { session_id: "s1" }, output: null, error: "boom" },
      { id: "r1", status: "ready", params: { session_id: "s1" }, output: { text: "The good one" } },
    ]);

    render(
      <MemoryRouter>
        <GeneratorPanel config={SESSION_SELECT_CONFIG} campaignId="c1" sessions={SESSIONS} />
      </MemoryRouter>,
    );

    expect(await screen.findByText("The good one")).toBeInTheDocument();
  });

  it("a tool that declares no restore never asks history for one", async () => {
    render(<MemoryRouter><GeneratorPanel config={SYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await waitFor(() => expect(screen.getByText("Sync Tool")).toBeInTheDocument());
    expect(workbenchApi.fetchWorkbenchHistory).not.toHaveBeenCalled();
  });

  // ── elapsed time while generating (#381) ──────────────────────────────────

  it("shows a clock and the tool's typical duration while it is generating", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({ id: "r1", status: "pending" });
    render(
      <MemoryRouter>
        <GeneratorPanel
          config={{ ...ASYNC_CONFIG, busyHint: "usually under a minute" }}
          campaignId="c1"
        />
      </MemoryRouter>,
    );

    expect(screen.queryByTestId("elapsed-timer")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    const timer = await screen.findByTestId("elapsed-timer");
    expect(timer).toHaveTextContent("usually under a minute");

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000);
    });
    // At least four seconds, not exactly four. This file's clock is faked with
    // `shouldAdvanceTime`, so it also moves with real time: the wait for the
    // timer above is real time spent after the clock started, and on a loaded
    // runner a second of it makes the honest reading "Elapsed 5s". The clock
    // having counted the four seconds it was given is the behaviour; the
    // exact count on top of the runner's own delay is not.
    expect(screen.getByTestId("elapsed-timer")).toHaveTextContent(/Elapsed [4-9]s/);
  });

  it("falls back to a generic duration hint for a tool that declares none", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({ id: "r1", status: "pending" });
    render(<MemoryRouter><GeneratorPanel config={ASYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "Generate" }));

    expect(await screen.findByTestId("elapsed-timer")).toHaveTextContent(
      "usually a few seconds",
    );
  });

  it("names Generation History, not a 'history rail', when a run overruns", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({ id: "r1", status: "pending" });
    render(<MemoryRouter><GeneratorPanel config={ASYNC_CONFIG} campaignId="c1" /></MemoryRouter>);

    await user.click(screen.getByRole("button", { name: "Generate" }));

    // 40 polls at 1.5s before the panel gives up.
    for (let i = 0; i < 41; i += 1) {
      await act(async () => {
        await vi.advanceTimersByTimeAsync(1600);
      });
    }

    // "the history rail" is not a thing on this page; the panel beside it is
    // headed "Generation History" (#381).
    expect(
      await screen.findByText(/check Generation History shortly/),
    ).toBeInTheDocument();
  });

  it("the number field clamps a NaN input back to the field's default", () => {
    render(<MemoryRouter><GeneratorPanel config={NUMBER_CONFIG} campaignId="c1" /></MemoryRouter>);
    const input = screen.getByLabelText("Count");
    expect(input).toHaveValue(5);

    // jsdom (unlike a real browser) does not sanitize <input type="number">
    // values at the DOM level, so this actually reaches the field's onChange
    // with a non-numeric string, exercising the Number.isNaN(...) ? default : n
    // clamp in GeneratorPanel's <Field> number handler. Flagging this as the
    // one interaction in this file worth double-checking on CI, since it
    // depends on that jsdom behavior rather than a real browser's.
    fireEvent.change(input, { target: { value: "abc" } });

    expect(input).toHaveValue(5);
  });
});

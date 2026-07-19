import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import SessionPrepGenerator, { formatPrepSheet } from "./SessionPrepGenerator.jsx";
import * as workbenchApi from "../api/workbench.js";
import * as campaignsApi from "../api/campaigns.js";
import * as planningApi from "../api/planning.js";

vi.mock("../api/workbench.js", () => ({
  generateWorkbenchTool: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
}));

vi.mock("../api/campaigns.js", () => ({
  fetchLoreEntries: vi.fn(),
}));

vi.mock("../api/planning.js", () => ({
  updateBeatNotes: vi.fn(),
}));

const SESSIONS = [
  { id: "s1", title: "The Salt Marsh Job", status: "confirmed", beat_notes: "" },
  { id: "s2", title: "Into the Vault", status: "proposed", beat_notes: null },
  { id: "s3", title: "Wrapped Up", status: "completed", beat_notes: "" },
];

const OUTPUT = {
  strong_start: "The party wakes chained in a flooding cellar.",
  scenes: ["Escape the cellar", "Confront the smuggler"],
  secrets_and_clues: ["The smuggler works for the mayor."],
  npcs: [
    { name: "Saltmarsh", note: "A wary dockhand who knows the tunnels." },
    { name: "Unknown Stranger", note: "Watches from the shadows." },
  ],
  loose_ends: ["Who hired the smuggler?"],
};

const READY_RESULT = {
  id: "r1",
  tool_id: "session_prep",
  status: "ready",
  error: null,
  output: OUTPUT,
};

function renderPanel(sessions = SESSIONS) {
  return render(
    <MemoryRouter>
      <SessionPrepGenerator campaignId="c1" sessions={sessions} />
    </MemoryRouter>,
  );
}

describe("SessionPrepGenerator", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // `shouldAdvanceTime` lets real wall-clock time tick the fake clock, so
    // @testing-library's internal `findBy*`/`waitFor` polling (its own
    // setTimeout/setInterval) keeps working without us manually driving it —
    // while `vi.advanceTimersByTimeAsync` below still lets us jump the clock
    // forward on demand to fire the component's own poll timer.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    campaignsApi.fetchLoreEntries.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.runOnlyPendingTimers();
    vi.useRealTimers();
  });

  it("renders the session picker limited to upcoming sessions", async () => {
    renderPanel();
    const select = await screen.findByLabelText("Session");
    expect(select).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "The Salt Marsh Job" })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: "Into the Vault" })).toBeInTheDocument();
    expect(screen.queryByRole("option", { name: "Wrapped Up" })).not.toBeInTheDocument();
  });

  it("shows a gentle message when there are no upcoming sessions", async () => {
    renderPanel([SESSIONS[2]]);
    expect(await screen.findByText("No upcoming sessions to prep.")).toBeInTheDocument();
    expect(screen.queryByLabelText("Session")).not.toBeInTheDocument();
  });

  it("generates, polls, and renders the prep sheet", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue(READY_RESULT);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));

    await waitFor(() =>
      expect(workbenchApi.generateWorkbenchTool).toHaveBeenCalledWith("c1", "session_prep", {
        session_id: "s1",
      }),
    );
    expect(screen.getByText(/Generating prep sheet…/)).toBeInTheDocument();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });

    await waitFor(() =>
      expect(workbenchApi.fetchWorkbenchResult).toHaveBeenCalledWith("c1", "r1"),
    );
    expect(await screen.findByText(OUTPUT.strong_start)).toBeInTheDocument();
    expect(screen.getByText(OUTPUT.scenes[0])).toBeInTheDocument();
  });

  it("surfaces a failed run's error after polling", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue({
      id: "r1",
      status: "failed",
      error: "LLM offline",
      output: null,
    });
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });

    expect(await screen.findByText("LLM offline")).toBeInTheDocument();
  });

  it("appends the formatted prep sheet to the session's existing beat notes", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const sessionsWithNotes = [
      { ...SESSIONS[0], beat_notes: "Existing notes." },
      SESSIONS[1],
      SESSIONS[2],
    ];
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue(READY_RESULT);
    planningApi.updateBeatNotes.mockResolvedValue({});
    renderPanel(sessionsWithNotes);

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    await user.click(screen.getByRole("button", { name: "Append to beat notes" }));

    const formatted = formatPrepSheet(OUTPUT);
    await waitFor(() =>
      expect(planningApi.updateBeatNotes).toHaveBeenCalledWith(
        "c1",
        "s1",
        "Existing notes." + "\n\n" + formatted,
      ),
    );
    expect(await screen.findByText("Appended to beat notes.")).toBeInTheDocument();
  });

  it("replaces the session's beat notes with just the formatted prep sheet", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue(READY_RESULT);
    planningApi.updateBeatNotes.mockResolvedValue({});
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    await user.click(screen.getByRole("button", { name: "Replace beat notes" }));

    const formatted = formatPrepSheet(OUTPUT);
    await waitFor(() =>
      expect(planningApi.updateBeatNotes).toHaveBeenCalledWith("c1", "s1", formatted),
    );
    expect(await screen.findByText("Beat notes replaced.")).toBeInTheDocument();
  });

  it("links an NPC whose name matches an existing lore entry", async () => {
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    campaignsApi.fetchLoreEntries.mockResolvedValue([
      { id: "e1", title: "Saltmarsh" },
    ]);
    workbenchApi.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
    workbenchApi.fetchWorkbenchResult.mockResolvedValue(READY_RESULT);
    renderPanel();

    await user.click(screen.getByRole("button", { name: "Generate" }));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1600);
    });
    await screen.findByText(OUTPUT.strong_start);

    const link = screen.getByRole("link", { name: "Saltmarsh" });
    expect(link).toHaveAttribute("href", "/campaigns/c1/wiki/e1");
    expect(screen.getByText("Unknown Stranger")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Unknown Stranger" })).not.toBeInTheDocument();
  });
});

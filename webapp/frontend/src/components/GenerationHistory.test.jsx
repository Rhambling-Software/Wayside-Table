import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import GenerationHistory from "./GenerationHistory.jsx";
import * as workbenchApi from "../api/workbench.js";

vi.mock("../api/workbench.js", () => ({
  fetchWorkbenchHistory: vi.fn(),
  pinResult: vi.fn(),
  unpinResult: vi.fn(),
  deleteResult: vi.fn(),
}));

function buildResult(overrides = {}) {
  return {
    id: "res-1",
    tool_id: "test",
    params: {},
    output: null,
    status: "ready",
    error: null,
    pinned: false,
    session_id: null,
    created_at: "2026-07-01T12:00:00Z",
    token_usage: null,
    ...overrides,
  };
}

describe("GenerationHistory", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders history rows with a human tool name and a status badge", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", tool_id: "session_prep", status: "ready" }),
      buildResult({ id: "r2", tool_id: "npc_voice", status: "failed" }),
    ]);

    render(<GenerationHistory campaignId="c1" onReopen={vi.fn()} />);

    // The label renders in both the row span and the filter <option>, so scope
    // to the row. The raw tool_id is never shown to a GM (#379).
    expect(await screen.findByText("Session Prep", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("NPC Voice Cues", { selector: "span" })).toBeInTheDocument();
    expect(screen.queryByText("session_prep")).not.toBeInTheDocument();
    expect(screen.queryByText("npc_voice")).not.toBeInTheDocument();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
  });

  it("labels the filter too, and falls back to the id for an unknown tool", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", tool_id: "loot_parcel" }),
      buildResult({ id: "r2", tool_id: "tool_from_the_future" }),
    ]);

    render(<GenerationHistory campaignId="c1" onReopen={vi.fn()} />);

    const filter = await screen.findByRole("combobox", { name: "Filter by tool" });
    expect(within(filter).getByRole("option", { name: "Loot Parcel" })).toBeInTheDocument();
    expect(
      within(filter).getByRole("option", { name: "tool_from_the_future" }),
    ).toBeInTheDocument();
  });

  it("shows an empty state when there are no generations", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([]);
    render(<GenerationHistory campaignId="c1" />);
    expect(await screen.findByText("No generations yet.")).toBeInTheDocument();
  });

  it("pin toggles via the api and flips the row to Unpin", async () => {
    const user = userEvent.setup();
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", pinned: false }),
    ]);
    workbenchApi.pinResult.mockResolvedValue(buildResult({ id: "r1", pinned: true }));

    render(<GenerationHistory campaignId="c1" onReopen={vi.fn()} />);
    await user.click(await screen.findByRole("button", { name: "Pin" }));

    await waitFor(() =>
      expect(workbenchApi.pinResult).toHaveBeenCalledWith("c1", "r1"),
    );
    expect(await screen.findByRole("button", { name: "Unpin" })).toBeInTheDocument();
  });

  it("delete calls the api and removes the row", async () => {
    const user = userEvent.setup();
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", tool_id: "solo" }),
    ]);
    workbenchApi.deleteResult.mockResolvedValue(null);

    render(<GenerationHistory campaignId="c1" onReopen={vi.fn()} />);
    await user.click(await screen.findByRole("button", { name: "Delete" }));

    await waitFor(() =>
      expect(workbenchApi.deleteResult).toHaveBeenCalledWith("c1", "r1"),
    );
    await waitFor(() =>
      expect(screen.queryByText("solo")).not.toBeInTheDocument(),
    );
  });

  it("re-open fires the callback with the row", async () => {
    const user = userEvent.setup();
    const onReopen = vi.fn();
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", tool_id: "reopen-me" }),
    ]);

    render(<GenerationHistory campaignId="c1" onReopen={onReopen} />);
    await user.click(await screen.findByRole("button", { name: "Re-open" }));

    expect(onReopen).toHaveBeenCalledWith(expect.objectContaining({ id: "r1" }));
  });

  it("refetches when refreshKey changes, so a finished run appears (#374)", async () => {
    workbenchApi.fetchWorkbenchHistory
      .mockResolvedValueOnce([])
      .mockResolvedValue([buildResult({ id: "r1", tool_id: "session_prep" })]);

    const { rerender } = render(
      <GenerationHistory campaignId="c1" onReopen={vi.fn()} refreshKey={0} />,
    );
    expect(await screen.findByText("No generations yet.")).toBeInTheDocument();

    rerender(<GenerationHistory campaignId="c1" onReopen={vi.fn()} refreshKey={1} />);

    // This used to fetch once per mount, so the rail sat beside a panel that
    // had just produced a sheet and reported nothing.
    expect(
      await screen.findByText("Session Prep", { selector: "span" }),
    ).toBeInTheDocument();
  });
});

import { render, screen, waitFor } from "@testing-library/react";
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

  it("renders history rows with tool and status badge", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValue([
      buildResult({ id: "r1", tool_id: "namegen", status: "ready" }),
      buildResult({ id: "r2", tool_id: "recap", status: "failed" }),
    ]);

    render(<GenerationHistory campaignId="c1" onReopen={vi.fn()} />);

    // tool_id renders in both the row span and the filter <option>, so scope to the row.
    expect(await screen.findByText("namegen", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("recap", { selector: "span" })).toBeInTheDocument();
    expect(screen.getByText("Ready")).toBeInTheDocument();
    expect(screen.getByText("Failed")).toBeInTheDocument();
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
});

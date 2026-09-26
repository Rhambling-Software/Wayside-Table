/**
 * Generation history (PREP-3, lane 6 PR 4c): where each run lives, the
 * groups, Delete with Undo, a kept run's 409, and Re-open.
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { RouterProvider, createMemoryRouter, useLocation } from "react-router";
import History, { whereItLives } from "./History.jsx";
import * as workbenchApi from "../../api/workbench.js";
import * as campaignsApi from "../../api/campaigns.js";
import * as prepApi from "../../api/prep.js";
import { ApiError } from "../../api/client.js";

vi.mock("../../api/workbench.js", () => ({
  fetchWorkbenchHistory: vi.fn(),
  deleteResult: vi.fn(),
  restoreResult: vi.fn(),
  generateWorkbenchTool: vi.fn(),
}));
vi.mock("../../api/campaigns.js", () => ({ fetchCampaigns: vi.fn() }));
vi.mock("../../api/prep.js", () => ({ adoptPlanDraft: vi.fn(), insertPrepItem: vi.fn() }));

const NOW = Date.parse("2026-09-24T12:00:00Z");
const ref = (n) => ({ session_id: `s-${n}`, number: n, title: null });
const run = (over) => ({
  id: "r",
  tool_id: "description",
  params: {},
  output: {},
  status: "ready",
  error: null,
  pinned: false,
  session_id: "s-14",
  created_at: "2026-09-23T02:09:00Z",
  label: "",
  kept_by: null,
  clears_at: "2026-10-23T12:00:00Z",
  replaced: false,
  ...over,
});

const ROWS = [
  run({ id: "r1", tool_id: "session_prep", label: "Session 14", kept_by: { as: "plan", session: ref(14), pin: null }, clears_at: null }),
  run({ id: "r2", tool_id: "session_prep", label: "Session 14", replaced: true }),
  run({ id: "r3", tool_id: "instant_npc", label: "Halvard Crane", kept_by: { as: "item", item_id: "i", session: ref(14), pin: { pinned: true, start: ref(14), end: null } }, clears_at: null }),
  run({ id: "r4", tool_id: "rumor", label: "Four rumours about the Tidewatch" }),
  run({ id: "r5", tool_id: "loot_parcel", label: "The camp in the Halls", status: "failed", error: "the model took too long", params: { source: "the camp" } }),
  run({ id: "r6", tool_id: "description", label: "The assay yard", status: "pending" }),
];

function Where() {
  const { pathname, search } = useLocation();
  return <p data-testid="where">{pathname + search}</p>;
}

function renderAt() {
  const router = createMemoryRouter(
    [
      { path: "/campaigns/:id/planning/history", element: <History /> },
      { path: "*", element: <Where /> },
    ],
    { initialEntries: ["/campaigns/c-1/planning/history"] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

beforeEach(() => {
  vi.clearAllMocks();
  workbenchApi.fetchWorkbenchHistory.mockResolvedValue(ROWS);
  campaignsApi.fetchCampaigns.mockResolvedValue([{ id: "c-1", prep_session: { id: "s-14", number: 14, title: null } }]);
});

const row = (text) => screen.getByText(text, { exact: false }).closest("li");

describe("where a run lives (PR-150, IS-336)", () => {
  it("in a sheet, pinned, replaced, clearing, failed or still writing", () => {
    expect(whereItLives(ROWS[0], NOW)).toBe("In Session 14’s sheet");
    expect(whereItLives(ROWS[1], NOW)).toBe("Replaced · clears in 29 days");
    expect(whereItLives(ROWS[2], NOW)).toBe("In Session 14’s sheet · pinned");
    expect(whereItLives(ROWS[3], NOW)).toBe("Clears in 29 days");
    expect(whereItLives(ROWS[4], NOW)).toBe("Failed · the model took too long");
    expect(whereItLives(ROWS[5], NOW)).toBe("Writing…");
    expect(
      whereItLives(run({ kept_by: { as: "item", session: ref(8), pin: { pinned: false, start: ref(8), end: ref(11) } } }), NOW),
    ).toBe("In Session 8’s sheet · pinned, Sessions 8 to 11");
    expect(whereItLives(run({ kept_by: { as: "item", session: null, pin: null } }), NOW)).toBe("Kept for later");
  });
});

describe("Generation history (PREP-3)", () => {
  it("lists every run with what can be done with it", async () => {
    renderAt();
    expect(await screen.findByRole("heading", { level: 1, name: "Generation history" })).toBeInTheDocument();
    await screen.findByText(/Four rumours/);
    // Kept by a sheet: Re-open, never Delete.
    expect(within(row("Halvard Crane")).queryByRole("button", { name: /^Delete/ })).not.toBeInTheDocument();
    // A replaced plan: Use this draft.
    expect(within(screen.getAllByText(/Replaced/)[0].closest("li")).getByRole("button", { name: "Use this draft" })).toBeInTheDocument();
    // A loose run: Insert into the next session's sheet.
    expect(within(row("Four rumours")).getByRole("button", { name: "Insert into Session 14" })).toBeInTheDocument();
    // A failed run: Try again.
    expect(within(row("The camp in the Halls")).getByRole("button", { name: "Try again" })).toBeInTheDocument();
    // In flight: nothing to press but it says so.
    expect(within(row("The assay yard")).queryByRole("button")).not.toBeInTheDocument();
    // D39: no keep-pin anywhere.
    expect(screen.queryByRole("button", { name: /^Pin/ })).not.toBeInTheDocument();
  });

  it("shows only the groups there are, and asks for a group's tools (PR-149)", async () => {
    renderAt();
    const filters = await screen.findByRole("group", { name: "Show" });
    expect(within(filters).getAllByRole("button").map((b) => b.textContent)).toEqual([
      "Everything",
      "The plan",
      "NPCs",
      "Improv",
    ]);
    await userEvent.click(within(filters).getByRole("button", { name: "Improv" }));
    await waitFor(() =>
      expect(workbenchApi.fetchWorkbenchHistory).toHaveBeenLastCalledWith("c-1", {
        tool_id: ["description", "random_table", "loot_parcel", "rumor"],
      }),
    );
  });

  it("deletes with no question, and Undo restores it (IS-344)", async () => {
    workbenchApi.deleteResult.mockResolvedValue(null);
    workbenchApi.restoreResult.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete: Four rumours about the Tidewatch" }));
    expect(workbenchApi.deleteResult).toHaveBeenCalledWith("c-1", "r4");
    expect(await screen.findByText("Deleted “Four rumours about the Tidewatch”")).toBeInTheDocument();
    expect(screen.getByText("It was not in any sheet.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(workbenchApi.restoreResult).toHaveBeenCalledWith("c-1", "r4");
  });

  it("says so plainly when a sheet keeps the run (409)", async () => {
    workbenchApi.deleteResult.mockRejectedValue(
      new ApiError("This run is kept by a sheet: remove it from the sheet instead.", 409),
    );
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Delete: Four rumours about the Tidewatch" }));
    expect(await screen.findByText("It is in a sheet")).toBeInTheDocument();
    expect(screen.getByText("This run is kept by a sheet: remove it from the sheet instead.")).toBeInTheDocument();
  });

  it("re-opens a run in its sheet's drawer (PR-015)", async () => {
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Re-open: Four rumours about the Tidewatch" }));
    expect(screen.getByTestId("where")).toHaveTextContent("/sessions/s-14/prep?reopen=r4");
  });

  it("inserts a loose run into the next session's sheet", async () => {
    prepApi.insertPrepItem.mockResolvedValue({});
    renderAt();
    await userEvent.click(await screen.findByRole("button", { name: "Insert into Session 14" }));
    expect(prepApi.insertPrepItem).toHaveBeenCalledWith("s-14", { kind: "generation", generation_result_id: "r4" });
  });

  it("says nothing has been made yet, or that it would not load (PR-154, PR-155)", async () => {
    workbenchApi.fetchWorkbenchHistory.mockResolvedValueOnce([]);
    renderAt();
    expect(await screen.findByText("Nothing has been made yet.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Show" })).not.toBeInTheDocument();
  });

  it("says it could not load, with Try again", async () => {
    workbenchApi.fetchWorkbenchHistory.mockRejectedValueOnce(new ApiError("Server error", 500));
    renderAt();
    expect(await screen.findByText("History could not be loaded")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Four rumours/)).toBeInTheDocument();
  });
});

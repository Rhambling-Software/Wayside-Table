import { act, renderHook } from "@testing-library/react";
import { useToolRun } from "./useToolRun.js";
import * as api from "../../../api/workbench.js";

vi.mock("../../../api/workbench.js", () => ({
  drawWorkbenchItem: vi.fn(),
  fetchWorkbenchResult: vi.fn(),
  generateWorkbenchTool: vi.fn(),
}));

afterEach(() => vi.useRealTimers());

it("asks again after a missed check, rather than calling the run failed", async () => {
  vi.useFakeTimers();
  api.generateWorkbenchTool.mockResolvedValue({ id: "r1", status: "pending" });
  api.fetchWorkbenchResult
    .mockRejectedValueOnce(new Error("down"))
    .mockResolvedValue({ id: "r1", status: "ready", output: { ok: true } });
  const { result } = renderHook(() => useToolRun({ campaignId: "c", sessionId: "s", toolId: "arc_suggester" }));
  await act(() => result.current.go());
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(result.current.status).toBe("busy");
  await act(() => vi.advanceTimersByTimeAsync(2000));
  expect(result.current.status).toBe("done");
});

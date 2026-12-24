import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({ fetchCampaigns: vi.fn() }));
vi.mock("../api/campaigns.js", () => api);

import { useIsGm } from "./useCampaignRole.js";

const LIST = [
  { id: "c1", my_role: "gm" },
  { id: "c2", my_role: "player" },
];

beforeEach(() => {
  api.fetchCampaigns.mockReset();
});

it("says the role could not be read, and reads it again when asked (#1722)", async () => {
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue(LIST);
  const { result } = renderHook(() => useIsGm("c1"));
  expect(result.current).toMatchObject({ gm: false, known: false, failed: false });
  await waitFor(() => expect(result.current.failed).toBe(true));
  expect(result.current).toMatchObject({ gm: false, known: false });
  act(() => result.current.retry());
  expect(result.current.failed).toBe(false);
  await waitFor(() => expect(result.current).toMatchObject({ gm: true, known: true, failed: false }));
});

it("does not carry one campaign's failure to the next", async () => {
  api.fetchCampaigns.mockRejectedValueOnce(new Error("down")).mockResolvedValue(LIST);
  const { result, rerender } = renderHook(({ id }) => useIsGm(id), { initialProps: { id: "c1" } });
  await waitFor(() => expect(result.current.failed).toBe(true));
  rerender({ id: "c2" });
  expect(result.current.failed).toBe(false);
  await waitFor(() => expect(result.current).toMatchObject({ gm: false, known: true }));
});

it("does not take a request it cancelled for a failure", async () => {
  api.fetchCampaigns.mockImplementation(
    ({ signal }) =>
      new Promise((_, no) => signal.addEventListener("abort", () => no(new Error("cancelled")))),
  );
  const { result, rerender } = renderHook(({ id }) => useIsGm(id), { initialProps: { id: "c1" } });
  rerender({ id: "c2" });
  rerender({ id: "c1" });
  await act(async () => {});
  expect(result.current.failed).toBe(false);
});

/** When the prep sheet saves, and what it sends (#1748). */
import { act, renderHook } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { DEBOUNCE, useSheet } from "./useSheet.js";

const prep = vi.hoisted(() => ({ fetchPrepSheet: vi.fn(), savePrepSheet: vi.fn() }));
vi.mock("../../api/prep.js", async (o) => ({ ...(await o()), ...prep }));

const SHEET = { version: 1, want: "", beat_notes: "", plan: null, plan_drafted_at: null };
const wrapper = ({ children }) => <MemoryRouter>{children}</MemoryRouter>;
const tick = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
const start = async () => {
  const h = renderHook(() => useSheet("s"), { wrapper });
  await tick(0);
  return h;
};
const later = () => {
  let ok;
  const promise = new Promise((resolve) => {
    ok = resolve;
  });
  return { promise, ok };
};
const sent = () => prep.savePrepSheet.mock.calls.map((c) => c[1]);

beforeEach(() => {
  prep.fetchPrepSheet.mockReset().mockResolvedValue(SHEET);
  prep.savePrepSheet.mockReset();
  vi.useFakeTimers();
});
afterEach(() => vi.useRealTimers());

it("typing after a refusal saves by itself", async () => {
  prep.savePrepSheet
    .mockRejectedValueOnce(Object.assign(new Error("too long"), { status: 422, body: {} }))
    .mockResolvedValue({ ...SHEET, version: 2, want: "short" });
  const h = await start();
  act(() => h.result.current.edit("want", "too long"));
  await tick(DEBOUNCE);
  expect(h.result.current.state.save).toBe("failed");
  act(() => h.result.current.edit("want", "short"));
  await tick(DEBOUNCE);
  expect(sent().at(-1).want).toBe("short");
  expect(h.result.current.state.save).toBe("idle");
});

it("waits for the save on its way, then sends what was typed after it", async () => {
  const first = later();
  prep.savePrepSheet
    .mockReturnValueOnce(first.promise)
    .mockResolvedValueOnce({ ...SHEET, version: 3, want: "one two" });
  const h = await start();
  act(() => h.result.current.edit("want", "one"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("want", "one two"));
  let out = null;
  act(() => {
    h.result.current.flush().then((r) => {
      out = r;
    });
  });
  await tick(0);
  expect(out).toBeNull();
  await act(async () => first.ok({ ...SHEET, version: 2, want: "one" }));
  await tick(0);
  expect(out).toBe("idle");
  expect(sent()[1]).toMatchObject({ expected_version: 2, want: "one two" });
});

it("sends what was typed after the save on its way when the page is left", async () => {
  const first = later();
  prep.savePrepSheet.mockReturnValueOnce(first.promise).mockResolvedValueOnce({ ...SHEET, version: 3 });
  const h = await start();
  act(() => h.result.current.edit("want", "one"));
  await tick(DEBOUNCE);
  act(() => h.result.current.edit("want", "one two"));
  h.unmount();
  await act(async () => first.ok({ ...SHEET, version: 2, want: "one" }));
  await tick(0);
  expect(sent()[1]).toMatchObject({ expected_version: 2, want: "one two" });
});

it("saves at once when the page is left, or the tab hidden, before the typing settles", async () => {
  prep.savePrepSheet.mockResolvedValue({ ...SHEET, version: 2, want: "one" });
  const h = await start();
  act(() => h.result.current.edit("want", "one"));
  const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
  act(() => {
    document.dispatchEvent(new Event("visibilitychange"));
  });
  hidden.mockRestore();
  await tick(0);
  expect(sent()).toHaveLength(1);

  act(() => h.result.current.edit("want", "one two"));
  h.unmount();
  await tick(0);
  expect(sent()).toHaveLength(2);
});

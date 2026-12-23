import { act, fireEvent, renderHook } from "@testing-library/react";
import { BANNER_AFTER_MS, IDLE_MS, UPDATED_FLAG, isHeldPage, useAutoUpdate } from "./autoUpdate.js";
import { registerUnsavedWork } from "../hooks/unsavedWork.js";

function setup(initial = {}) {
  const apply = vi.fn();
  const hook = renderHook((props) => useAutoUpdate({ ready: true, apply, pathname: "/a", ...props }), {
    initialProps: initial,
  });
  return { apply, ...hook };
}

const hide = () => {
  Object.defineProperty(document, "visibilityState", { value: "hidden", configurable: true });
  document.dispatchEvent(new Event("visibilitychange"));
  Object.defineProperty(document, "visibilityState", { value: "visible", configurable: true });
};

describe("useAutoUpdate", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    window.sessionStorage.clear();
  });
  afterEach(() => vi.useRealTimers());

  it("does nothing while no update is waiting", () => {
    const { apply, rerender } = setup({ ready: false });
    rerender({ ready: false, pathname: "/b" });
    act(() => vi.advanceTimersByTime(IDLE_MS * 2));
    act(() => hide());
    expect(apply).not.toHaveBeenCalled();
  });

  it("applies on a route change when nothing is unsaved, and flags it", () => {
    const { apply, rerender } = setup();
    rerender({ pathname: "/b" });
    expect(apply).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem(UPDATED_FLAG)).toBe("1");
  });

  it("holds while something is unsaved, then applies at the next safe moment", () => {
    const { apply, rerender } = setup();
    const withdraw = registerUnsavedWork();
    rerender({ pathname: "/b" });
    expect(apply).not.toHaveBeenCalled();
    withdraw();
    rerender({ pathname: "/c" });
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("holds while a box that no editor guards has text in it (#1755)", () => {
    const { apply } = setup();
    const box = document.createElement("textarea");
    document.body.append(box);
    fireEvent.input(box, { target: { value: "Half a reply" } });
    act(() => hide());
    act(() => vi.advanceTimersByTime(IDLE_MS));
    expect(apply).not.toHaveBeenCalled();
    fireEvent.input(box, { target: { value: "" } });
    act(() => hide());
    expect(apply).toHaveBeenCalledTimes(1);
    box.remove();
  });

  it("counts text typed before the update arrived, and lets go once the box is gone (#1755)", () => {
    const { apply, rerender } = setup({ ready: false });
    const box = document.createElement("input");
    document.body.append(box);
    fireEvent.input(box, { target: { value: "A new name" } });
    rerender({ ready: true });
    act(() => hide());
    expect(apply).not.toHaveBeenCalled();
    box.remove();
    rerender({ ready: true, pathname: "/b" });
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("applies when the tab is hidden", () => {
    const { apply } = setup();
    act(() => hide());
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("applies after two idle minutes, and input restarts the wait", () => {
    const { apply } = setup();
    act(() => vi.advanceTimersByTime(IDLE_MS - 1000));
    act(() => {
      window.dispatchEvent(new Event("keydown"));
    });
    act(() => vi.advanceTimersByTime(IDLE_MS - 1000));
    expect(apply).not.toHaveBeenCalled();
    act(() => vi.advanceTimersByTime(1000));
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("keeps trying after an idle spell blocked by unsaved work", () => {
    const { apply } = setup();
    const withdraw = registerUnsavedWork();
    act(() => vi.advanceTimersByTime(IDLE_MS));
    expect(apply).not.toHaveBeenCalled();
    withdraw();
    act(() => vi.advanceTimersByTime(IDLE_MS));
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("never applies on the table, then applies on leaving it", () => {
    const { apply, rerender } = setup({ pathname: "/sessions/s1/table" });
    act(() => vi.advanceTimersByTime(IDLE_MS * 2));
    act(() => hide());
    expect(apply).not.toHaveBeenCalled();
    rerender({ pathname: "/dashboard" });
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("never applies on a live session's page, then applies on leaving it", () => {
    const { apply, rerender } = setup({ pathname: "/sessions/s1", liveSessionId: "s1" });
    act(() => vi.advanceTimersByTime(IDLE_MS * 2));
    expect(apply).not.toHaveBeenCalled();
    rerender({ pathname: "/dashboard", liveSessionId: "s1" });
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("applies only once", () => {
    const { apply, rerender } = setup();
    rerender({ pathname: "/b" });
    rerender({ pathname: "/c" });
    act(() => hide());
    expect(apply).toHaveBeenCalledTimes(1);
  });

  it("does not apply offline", () => {
    const spy = vi.spyOn(navigator, "onLine", "get").mockReturnValue(false);
    const { apply, rerender } = setup();
    rerender({ pathname: "/b" });
    expect(apply).not.toHaveBeenCalled();
    spy.mockRestore();
  });

  it("shows the banner only after half an hour without a safe moment", () => {
    const withdraw = registerUnsavedWork();
    const { result } = setup();
    expect(result.current.showBanner).toBe(false);
    act(() => vi.advanceTimersByTime(BANNER_AFTER_MS - 1000));
    expect(result.current.showBanner).toBe(false);
    act(() => vi.advanceTimersByTime(1000));
    expect(result.current.showBanner).toBe(true);
    withdraw();
  });
});

describe("isHeldPage", () => {
  it("knows the table and the live session, and nothing else", () => {
    expect(isHeldPage("/sessions/a/table", null)).toBe(true);
    expect(isHeldPage("/sessions/a", "a")).toBe(true);
    expect(isHeldPage("/sessions/b", "a")).toBe(false);
    expect(isHeldPage("/sessions/a", null)).toBe(false);
  });
});

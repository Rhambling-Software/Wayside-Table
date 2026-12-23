/** Which tab reloads when a new version takes over (#1755). */

import { act, renderHook } from "@testing-library/react";
import { useAppUpdate } from "./pwaUpdate.js";

const sw = vi.hoisted(() => ({ options: null, waiting: true, update: vi.fn() }));
vi.mock("virtual:pwa-register/react", () => ({
  useRegisterSW: (options) => {
    // The plugin keeps the options of the first render.
    sw.options ??= options;
    return { needRefresh: [sw.waiting, () => {}], updateServiceWorker: sw.update };
  },
}));

const real = window.location;
let reloadPage;

beforeEach(() => {
  sw.options = null;
  sw.waiting = true;
  sw.update.mockClear();
  reloadPage = vi.fn();
  Object.defineProperty(window, "location", { configurable: true, value: { reload: reloadPage } });
});
afterEach(() => {
  Object.defineProperty(window, "location", { configurable: true, value: real });
});

it("reloads the tab that asked, once the new version has taken over", () => {
  const { result } = renderHook(() => useAppUpdate());
  act(() => result.current.reload());
  expect(sw.update).toHaveBeenCalledTimes(1);
  expect(reloadPage).not.toHaveBeenCalled();
  act(() => sw.options.onNeedReload());
  expect(reloadPage).toHaveBeenCalledTimes(1);
});

it("leaves a tab that did not ask as it is, still ready to be reloaded", () => {
  sw.waiting = false;
  const { result } = renderHook(() => useAppUpdate());
  expect(result.current.ready).toBe(false);
  act(() => sw.options.onNeedReload());
  expect(reloadPage).not.toHaveBeenCalled();
  expect(result.current.ready).toBe(true);
  act(() => result.current.reload());
  expect(sw.update).not.toHaveBeenCalled();
  expect(reloadPage).toHaveBeenCalledTimes(1);
});

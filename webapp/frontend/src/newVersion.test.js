/**
 * A version that landed mid-visit (PUB-7, `SH-013`).
 *
 * The reload has been here for a long time; what this PR adds is that the page
 * says what is happening while it does. So the two things asserted are the
 * ones a reader would notice: the store is raised *before* the reload is
 * queued, or the screen never paints, and a second failure inside the guard
 * window neither reloads nor announces anything — a loop of "fetching the new
 * version" would be worse than the error boundary.
 */

/** A window with just enough of one, and a note of what was asked of it. */
function fakeWindow(storedAt = null) {
  const store = new Map();
  if (storedAt !== null) store.set("qb_preload_reload_at", String(storedAt));
  const win = {
    listeners: {},
    reloaded: 0,
    queued: [],
    addEventListener: (name, fn) => {
      win.listeners[name] = fn;
    },
    sessionStorage: {
      getItem: (k) => store.get(k) ?? null,
      setItem: (k, v) => store.set(k, v),
    },
    setTimeout: (fn) => win.queued.push(fn),
    location: {
      reload: () => {
        win.reloaded += 1;
      },
    },
  };
  return win;
}

describe("watchForNewVersion", () => {
  it("says it is fetching before it queues the reload", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const win = fakeWindow();
    const told = [];
    mod.subscribeNewVersion(() => told.push(mod.isFetchingNewVersion()));

    mod.watchForNewVersion(win);
    expect(mod.isFetchingNewVersion()).toBe(false);

    win.listeners["vite:preloadError"]();

    // The watcher heard about it, and the reload had not happened yet.
    expect(told).toEqual([true]);
    expect(win.reloaded).toBe(0);
    expect(win.queued).toHaveLength(1);

    win.queued[0]();
    expect(win.reloaded).toBe(1);
  });

  it("does nothing a second time inside the guard window", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const win = fakeWindow(Date.now());
    const told = vi.fn();
    mod.subscribeNewVersion(told);

    mod.watchForNewVersion(win);
    win.listeners["vite:preloadError"]();

    expect(told).not.toHaveBeenCalled();
    expect(win.queued).toHaveLength(0);
    expect(mod.isFetchingNewVersion()).toBe(false);
  });

  it("reloads again once the guard window has passed", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const win = fakeWindow(Date.now() - 60000);

    mod.watchForNewVersion(win);
    win.listeners["vite:preloadError"]();

    expect(mod.isFetchingNewVersion()).toBe(true);
    expect(win.queued).toHaveLength(1);
  });

  it("lets a subscriber go, the way useSyncExternalStore expects", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const win = fakeWindow();
    const told = vi.fn();

    const off = mod.subscribeNewVersion(told);
    off();
    mod.watchForNewVersion(win);
    win.listeners["vite:preloadError"]();

    expect(told).not.toHaveBeenCalled();
    expect(mod.isFetchingNewVersion()).toBe(true);
  });

  it("leaves the page alone while offline, or while an editor is unsaved (#1755)", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const { registerUnsavedWork } = await import("./hooks/unsavedWork.js");
    const win = fakeWindow();
    win.navigator = { onLine: false };
    mod.watchForNewVersion(win);
    win.listeners["vite:preloadError"]();
    expect(win.queued).toHaveLength(0);

    win.navigator.onLine = true;
    const withdraw = registerUnsavedWork();
    win.listeners["vite:preloadError"]();
    expect(win.queued).toHaveLength(0);
    expect(mod.isFetchingNewVersion()).toBe(false);

    withdraw();
    win.listeners["vite:preloadError"]();
    expect(win.queued).toHaveLength(1);
  });

  it("reloads once when storage is refused, and doesn't loop (#1755)", async () => {
    vi.resetModules();
    const mod = await import("./newVersion.js");
    const win = fakeWindow();
    Object.defineProperty(win, "sessionStorage", {
      get() {
        throw new DOMException("Refused", "SecurityError");
      },
    });
    win.history = {
      state: { idx: 3 },
      replaceState: (state) => {
        win.history.state = state;
      },
    };
    mod.watchForNewVersion(win);
    win.listeners["vite:preloadError"]();
    win.listeners["vite:preloadError"]();
    expect(win.queued).toHaveLength(1);
    expect(win.history.state.idx).toBe(3);
  });
});

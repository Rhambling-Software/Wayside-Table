/**
 * `.book__main`'s scroll position across a navigation (#796).
 *
 * Mounted under a real data router, the same shape `useRouteFocus.test.jsx`
 * uses: a `<main>` outside the `Outlet`, so what is tested is the hook against
 * real navigations rather than a pathname passed in by hand.
 *
 * jsdom has no layout, so `scrollIntoView` does not exist on an element at
 * all (callers work around that with `?.()`) — there is
 * nothing here a real scroll position could be asserted against. What can be
 * asserted is the two things the hook actually does: it sets `scrollTop`
 * directly for the "top" case, and it calls `scrollIntoView` for the fragment
 * case, which is stubbed for the length of this file.
 */

import { useEffect, useRef, useState } from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, Outlet, createMemoryRouter, useLocation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { useScrollRestoration } from "./useScrollRestoration.js";
import { HEADING_WAIT } from "./useRouteFocus.js";

function Frame() {
  const { pathname, hash } = useLocation();
  const mainRef = useRef(null);
  useScrollRestoration(mainRef, pathname, hash);
  return (
    <>
      <nav aria-label="Contents">
        <Link to="/a">To A</Link>
        <Link to="/b">To B</Link>
        <Link to="/b#target">To B, at its target</Link>
        <Link to="/slow#late">To the slow page, at its late target</Link>
      </nav>
      <main ref={mainRef} data-testid="main">
        <Outlet />
      </main>
    </>
  );
}

/**
 * Data that arrives when the test says so — never on a timer. Mirrors
 * `useRouteFocus.test.jsx`'s own `data`/`arrive()`: these tests assert an
 * in-between state, and a real timer racing `findByText` is exactly what that
 * file's own comment warns against.
 */
const data = { arrived: false, waiting: new Set() };

function arrive() {
  act(() => {
    data.arrived = true;
    data.waiting.forEach((wake) => wake());
  });
}

function useReady() {
  const [ready, setReady] = useState(data.arrived);
  useEffect(() => {
    const wake = () => setReady(true);
    data.waiting.add(wake);
    return () => data.waiting.delete(wake);
  }, []);
  return ready;
}

/** A page whose fragment target arrives behind its own lazily-loaded data. */
function Slow() {
  return useReady() ? (
    <>
      <h1>Slow page</h1>
      <p id="late">The late target</p>
    </>
  ) : (
    <p>Loading…</p>
  );
}

beforeEach(() => {
  data.arrived = false;
  data.waiting.clear();
});

function renderAt(path = "/a") {
  const router = createMemoryRouter(
    [
      {
        element: <Frame />,
        children: [
          { path: "/a", element: <h1>Page A</h1> },
          {
            path: "/b",
            element: (
              <>
                <h1>Page B</h1>
                <p id="target">The target</p>
              </>
            ),
          },
          { path: "/slow", element: <Slow /> },
        ],
      },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

/** Records a scroll the way a reader's own scrolling would, for the hook to remember. */
function scrollTo(main, top) {
  act(() => {
    main.scrollTop = top;
    main.dispatchEvent(new Event("scroll"));
  });
}

beforeEach(() => {
  // jsdom does not implement it at all; stubbed here rather than globally
  // (`src/test/setup.js`), since only this file cares what it was called with.
  Element.prototype.scrollIntoView = vi.fn();
});

afterEach(() => {
  delete Element.prototype.scrollIntoView;
});

describe(".book__main across a navigation", () => {
  it("is put back at the top on a forward navigation", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    const main = screen.getByTestId("main");
    main.scrollTop = 400;

    await user.click(screen.getByRole("link", { name: "To B" }));
    await screen.findByRole("heading", { name: "Page B" });

    expect(main.scrollTop).toBe(0);
  });

  it("scrolls to the element a fragment names, instead of the top", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    const main = screen.getByTestId("main");
    main.scrollTop = 400;

    await user.click(screen.getByRole("link", { name: "To B, at its target" }));
    await screen.findByRole("heading", { name: "Page B" });

    const target = document.getElementById("target");
    expect(target.scrollIntoView).toHaveBeenCalledWith(
      expect.objectContaining({ block: "start" }),
    );
  });

  it("restores a remembered position on the way back, and resets to the top going forward again", async () => {
    const user = userEvent.setup();
    const router = renderAt("/a");
    const main = screen.getByTestId("main");
    scrollTo(main, 300);

    await user.click(screen.getByRole("link", { name: "To B" }));
    await screen.findByRole("heading", { name: "Page B" });
    expect(main.scrollTop).toBe(0);

    await act(() => router.navigate(-1));
    await waitFor(() => expect(router.state.location.pathname).toBe("/a"));
    expect(main.scrollTop).toBe(300);
  });

  it("does not move anything on a hash-only change within the same page", async () => {
    const user = userEvent.setup();
    const router = renderAt("/b");
    const main = screen.getByTestId("main");
    main.scrollTop = 250;

    await user.click(screen.getByRole("link", { name: "To B, at its target" }));
    await waitFor(() => expect(router.state.location.hash).toBe("#target"));

    expect(main.scrollTop).toBe(250);
    expect(document.getElementById("target").scrollIntoView).not.toHaveBeenCalled();
  });

  it("holds the top and then finds a fragment's target once a lazy page draws it", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    const main = screen.getByTestId("main");
    main.scrollTop = 400;

    await user.click(screen.getByRole("link", { name: "To the slow page, at its late target" }));
    await screen.findByText("Loading…");
    expect(main.scrollTop).toBe(0);
    expect(document.getElementById("late")).toBeNull();

    arrive();
    await screen.findByRole("heading", { name: "Slow page" });
    await waitFor(() =>
      expect(document.getElementById("late").scrollIntoView).toHaveBeenCalledWith(
        expect.objectContaining({ block: "start" }),
      ),
    );
  });
});

/**
 * A scroller with a height the test controls and the clamping a real one does
 * (#1023): assigning past what the content can reach lands at the end, and a
 * move says so with a scroll event, as a browser's would.
 */
function fakeScroller(main, height) {
  const layout = { height };
  let top = 0;
  const move = (to) => {
    const next = Math.min(Math.max(0, to), Math.max(0, layout.height - 500));
    if (next === top) return;
    top = next;
    queueMicrotask(() => main.dispatchEvent(new Event("scroll")));
  };
  Object.defineProperty(main, "clientHeight", { get: () => 500 });
  Object.defineProperty(main, "scrollHeight", { get: () => layout.height });
  Object.defineProperty(main, "scrollTop", { get: () => top, set: move });
  layout.resize = (h) => {
    layout.height = h;
    move(top); // the content shrank under the position: clamp
  };
  return layout;
}

/** A page that is short until its data arrives, then long. */
function Grows() {
  return useReady() ? <h1>Growing page</h1> : <p>Loading…</p>;
}

function renderGrowing() {
  data.arrived = true;
  const router = createMemoryRouter(
    [
      {
        element: <Frame />,
        children: [
          { path: "/grow", element: <Grows /> },
          { path: "/b", element: <h1>Page B</h1> },
        ],
      },
    ],
    { initialEntries: ["/grow"] },
  );
  render(<RouterProvider router={router} />);
  const main = screen.getByTestId("main");
  const layout = fakeScroller(main, 3000);
  return { router, main, layout };
}

/** Out to /b and back, with the page not drawn again yet (short, loading). */
async function backToAShortPage({ router, main, layout }, user) {
  scrollTo(main, 1200);
  await user.click(screen.getByRole("link", { name: "To B" }));
  await screen.findByRole("heading", { name: "Page B" });
  layout.resize(600);
  data.arrived = false;
  data.waiting.clear();
  await act(() => router.navigate(-1));
  await screen.findByText("Loading…");
}

describe("a back navigation to a page that draws its content late (#1023)", () => {
  it("lands on the saved position once the page is tall enough, not where it was clamped", async () => {
    const user = userEvent.setup();
    const scene = renderGrowing();
    await backToAShortPage(scene, user);
    expect(scene.main.scrollTop).toBe(100); // as far as the short page goes

    scene.layout.height = 3000;
    arrive();
    await screen.findByRole("heading", { name: "Growing page" });
    expect(scene.main.scrollTop).toBe(1200);
  });

  it("does not remember the clamped position as the reader's", async () => {
    const user = userEvent.setup();
    const scene = renderGrowing();
    await backToAShortPage(scene, user);
    scene.layout.height = 3000;
    arrive();
    await screen.findByRole("heading", { name: "Growing page" });

    // Away and back again, the page already tall: it must still be 1200, not
    // the 100 the short draw was clamped to.
    await user.click(screen.getByRole("link", { name: "To B" }));
    await screen.findByRole("heading", { name: "Page B" });
    data.arrived = true;
    await act(() => scene.router.navigate(-1));
    await screen.findByRole("heading", { name: "Growing page" });
    expect(scene.main.scrollTop).toBe(1200);
  });

  it.each([
    ["wheel", (main) => main.dispatchEvent(new Event("wheel", { bubbles: true }))],
    ["touch", (main) => main.dispatchEvent(new Event("touchstart", { bubbles: true }))],
    ["pointer press on the scrollbar", (main) => main.dispatchEvent(new Event("pointerdown", { bubbles: true }))],
    ["key", () => document.dispatchEvent(new KeyboardEvent("keydown", { key: "PageDown" }))],
  ])("stops trying the moment the reader scrolls (%s)", async (_name, act_) => {
    const user = userEvent.setup();
    const scene = renderGrowing();
    await backToAShortPage(scene, user);
    act(() => act_(scene.main));

    scene.layout.height = 3000;
    arrive();
    await screen.findByRole("heading", { name: "Growing page" });
    expect(scene.main.scrollTop).toBe(100);
  });

  it("gives up after the same wait the fragment look-up has", async () => {
    const user = userEvent.setup();
    const scene = renderGrowing();
    await backToAShortPage(scene, user);

    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      // The restore's timer was started before fake timers: restart it by
      // going round once more with them on.
      await act(() => scene.router.navigate("/b"));
      await act(() => scene.router.navigate(-1));
      act(() => vi.advanceTimersByTime(HEADING_WAIT + 1));
    } finally {
      vi.useRealTimers();
    }
    scene.layout.height = 3000;
    arrive();
    await screen.findByRole("heading", { name: "Growing page" });
    expect(scene.main.scrollTop).not.toBe(1200);
  });
});

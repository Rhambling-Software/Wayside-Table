/**
 * `.book__main`'s scroll position across a navigation (#796).
 *
 * Mounted under a real data router, the same shape `useRouteFocus.test.jsx`
 * uses: a `<main>` outside the `Outlet`, so what is tested is the hook against
 * real navigations rather than a pathname passed in by hand.
 *
 * jsdom has no layout, so `scrollIntoView` does not exist on an element at
 * all (`CampaignDetail.jsx` already works around that with `?.()`) — there is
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

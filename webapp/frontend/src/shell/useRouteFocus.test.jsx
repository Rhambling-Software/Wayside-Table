/**
 * Focus follows a change of page (#780, `IS-296`), and only a change of page.
 *
 * Mounted under a real data router with a frame of its own — a `<main>` and a
 * nav outside it — so what is tested is the hook against real navigations,
 * not against a pathname passed in by hand. `AppFrame.test.jsx` checks the
 * frame wires it to the Book.
 */

import { useEffect, useRef, useState } from "react";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, Outlet, createMemoryRouter, useLocation } from "react-router";
import { RouterProvider } from "react-router/dom";
import { useRouteFocus } from "./useRouteFocus.js";

function Frame() {
  const { pathname, hash } = useLocation();
  const mainRef = useRef(null);
  useRouteFocus(mainRef, pathname, hash);
  return (
    <>
      <nav aria-label="Contents">
        <Link to="/a">To A</Link>
        <Link to="/b">To B</Link>
        <Link to="/a#further">Further down A</Link>
        <Link to="/slow">To slow</Link>
        <Link to="/swapped">To swapped</Link>
        <Link to="/field">To field</Link>
        <Link to="/profile#notifications">To notifications</Link>
      </nav>
      <main ref={mainRef} tabIndex={-1} data-testid="main">
        <Outlet />
      </main>
    </>
  );
}

/**
 * The page's data, arriving when the test says so — never on a timer.
 *
 * These tests assert an in-between state ("still loading, and the top of the
 * page holds focus"). A 30ms timer decided how long that state lasted, and
 * `findByText` polls about every 50ms, so on a loaded CI runner the data had
 * sometimes arrived before the test looked, and it asserted a state that had
 * already passed. Now the loading state lasts until `arrive()`.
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
  // `useState(data.arrived)` covers data that is already here; the tests only
  // call `arrive()` once the page is showing, so subscribing is enough.
  useEffect(() => {
    const wake = () => setReady(true);
    data.waiting.add(wake);
    return () => data.waiting.delete(wake);
  }, []);
  return ready;
}

beforeEach(() => {
  data.arrived = false;
  data.waiting.clear();
});

/** A page whose heading arrives with its data. */
function Slow() {
  return useReady() ? <h1>Slow page</h1> : <p>Loading…</p>;
}

/** A page whose loading state has a heading of its own, replaced on load. */
function Swapped() {
  return useReady() ? (
    <article>
      <h1>Loaded page</h1>
    </article>
  ) : (
    <div>
      <h1>Loading page</h1>
    </div>
  );
}

function renderAt(path = "/a") {
  const router = createMemoryRouter(
    [
      {
        element: <Frame />,
        children: [
          {
            path: "/a",
            element: (
              <>
                <h1>Page A</h1>
                <p id="further">Further down</p>
              </>
            ),
          },
          { path: "/b", element: <h1>Page B</h1> },
          { path: "/slow", element: <Slow /> },
          { path: "/swapped", element: <Swapped /> },
          {
            path: "/field",
            element: (
              <>
                <h1>A form</h1>
                {/* eslint-disable-next-line jsx-a11y/no-autofocus */}
                <input aria-label="Name" autoFocus />
              </>
            ),
          },
          {
            path: "/profile",
            element: (
              <>
                <h1>Profile</h1>
                <section id="p-notify" aria-label="Notifications">
                  Notifications
                </section>
              </>
            ),
          },
        ],
      },
    ],
    { initialEntries: [path] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

afterEach(() => {
  document.querySelectorAll("[data-stray-dialog]").forEach((d) => d.remove());
});

describe("focus after a change of page", () => {
  it("leaves the first load alone", async () => {
    renderAt("/a");
    expect(await screen.findByRole("heading", { name: "Page A" })).toBeInTheDocument();
    expect(document.activeElement).toBe(document.body);
  });

  it("moves to the new page's heading when a link is followed", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To B" }));

    const heading = await screen.findByRole("heading", { name: "Page B" });
    await waitFor(() => expect(heading).toHaveFocus());
    // Focusable while it holds focus, and never in the tab order.
    expect(heading).toHaveAttribute("tabindex", "-1");
  });

  it("gives the heading its markup back once focus moves on", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To B" }));
    const heading = await screen.findByRole("heading", { name: "Page B" });
    await waitFor(() => expect(heading).toHaveFocus());

    await user.tab();
    expect(heading).not.toHaveFocus();
    expect(heading).not.toHaveAttribute("tabindex");
    expect(heading).not.toHaveAttribute("data-route-focus");
  });

  it("does not move on a hash-only change within the page", async () => {
    const user = userEvent.setup();
    const router = renderAt("/a");
    const link = screen.getByRole("link", { name: "Further down A" });
    await user.click(link);

    await waitFor(() => expect(router.state.location.hash).toBe("#further"));
    expect(link).toHaveFocus();
  });

  it("treats a redirect before anybody has done anything as part of the load", async () => {
    const router = renderAt("/a");
    await screen.findByRole("heading", { name: "Page A" });
    await act(() => router.navigate("/b", { replace: true }));

    await screen.findByRole("heading", { name: "Page B" });
    expect(document.activeElement).toBe(document.body);
  });

  it("does not take focus from an open dialog", async () => {
    const user = userEvent.setup();
    const router = renderAt("/a");
    // Somebody has pressed something, so this would otherwise be a navigation.
    await user.click(screen.getByRole("link", { name: "To A" }));
    const dialog = document.createElement("dialog");
    dialog.setAttribute("open", "");
    dialog.setAttribute("data-stray-dialog", "");
    const button = document.createElement("button");
    button.textContent = "Stay";
    dialog.append(button);
    document.body.append(dialog);
    button.focus();

    await act(() => router.navigate("/b"));
    await screen.findByRole("heading", { name: "Page B" });
    expect(button).toHaveFocus();
  });

  it("does not pull a reader out of a field the page has focused", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To field" }));

    const field = await screen.findByRole("textbox", { name: "Name" });
    expect(field).toHaveFocus();
    expect(screen.getByRole("heading", { name: "A form" })).not.toHaveFocus();
  });

  it("waits for a heading that arrives with the page's data, holding the top of the page meanwhile", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To slow" }));

    await screen.findByText("Loading…");
    await waitFor(() => expect(screen.getByTestId("main")).toHaveFocus());

    arrive();
    const heading = await screen.findByRole("heading", { name: "Slow page" });
    await waitFor(() => expect(heading).toHaveFocus());
  });

  it("follows a loading heading's replacement rather than dropping focus on the body", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To swapped" }));

    // The loading heading takes focus first and is then removed, which drops
    // focus on the body; without the watch, that is where it would stay.
    const loading = await screen.findByRole("heading", { name: "Loading page" });
    await waitFor(() => expect(loading).toHaveFocus());

    arrive();
    const loaded = await screen.findByRole("heading", { name: "Loaded page" });
    await waitFor(() => expect(loaded).toHaveFocus());
  });

  it("does not drag a reader back to a late heading once they have moved on", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To slow" }));
    await screen.findByText("Loading…");

    const elsewhere = screen.getByRole("link", { name: "To A" });
    act(() => elsewhere.focus());

    arrive();
    await screen.findByRole("heading", { name: "Slow page" });
    expect(elsewhere).toHaveFocus();
  });

  it("lands on the section a fragment names, under the shell's other name for it too", async () => {
    const user = userEvent.setup();
    renderAt("/a");
    await user.click(screen.getByRole("link", { name: "To notifications" }));

    const section = await screen.findByRole("region", { name: "Notifications" });
    await waitFor(() => expect(section).toHaveFocus());
  });
});

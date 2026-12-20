/**
 * D22's leave prompt (`SH-036`, `IS-371`, `IS-296`), as the app mounts it: the
 * dialog once at the root, an editor guarding itself with `useLeaveGuard`
 * underneath, and a data router between them.
 *
 * What is promised: the dialog names what is not saved; Stay keeps you and
 * your edit, Leave without saving goes; focus lands on Stay and comes back to
 * what you pressed; a `?tab=` change asks too, while a jump to a place on the
 * same page does not; and the browser's own prompt (`SH-035`) is still armed
 * for a tab close.
 */

import { useState } from "react";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, Outlet, createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import { LeavePrompt } from "./index.jsx";
import { useLeaveGuard } from "../useLeaveGuard.js";

function fireUnload() {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

function Editor({ what }) {
  const [draft, setDraft] = useState("");
  useLeaveGuard(draft !== "", what);
  return (
    <div>
      <textarea aria-label="Name" value={draft} onChange={(e) => setDraft(e.target.value)} />
      <Link to="/elsewhere">Leave</Link>
      <Link to="/here?tab=review">Review tab</Link>
      <Link to="/here#further-down">Further down</Link>
      <Link to="/here#a-hash-tab">Hash tab</Link>
      <Link to="/here#notifications">The bell's old link</Link>
      <h2 id="further-down">Further down this page</h2>
      {/* Profile's Notifications section, under the id the drawing gives it;
          the bell links to it as `#notifications` (`SECTION_ALIASES`). */}
      <h2 id="p-notify">Notifications</h2>
    </div>
  );
}

function renderApp(what = "General") {
  const router = createMemoryRouter(
    [
      {
        element: (
          <LeavePrompt>
            <Outlet />
          </LeavePrompt>
        ),
        children: [
          { path: "/here", element: <Editor what={what} /> },
          { path: "/elsewhere", element: <p>Elsewhere</p> },
        ],
      },
    ],
    { initialEntries: ["/here"] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

// Found by its element rather than its role: a closed dialog has no role to
// find, and "is it closed?" is one of the questions.
const dialog = () => document.querySelector("dialog.modal");

describe("D22 · the leave prompt", () => {
  it("names what is not saved, and offers Stay and Leave without saving", async () => {
    renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    const d = screen.getByRole("dialog", { name: "Leave without saving?" });
    expect(d).toHaveAttribute("open");
    expect(d).toHaveTextContent("Your changes to General are not saved.");
    expect(within(d).getAllByRole("button").map((b) => b.textContent)).toEqual(["Stay on this page", "Leave without saving"]);
  });

  it("says something whole when the caller names nothing", async () => {
    renderApp(null);
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    expect(dialog()).toHaveTextContent("Your changes on this page are not saved.");
  });

  it("Stay keeps the page and the edit, and asks again next time", async () => {
    const router = renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Stay on this page" }));

    expect(dialog()).not.toHaveAttribute("open");
    expect(router.state.location.pathname).toBe("/here");
    expect(screen.getByLabelText("Name")).toHaveValue("Amberwake");

    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    expect(dialog()).toHaveAttribute("open");
  });

  it("Leave without saving goes", async () => {
    const router = renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    await userEvent.click(within(dialog()).getByRole("button", { name: "Leave without saving" }));

    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe("/elsewhere"));
  });

  it("puts focus on Stay when it opens, and back where it was when it closes (IS-296)", async () => {
    renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    const link = screen.getByRole("link", { name: "Leave" });
    await userEvent.click(link);

    expect(within(dialog()).getByRole("button", { name: "Stay on this page" })).toHaveFocus();
    await userEvent.click(within(dialog()).getByRole("button", { name: "Stay on this page" }));
    expect(link).toHaveFocus();
  });

  it("treats Escape as Stay", async () => {
    const router = renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    dialog().dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));

    await waitFor(() => expect(dialog()).not.toHaveAttribute("open"));
    expect(router.state.location.pathname).toBe("/here");
  });

  it("asks on a tab change too, not only a change of page (IS-371)", async () => {
    renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    await userEvent.click(screen.getByRole("link", { name: "Review tab" }));
    expect(dialog()).toHaveAttribute("open");
  });

  it("asks on a hash that is not a place on this page, and not on one that is", async () => {
    const router = renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");

    // Profile's Contents are hashes down one long page: nothing is being left.
    await userEvent.click(screen.getByRole("link", { name: "Further down" }));
    expect(dialog()).not.toHaveAttribute("open");
    await waitFor(() => expect(router.state.location.hash).toBe("#further-down"));

    await userEvent.click(screen.getByRole("link", { name: "Hash tab" }));
    expect(dialog()).toHaveAttribute("open");
  });

  // The bell's panel has linked to `/profile#notifications` since #655, and
  // the section's own id is `p-notify`. The shell treats the two as one place;
  // so must the question of whether anything is being left.
  it("does not ask on the shell's other name for a place on this page", async () => {
    const router = renderApp();
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");

    await userEvent.click(screen.getByRole("link", { name: "The bell's old link" }));
    expect(dialog()).not.toHaveAttribute("open");
    await waitFor(() => expect(router.state.location.hash).toBe("#notifications"));
  });

  it("never asks with nothing to lose", async () => {
    renderApp();
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
  });

  it("keeps the browser's own prompt armed for a tab close (SH-035)", async () => {
    renderApp();
    expect(fireUnload()).toBe(false);
    await userEvent.type(screen.getByLabelText("Name"), "Amberwake");
    expect(fireUnload()).toBe(true);
  });
});

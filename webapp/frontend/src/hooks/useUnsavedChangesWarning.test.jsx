import { useState } from "react";
import { render, renderHook, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, createMemoryRouter } from "react-router";
import { RouterProvider } from "react-router/dom";
import {
  useUnsavedChangesPrompt,
  useUnsavedChangesWarning,
} from "./useUnsavedChangesWarning.jsx";

/** Fire a beforeunload and report whether something asked to block it. */
function fireUnload() {
  const event = new Event("beforeunload", { cancelable: true });
  window.dispatchEvent(event);
  return event.defaultPrevented;
}

describe("useUnsavedChangesWarning", () => {
  it("does not interrupt someone with nothing to lose", () => {
    renderHook(() => useUnsavedChangesWarning(false));

    expect(fireUnload()).toBe(false);
  });

  it("blocks the unload while there are unsaved changes", () => {
    renderHook(() => useUnsavedChangesWarning(true));

    expect(fireUnload()).toBe(true);
  });

  it("stops warning once the changes are saved", () => {
    const { rerender } = renderHook(
      ({ dirty }) => useUnsavedChangesWarning(dirty),
      { initialProps: { dirty: true } },
    );
    expect(fireUnload()).toBe(true);

    rerender({ dirty: false });

    // Otherwise every page that ever had an edit would nag on the way out.
    expect(fireUnload()).toBe(false);
  });

  it("removes its listener on unmount", () => {
    const { unmount } = renderHook(() => useUnsavedChangesWarning(true));
    unmount();

    // A leaked listener would warn on pages the user has never typed into.
    expect(fireUnload()).toBe(false);
  });
});

/**
 * A page with an editor on it and a link off it, which is the whole shape of
 * the bug in #464: the browser never sees an in-app navigation, so nothing
 * asked before the draft went away.
 */
function Editor() {
  const [draft, setDraft] = useState("");
  useUnsavedChangesPrompt(draft !== "");
  return (
    <div>
      <textarea
        aria-label="Notes"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <Link to="/elsewhere">Leave</Link>
    </div>
  );
}

function renderEditor() {
  const router = createMemoryRouter(
    [
      { path: "/", element: <Editor /> },
      { path: "/elsewhere", element: <div>Elsewhere</div> },
    ],
    { initialEntries: ["/"] },
  );
  render(<RouterProvider router={router} />);
  return router;
}

describe("useUnsavedChangesPrompt", () => {
  let confirmSpy;

  beforeEach(() => {
    confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);
  });

  afterEach(() => {
    confirmSpy.mockRestore();
  });

  it("warns on unload as well, while the edit is unsaved", async () => {
    renderEditor();
    expect(fireUnload()).toBe(false);

    await userEvent.type(screen.getByLabelText("Notes"), "half a thought");

    expect(fireUnload()).toBe(true);
  });

  it("lets an untouched page go without asking", async () => {
    const router = renderEditor();

    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/elsewhere");
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  it("keeps the user on the page when they decline", async () => {
    confirmSpy.mockReturnValue(false);
    const router = renderEditor();
    await userEvent.type(screen.getByLabelText("Notes"), "half a thought");

    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    expect(confirmSpy).toHaveBeenCalledWith("Leave without saving? Your changes on this page are not saved.");
    // The navigation must not have happened — neither the URL nor the page.
    expect(router.state.location.pathname).toBe("/");
    expect(screen.getByLabelText("Notes")).toHaveValue("half a thought");
    expect(screen.queryByText("Elsewhere")).not.toBeInTheDocument();
  });

  it("goes through once they accept", async () => {
    confirmSpy.mockReturnValue(true);
    const router = renderEditor();
    await userEvent.type(screen.getByLabelText("Notes"), "half a thought");

    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.pathname).toBe("/elsewhere"));
  });

  it("asks again on the next attempt after a refusal", async () => {
    confirmSpy.mockReturnValue(false);
    renderEditor();
    await userEvent.type(screen.getByLabelText("Notes"), "half a thought");

    await userEvent.click(screen.getByRole("link", { name: "Leave" }));
    confirmSpy.mockReturnValue(true);
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    // A blocker left in its "blocked" state would swallow the second click.
    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
    expect(confirmSpy).toHaveBeenCalledTimes(2);
  });

  it("stops asking once the edit is saved", async () => {
    const router = createMemoryRouter(
      [
        { path: "/", element: <SavableEditor /> },
        { path: "/elsewhere", element: <div>Elsewhere</div> },
      ],
      { initialEntries: ["/"] },
    );
    render(<RouterProvider router={router} />);
    await userEvent.type(screen.getByLabelText("Notes"), "half a thought");

    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await userEvent.click(screen.getByRole("link", { name: "Leave" }));

    expect(await screen.findByText("Elsewhere")).toBeInTheDocument();
    expect(confirmSpy).not.toHaveBeenCalled();
  });

  // Pages are mounted on their own, under a plain <MemoryRouter>, all over this
  // suite. React Router's own useBlocker throws there; this hook must not, or
  // adding it to a page would break every test that renders it.
  it("degrades to unload-only outside a data router", () => {
    expect(() =>
      renderHook(() => useUnsavedChangesPrompt(true), {
        wrapper: ({ children }) => <MemoryRouter>{children}</MemoryRouter>,
      }),
    ).not.toThrow();

    expect(fireUnload()).toBe(true);
  });
});

/** The same editor, plus the Save that makes it clean again. */
function SavableEditor() {
  const [draft, setDraft] = useState("");
  const [saved, setSaved] = useState("");
  useUnsavedChangesPrompt(draft !== saved);
  return (
    <div>
      <textarea
        aria-label="Notes"
        value={draft}
        onChange={(event) => setDraft(event.target.value)}
      />
      <button type="button" onClick={() => setSaved(draft)}>
        Save
      </button>
      <Link to="/elsewhere">Leave</Link>
    </div>
  );
}

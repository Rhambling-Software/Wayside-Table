/**
 * The two crash screens (PUB-7; `SH-010`, `SH-012`).
 *
 * Two things are worth a test and neither is the copy. The screens must differ
 * only in what is true — a page that could not be shown against an app that
 * could not start, and therefore what "try again" does — and the detail must
 * be *behind* the fold rather than under the first line, because putting a
 * stack trace above "nothing you were doing is lost" is how a reader is told
 * their data is gone when it is not.
 *
 * It renders with no router on purpose: the boundary in `main.jsx` is above
 * `RouterProvider`, and a screen that needed one could not be drawn there.
 */

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Crashed } from "./Crashed.jsx";

const meta = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: meta.fetchMeta }));

const STACK = "TypeError: Cannot read properties of undefined (reading 'title')";

beforeEach(() => {
  meta.fetchMeta.mockResolvedValue({ version: "4.5.0" });
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("a page that crashed", () => {
  it("says what happened, what is safe, and offers the reload", async () => {
    const onRetry = vi.fn();
    render(<Crashed said={STACK} onRetry={onRetry} />);

    expect(
      screen.getByRole("heading", { level: 1, name: "The page tripped over its own feet." }),
    ).toBeInTheDocument();
    expect(screen.getByText(/It could not be shown\./)).toHaveTextContent(
      "Nothing you were doing is lost; it is still on the server.",
    );

    await userEvent.click(screen.getByRole("button", { name: "Reload the page" }));
    expect(onRetry).toHaveBeenCalled();
  });

  it("keeps what the app said behind a fold, shut", async () => {
    render(<Crashed said={STACK} onRetry={vi.fn()} />);

    const fold = screen.getByText("What it said").closest("details");
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).getByText(STACK)).toBeInTheDocument();

    await userEvent.click(screen.getByText("What it said"));
    expect(fold).toHaveAttribute("open");
  });

  it("draws no fold when there is nothing behind it", () => {
    render(<Crashed onRetry={vi.fn()} />);

    expect(screen.queryByText("What it said")).not.toBeInTheDocument();
  });

  it("offers Home as a real navigation, not a route", () => {
    render(<Crashed said={STACK} onRetry={vi.fn()} />);

    expect(screen.getByRole("link", { name: "Go to Home" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
  });
});

describe("Wayside Table could not start", () => {
  it("says the same words one layer out, and tries again rather than reloading", async () => {
    const onRetry = vi.fn();
    render(<Crashed boot said="the theme provider fell over" onRetry={onRetry} />);

    expect(
      screen.getByRole("heading", {
        level: 1,
        name: "Wayside Table did not make it through the door.",
      }),
    ).toBeInTheDocument();
    expect(screen.getByText(/It could not start\./)).toHaveTextContent(
      "Nothing you were doing is lost; it is still on the server.",
    );
    expect(screen.queryByRole("button", { name: "Reload the page" })).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalled();
  });

  it("folds its detail away too", () => {
    render(<Crashed boot said="the theme provider fell over" onRetry={vi.fn()} />);

    const fold = screen.getByText("What it said").closest("details");
    expect(fold).not.toHaveAttribute("open");
    expect(within(fold).getByText("the theme provider fell over")).toBeInTheDocument();
  });
});

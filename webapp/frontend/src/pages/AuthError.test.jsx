/**
 * Sign-in failed (PUB-2). The world's voice, then the plain thing, then one
 * way back (D65, SH-078 to SH-080, IS-393).
 */

import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import AuthError from "./AuthError.jsx";

const api = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

function renderAt(search = "") {
  return render(
    <MemoryRouter initialEntries={[`/auth-error${search}`]}>
      <AuthError />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  // The footer's version is the frame's business and is tested there; left
  // pending here so it cannot land in the middle of somebody else's
  // assertion.
  api.fetchMeta.mockReturnValue(new Promise(() => {}));
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Sign-in failed", () => {
  it("opens in the world's voice (SH-079)", () => {
    renderAt();

    expect(screen.getByRole("heading", { name: "Sign-in failed" })).toBeInTheDocument();
  });

  it("says what the provider said, when it said anything (SH-078)", () => {
    renderAt("?message=The+sign-in+provider+said%3A+access_denied.");

    expect(screen.getByText("The sign-in provider said: access_denied.")).toBeInTheDocument();
    expect(screen.queryByText(/Wayside Table doesn’t know why/)).not.toBeInTheDocument();
  });

  it("says the plain thing when it did not", () => {
    renderAt();

    expect(screen.getByText(/Wayside Table doesn’t know why/)).toBeInTheDocument();
    expect(screen.getByText(/tell whoever runs this server/)).toBeInTheDocument();
  });

  it("offers one way back (SH-080)", () => {
    renderAt("?message=nope");

    const back = screen.getByRole("link", { name: "Back to sign in" });
    expect(back).toHaveAttribute("href", "/login");
    // No second door: whatever failed, the way on is to try again.
    expect(screen.getAllByRole("link", { name: /sign in/i })).toHaveLength(1);
  });

  it("is a stop, so it is announced", () => {
    renderAt();

    expect(screen.getByRole("alert")).toHaveTextContent("Sign-in failed");
  });
});

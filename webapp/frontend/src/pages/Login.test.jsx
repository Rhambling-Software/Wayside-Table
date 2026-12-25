/**
 * Sign in (PUB-1). Four states, and which one you get is the whole of the
 * page: checking, a first visit, a session that ran out, and the goodbye
 * after an account was deleted.
 */

import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Login from "./Login.jsx";
import { DELETED, EXPIRED, rememberSignInReason } from "../signInReason.js";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../hooks/useAuth.jsx", () => ({ useAuth: () => mockAuth }));

const api = vi.hoisted(() => ({ fetchMeta: vi.fn() }));
vi.mock("../api/meta.js", () => ({ fetchMeta: api.fetchMeta }));

function renderLogin(at = "/login") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Login />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  mockNavigate.mockReset();
  mockAuth = { user: null, loading: false };
  // The footer's version is the frame's business and is tested there; left
  // pending here so it cannot land in the middle of somebody else's
  // assertion.
  api.fetchMeta.mockReturnValue(new Promise(() => {}));
  sessionStorage.clear();
});

afterEach(() => {
  vi.clearAllMocks();
});

describe("Sign in", () => {
  it("names itself in the tab (#796)", () => {
    renderLogin();
    expect(document.title).toBe("Sign in · Wayside Table");
  });

  it("is Wayside Table › Sign in, with one button (SH-075, SH-076)", () => {
    renderLogin();

    expect(screen.getByRole("navigation", { name: "Breadcrumb" })).toHaveTextContent("Sign in");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByText(/never sees your password/)).toBeInTheDocument();

    const link = screen.getByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "/auth/login");
    // "SSO" names the mechanism, not the act (#390).
    expect(screen.queryByText(/SSO/)).not.toBeInTheDocument();
  });

  it("leaves the tagline on the front page (IS-386)", () => {
    renderLogin();

    expect(screen.queryByText(/Scheduling, recording and summaries/)).not.toBeInTheDocument();
    expect(screen.queryByText(/for tabletop groups that play over Discord/)).not.toBeInTheDocument();
  });

  it("points a newcomer at the front page and at joining a campaign (SH-077)", () => {
    renderLogin();

    expect(screen.getByRole("link", { name: "the front page" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
  });

  it("carries a next through to the provider, so an invitation comes back (SH-087)", () => {
    renderLogin("/login?next=%2Fjoin%2FABC123");

    expect(screen.getByRole("link", { name: "Sign in" })).toHaveAttribute(
      "href",
      `/auth/login?next=${encodeURIComponent("/join/ABC123")}`,
    );
  });

  it("says it is checking while the session probe runs, with no footer (SH-074)", () => {
    mockAuth = { user: null, loading: true };
    renderLogin();

    expect(screen.getByRole("status")).toHaveTextContent("Checking whether you’re signed in…");
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
    expect(screen.queryByRole("contentinfo")).not.toBeInTheDocument();
  });

  it("says so when a session ran out (SH-032)", () => {
    renderLogin(`/login?reason=${EXPIRED}`);

    const note = screen.getByRole("status");
    expect(note).toHaveTextContent("You were signed out");
    expect(note).toHaveTextContent("Your session ran out.");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("says nothing of the sort on a first visit", () => {
    renderLogin();

    expect(screen.queryByText("You were signed out")).not.toBeInTheDocument();
    expect(screen.queryByText("Your account is gone")).not.toBeInTheDocument();
  });

  it("says the account is gone after it was deleted (SH-152)", () => {
    // Left behind by Profile, because the server's own sign-out redirect
    // lands here carrying nothing.
    rememberSignInReason(DELETED);
    renderLogin();

    const note = screen.getByRole("status");
    expect(note).toHaveTextContent("Your account is gone");
    expect(note).toHaveTextContent("Wayside Table deleted everything of yours and kept nothing.");
  });

  it("says it once: a reload is a fresh visit", () => {
    rememberSignInReason(DELETED);
    const { unmount } = renderLogin();
    expect(screen.getByText("Your account is gone")).toBeInTheDocument();
    unmount();

    renderLogin();
    expect(screen.queryByText("Your account is gone")).not.toBeInTheDocument();
  });

  it("sends a visitor who is already signed in to Home (SH-073)", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    renderLogin();

    await waitFor(() =>
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true }),
    );
  });
});

import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import AuthGuard from "./AuthGuard.jsx";

let mockAuth = { user: null, loading: false };

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => mockAuth,
}));

function LoginPage() {
  const { search } = useLocation();
  return (
    <div>
      <p>Login page</p>
      <p data-testid="query">{search}</p>
    </div>
  );
}

function renderGuarded(at = "/protected") {
  return render(
    <MemoryRouter initialEntries={[at]}>
      <Routes>
        <Route
          path="/protected"
          element={
            <AuthGuard>
              <div>Protected content</div>
            </AuthGuard>
          }
        />
        <Route path="/login" element={<LoginPage />} />
      </Routes>
    </MemoryRouter>
  );
}

describe("AuthGuard", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("says the server can't be reached while the sign-in check is retried (#1239)", () => {
    mockAuth = { user: null, loading: true, retrying: true };
    renderGuarded();
    expect(screen.getByText("Wayside Table can’t reach its server. Trying again…")).toBeInTheDocument();
    expect(screen.queryByText("Login page")).toBeNull();
  });

  it("says it is signing you in on the first check", () => {
    mockAuth = { user: null, loading: true, retrying: false };
    renderGuarded();
    expect(screen.getByText("Signing you in…")).toBeInTheDocument();
  });

  it("renders children when user is authenticated", () => {
    mockAuth = { user: { id: "user-1", display_name: "Alice" }, loading: false };

    renderGuarded();

    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });

  it("redirects to /login when user is null", () => {
    mockAuth = { user: null, loading: false };

    renderGuarded();

    expect(screen.getByText("Login page")).toBeInTheDocument();
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
  });

  it("carries the page to come back to, whole (#1760)", () => {
    mockAuth = { user: null, loading: false };
    renderGuarded("/protected?tab=map&pin=3#post-9");
    const query = new URLSearchParams(screen.getByTestId("query").textContent);
    expect(query.get("next")).toBe("/protected?tab=map&pin=3#post-9");
    expect(query.has("reason")).toBe(false);
  });

  it("says the session ran out when that is why", () => {
    mockAuth = { user: null, loading: false, expired: true };
    renderGuarded();
    const query = new URLSearchParams(screen.getByTestId("query").textContent);
    expect(query.get("reason")).toBe("expired");
    expect(query.get("next")).toBe("/protected");
  });

  // `SH-030`: the wait before any page of your own is drawn says which wait it
  // is, rather than the "Loading…" a page chunk shows. It is a polite status
  // line, not a stop — D65 gives the world's voice to stops only.
  it("says it is checking the session while that check is in flight", () => {
    mockAuth = { user: null, loading: true };

    renderGuarded();

    expect(screen.getByRole("status")).toHaveTextContent("Signing you in…");
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
    expect(screen.queryByText("Login page")).not.toBeInTheDocument();
  });

  it("renders children once loading resolves with a user", () => {
    mockAuth = { user: { id: "user-1", display_name: "Alice" }, loading: false };

    renderGuarded();

    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });
});

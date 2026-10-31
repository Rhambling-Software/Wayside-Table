import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router";
import AuthGuard from "./AuthGuard.jsx";

let mockAuth = { user: null, loading: false };

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => mockAuth,
}));

function renderGuarded() {
  return render(
    <MemoryRouter initialEntries={["/protected"]}>
      <Routes>
        <Route
          path="/protected"
          element={
            <AuthGuard>
              <div>Protected content</div>
            </AuthGuard>
          }
        />
        <Route path="/login" element={<div>Login page</div>} />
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
    expect(screen.getByText("Quest Board can’t reach its server just now. Trying again…")).toBeInTheDocument();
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

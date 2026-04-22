import React from "react";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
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

  it("shows a loading state while auth check is in flight", () => {
    mockAuth = { user: null, loading: true };

    renderGuarded();

    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByText("Protected content")).not.toBeInTheDocument();
    expect(screen.queryByText("Login page")).not.toBeInTheDocument();
  });

  it("renders children once loading resolves with a user", () => {
    mockAuth = { user: { id: "user-1", display_name: "Alice" }, loading: false };

    renderGuarded();

    expect(screen.getByText("Protected content")).toBeInTheDocument();
  });
});

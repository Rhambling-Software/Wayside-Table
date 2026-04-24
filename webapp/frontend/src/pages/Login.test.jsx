import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Login from "./Login.jsx";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router-dom", async () => {
  const actual = await vi.importActual("react-router-dom");
  return { ...actual, useNavigate: () => mockNavigate };
});

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => mockAuth,
}));

function renderLogin() {
  return render(
    <MemoryRouter>
      <Login />
    </MemoryRouter>
  );
}

describe("Login", () => {
  beforeEach(() => {
    mockNavigate.mockReset();
    mockAuth = { user: null, loading: false };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders the Quest Board heading", () => {
    renderLogin();
    expect(screen.getByRole("heading", { name: "Quest Board" })).toBeInTheDocument();
  });

  it("renders the Sign in with SSO link", () => {
    renderLogin();
    const link = screen.getByRole("link", { name: "Sign in with SSO" });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute("href", "/auth/login");
  });

  it("shows a loading state while auth check is in flight", () => {
    mockAuth = { user: null, loading: true };
    renderLogin();
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in with SSO" })).not.toBeInTheDocument();
  });

  it("redirects to /dashboard when user is already authenticated", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    renderLogin();
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true });
    });
  });
});

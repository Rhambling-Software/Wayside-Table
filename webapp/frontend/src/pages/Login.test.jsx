import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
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
    // Reset location.href assignment tracking
    delete window.location;
    window.location = { href: "" };
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders the Quest Board heading", () => {
    renderLogin();

    expect(screen.getByRole("heading", { name: "Quest Board" })).toBeInTheDocument();
  });

  it("renders the Sign in with SSO button", () => {
    renderLogin();

    expect(screen.getByRole("button", { name: "Sign in with SSO" })).toBeInTheDocument();
  });

  it("shows a loading state while auth check is in flight", () => {
    mockAuth = { user: null, loading: true };

    renderLogin();

    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign in with SSO" })).not.toBeInTheDocument();
  });

  it("redirects to /dashboard when user is already authenticated", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };

    renderLogin();

    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true });
    });
  });

  it("navigates to /auth/login when Sign in with SSO is clicked", async () => {
    const user = userEvent.setup();
    renderLogin();

    await user.click(screen.getByRole("button", { name: "Sign in with SSO" }));

    expect(window.location.href).toBe("/auth/login");
  });

  it("appends invite_code query param when an invite code is entered", async () => {
    const user = userEvent.setup();
    renderLogin();

    await user.type(screen.getByPlaceholderText("Invite code (if required)"), "ABC123");
    await user.click(screen.getByRole("button", { name: "Sign in with SSO" }));

    expect(window.location.href).toBe("/auth/login?invite_code=ABC123");
  });
});

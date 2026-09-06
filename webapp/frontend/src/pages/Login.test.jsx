import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import Login from "./Login.jsx";

const mockNavigate = vi.fn();
let mockAuth = { user: null, loading: false };

vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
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

  it("renders a plainly-named sign-in link", () => {
    renderLogin();
    const link = screen.getByRole("link", { name: "Sign in" });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute("href", "/auth/login");
    // "SSO" names the mechanism, not the act (#390).
    expect(screen.queryByText(/SSO/)).not.toBeInTheDocument();
  });

  it("describes more than scheduling", () => {
    renderLogin();
    expect(screen.getByText(/Scheduling, recording and summaries/)).toBeInTheDocument();
    expect(screen.getByText(/campaign wiki/)).toBeInTheDocument();
  });

  it("links to both end-user guides", () => {
    renderLogin();
    expect(screen.getByRole("link", { name: "Joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
    expect(
      screen.getByRole("link", { name: "Running your first campaign" }),
    ).toHaveAttribute("href", "/help/gm");
  });

  it("shows a loading state while auth check is in flight", () => {
    mockAuth = { user: null, loading: true };
    renderLogin();
    expect(screen.getByText("Loading…")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it("redirects to /dashboard when user is already authenticated", async () => {
    mockAuth = { user: { id: "user-1" }, loading: false };
    renderLogin();
    await waitFor(() => {
      expect(mockNavigate).toHaveBeenCalledWith("/dashboard", { replace: true });
    });
  });
});

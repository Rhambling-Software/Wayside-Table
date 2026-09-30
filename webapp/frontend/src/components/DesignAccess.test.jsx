import { render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { MemoryRouter } from "react-router";
import DesignAccess from "./DesignAccess.jsx";

let mockAuth = { user: null, loading: false };

vi.mock("../hooks/useAuth.jsx", () => ({
  useAuth: () => mockAuth,
}));
vi.mock("../pages/NotFound.jsx", () => ({
  default: () => <div>Not found page</div>,
}));

async function renderGuard(props) {
  render(
      <MemoryRouter>
      <Suspense fallback={null}>
        <DesignAccess {...props}>
          <div>Design reference</div>
        </DesignAccess>
    </Suspense>
    </MemoryRouter>
  );
}

describe("DesignAccess (production)", () => {
  it("shows the page to an administrator", async () => {
    mockAuth = { user: { id: 1, is_admin: true }, loading: false };
    await renderGuard({ open: false });
    expect(screen.getByText("Design reference")).toBeInTheDocument();
  });

  it("shows the not-found page to a non-admin", async () => {
    mockAuth = { user: { id: 2, is_admin: false }, loading: false };
    await renderGuard({ open: false });
    expect(await screen.findByText("Not found page")).toBeInTheDocument();
    expect(screen.queryByText("Design reference")).not.toBeInTheDocument();
  });

  it("shows the not-found page to someone signed out", async () => {
    mockAuth = { user: null, loading: false };
    await renderGuard({ open: false });
    expect(await screen.findByText("Not found page")).toBeInTheDocument();
    expect(screen.queryByText("Design reference")).not.toBeInTheDocument();
  });

  it("waits, without showing the page, while the session is checked", async () => {
    mockAuth = { user: null, loading: true };
    await renderGuard({ open: false });
    expect(screen.queryByText("Design reference")).not.toBeInTheDocument();
    expect(screen.queryByText("Not found page")).not.toBeInTheDocument();
  });
});

describe("DesignAccess (development)", () => {
  it("is open to anyone, signed in or not", async () => {
    mockAuth = { user: null, loading: false };
    await renderGuard({ open: true });
    expect(screen.getByText("Design reference")).toBeInTheDocument();
  });
});

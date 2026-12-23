/**
 * Acceptance tests for AuthProvider's session-expiry wiring (#103).
 *
 * These exercise the real shared client (`src/api/client.js`) end-to-end
 * rather than mocking it, so the test actually proves the 401 -> redirect
 * wiring works, not just that some mock was called.
 */

import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  MemoryRouter,
  Outlet,
  Route,
  RouterProvider,
  Routes,
  createBrowserRouter,
  useSearchParams,
} from "react-router";
import AuthGuard from "../components/AuthGuard.jsx";
import { AuthProvider, useAuth } from "./useAuth.jsx";
import { clearApiCache, request } from "../api/client.js";

/** Build a Response-alike good enough for the client's use of it. */
function jsonResponse(body, { status = 200 } = {}) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => body,
    headers: { get: () => null },
  };
}

function HomeProbe() {
  const { user } = useAuth();
  const triggerAuthenticatedCall = () => {
    // Fire-and-forget, like a real page effect would; errors are handled by
    // the shared client's unauthorized handler, not by this component.
    request("/api/campaigns", { cache: false }).catch(() => {});
  };
  return (
    <div>
      <p>Home Page</p>
      <span data-testid="home-user">{user ? user.display_name : "anonymous"}</span>
      <button onClick={triggerAuthenticatedCall}>trigger</button>
    </div>
  );
}

function LoginProbe() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  return (
    <div>
      <p>Login Page</p>
      <span data-testid="login-reason">{params.get("reason") ?? "none"}</span>
      <span data-testid="login-user">{user ? user.display_name : "none"}</span>
    </div>
  );
}

function renderApp() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      {/* AuthProvider wraps the Routes (not a single Route element) so it
          stays mounted across the /login redirect, letting the assertions
          below observe the context after navigation. */}
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginProbe />} />
          <Route path="/" element={<HomeProbe />} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

beforeEach(() => {
  clearApiCache();
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("session expiry redirect", () => {
  it("clears the user and redirects to /login when an authenticated call 401s", async () => {
    global.fetch = vi.fn((path) => {
      if (path === "/api/me") {
        return Promise.resolve(jsonResponse({ id: "u1", display_name: "Test User" }));
      }
      return Promise.resolve(jsonResponse({ detail: "Session expired" }, { status: 401 }));
    });

    renderApp();

    // Initial /api/me succeeds — the user is logged in. Wait for the *name*,
    // not the element: `AuthProvider` renders its children at once, so the
    // probe exists reading "anonymous" until /api/me answers, and a
    // `findByTestId` resolves on existence — then asserted the text a moment
    // too early on a loaded runner (main, run #10357).
    await waitFor(() => {
      expect(screen.getByTestId("home-user")).toHaveTextContent("Test User");
    });

    // A later authenticated request comes back 401 (session died mid-use).
    await userEvent.click(screen.getByText("trigger"));

    await waitFor(() => {
      expect(screen.getByText("Login Page")).toBeInTheDocument();
    });
    // AuthProvider stayed mounted across the redirect, so we can assert the
    // context's user was actually cleared, not just that navigation happened.
    expect(screen.getByTestId("login-user")).toHaveTextContent("none");
    // …and that it says why it sent them there (SH-032): a session that ran
    // out used to land on the same page as a first visit with nothing said.
    expect(screen.getByTestId("login-reason")).toHaveTextContent("expired");
  });

  it("does not redirect-loop when /api/me itself 401s (anonymous visitor)", async () => {
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({}, { status: 401 }));

    renderApp();

    await waitFor(() => {
      expect(screen.getByTestId("home-user")).toHaveTextContent("anonymous");
    });

    // Give any erroneous redirect a chance to happen before asserting it didn't.
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(screen.queryByText("Login Page")).not.toBeInTheDocument();
    expect(screen.getByText("Home Page")).toBeInTheDocument();
  });
});

describe("where signing in goes back to (#1760)", () => {
  afterEach(() => window.history.replaceState(null, "", "/"));

  // The real router and the real guard: both send the visitor to sign in when
  // the user is cleared, and whichever gets there last decides the address.
  function renderAt(path) {
    window.history.replaceState(null, "", path);
    const router = createBrowserRouter([
      {
        element: (
          <AuthProvider>
            <Outlet />
          </AuthProvider>
        ),
        children: [
          { path: "/login", element: <LoginProbe /> },
          {
            path: "*",
            element: (
              <AuthGuard>
                <HomeProbe />
              </AuthGuard>
            ),
          },
        ],
      },
    ]);
    render(<RouterProvider router={router} />);
    return router;
  }

  it("keeps the reason and the whole address when a session runs out", async () => {
    const waiting = [];
    global.fetch = vi.fn((path) =>
      path === "/api/me"
        ? Promise.resolve(jsonResponse({ id: "u1", display_name: "Test User" }))
        : new Promise((resolve) => waiting.push(resolve)),
    );
    const router = renderAt("/campaigns/c1/map?pin=3#legend");
    await screen.findByText("Test User");
    await userEvent.click(screen.getByText("trigger"));
    await userEvent.click(screen.getByText("trigger"));
    const refuse = () => waiting.shift()(jsonResponse({ detail: "Session expired" }, { status: 401 }));
    refuse();
    expect(await screen.findByText("Login Page")).toBeInTheDocument();
    const query = () => new URLSearchParams(window.location.search);
    expect(query().get("reason")).toBe("expired");
    expect(query().get("next")).toBe("/campaigns/c1/map?pin=3#legend");
    // The page's second request answers once the visitor is already there.
    refuse();
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(query().get("next")).toBe("/campaigns/c1/map?pin=3#legend");
    router.dispose();
  });
});

describe("a struggling server is not a signed-out user (#1239)", () => {
  function LoadingProbe() {
    const { user, loading, retrying } = useAuth();
    return (
      <div>
        <span data-testid="loading">{loading ? "loading" : "done"}</span>
        <span data-testid="retrying">{retrying ? "retrying" : "not retrying"}</span>
        <span data-testid="who">{user ? user.display_name : "anonymous"}</span>
      </div>
    );
  }

  function renderProbe() {
    render(
      <MemoryRouter>
        <AuthProvider>
          <LoadingProbe />
        </AuthProvider>
      </MemoryRouter>,
    );
  }

  const me = () => jsonResponse({ id: "u1", display_name: "Test User" });

  it("keeps loading and retries after a 503, then signs the user in", async () => {
    let calls = 0;
    global.fetch = vi.fn(() => {
      calls += 1;
      return calls === 1
        ? Promise.resolve(jsonResponse({ detail: "busy" }, { status: 503 }))
        : Promise.resolve(me());
    });
    renderProbe();
    await waitFor(() => expect(calls).toBe(1));
    expect(screen.getByTestId("loading")).toHaveTextContent("loading");
    expect(screen.getByTestId("who")).toHaveTextContent("anonymous");
    await waitFor(() => expect(screen.getByTestId("retrying")).toHaveTextContent("retrying"));
    await waitFor(() => expect(screen.getByTestId("who")).toHaveTextContent("Test User"), {
      timeout: 4000,
    });
    expect(screen.getByTestId("loading")).toHaveTextContent("done");
    expect(screen.getByTestId("retrying")).toHaveTextContent("not retrying");
    expect(calls).toBe(2);
  });

  it("treats a network failure the same way", async () => {
    let calls = 0;
    global.fetch = vi.fn(() => {
      calls += 1;
      return calls === 1
        ? Promise.reject(new TypeError("Failed to fetch"))
        : Promise.resolve(me());
    });
    renderProbe();
    await waitFor(() => expect(calls).toBe(1));
    expect(screen.getByTestId("loading")).toHaveTextContent("loading");
    await waitFor(() => expect(screen.getByTestId("who")).toHaveTextContent("Test User"), {
      timeout: 4000,
    });
  });
});

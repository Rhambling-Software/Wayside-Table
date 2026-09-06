import { render, screen } from "@testing-library/react";
import App from "./App.jsx";

vi.mock("./hooks/useAuth.jsx", () => ({
  AuthProvider: ({ children }) => children,
}));

vi.mock("./hooks/useTheme.jsx", () => ({
  ThemeProvider: ({ children }) => children,
}));

vi.mock("./components/AuthGuard.jsx", () => ({
  default: ({ children }) => children,
}));

// The shell's nav bar reads auth state and fetches the campaign list; these
// tests are about which route renders which page, so stub it out.
vi.mock("./components/NavBar.jsx", () => ({
  default: () => <nav aria-label="Main" />,
}));

vi.mock("./pages/Login.jsx", () => ({ default: () => <div>Login</div> }));
vi.mock("./pages/AuthError.jsx", () => ({ default: () => <div>Auth Error</div> }));
vi.mock("./pages/Dashboard.jsx", () => ({ default: () => <div>Dashboard</div> }));
vi.mock("./pages/CampaignDetail.jsx", () => ({ default: () => <div>Campaign Detail</div> }));
vi.mock("./pages/SessionDetail.jsx", () => ({ default: () => <div>Session Detail</div> }));
vi.mock("./pages/Profile.jsx", () => ({ default: () => <div>Profile</div> }));
vi.mock("./pages/Admin.jsx", () => ({ default: () => <div>Admin</div> }));
vi.mock("./pages/CampaignAnalytics.jsx", () => ({ default: () => <div>Campaign Analytics</div> }));
vi.mock("./pages/WikiArticle.jsx", () => ({ default: ({ mode }) => <div>Wiki Article {mode ?? "read"}</div> }));
vi.mock("./pages/WikiNewEntry.jsx", () => ({ default: () => <div>Wiki New Entry</div> }));
vi.mock("./pages/CampaignStoryline.jsx", () => ({ default: () => <div>Campaign Storyline</div> }));
vi.mock("./pages/PublicAnalytics.jsx", () => ({ default: () => <div>Public Analytics</div> }));

describe("App routes", () => {
  it("redirects legacy wiki entries URLs to the wiki landing page", async () => {
    window.history.pushState({}, "", "/campaigns/campaign-1/wiki/entries");

    render(<App />);

    expect(await screen.findByText("Campaign Storyline")).toBeInTheDocument();
  });

  it("redirects legacy lore URLs to the wiki landing page", async () => {
    window.history.pushState({}, "", "/campaigns/campaign-1/lore");

    render(<App />);

    expect(await screen.findByText("Campaign Storyline")).toBeInTheDocument();
  });

  it("routes /wiki/new to the new entry page", async () => {
    window.history.pushState({}, "", "/campaigns/campaign-1/wiki/new");

    render(<App />);

    expect(await screen.findByText("Wiki New Entry")).toBeInTheDocument();
  });

  it("routes article edit URLs to wiki article edit mode", async () => {
    window.history.pushState({}, "", "/campaigns/campaign-1/wiki/entry-1/edit");

    render(<App />);

    expect(await screen.findByText("Wiki Article edit")).toBeInTheDocument();
  });

  // The recording controls are a panel on the session page now (#386). The old
  // address is bookmarked and has gone out in Discord embeds, so it keeps
  // working and lands on the panel.
  it("redirects the old recording page to the session page's recording panel", async () => {
    window.history.pushState({}, "", "/sessions/session-1/recording");

    render(<App />);

    expect(await screen.findByText("Session Detail")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/sessions/session-1");
    expect(window.location.hash).toBe("#recording");
  });
});

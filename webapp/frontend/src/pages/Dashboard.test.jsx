import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Dashboard from "./Dashboard.jsx";
import * as campaignsApi from "../api/campaigns.js";
import { clearApiCache } from "../api/client.js";

vi.mock("../components/NavBar.jsx", () => ({
  default: () => <div data-testid="navbar" />,
}));

vi.mock("../api/campaigns.js", () => ({
  createCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchNextSession: vi.fn(),
  joinCampaign: vi.fn(),
}));

function renderDashboard() {
  return render(
    <MemoryRouter>
      <Dashboard />
    </MemoryRouter>
  );
}

describe("Dashboard", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchNextSession.mockResolvedValue(null);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("separates archived campaigns from active campaigns", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "active-1", name: "Active Campaign", my_role: "gm", is_archived: false, game_system: "PF2e" },
      { id: "archived-1", name: "Archived Campaign", my_role: "player", is_archived: true, game_system: "5e" },
    ]);

    renderDashboard();

    expect(await screen.findByText("Active Campaign")).toBeInTheDocument();
    expect(await screen.findByText("Archived Campaigns")).toBeInTheDocument();
    expect(screen.getByText("Archived Campaign")).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
  });

  it("explains the empty active state when only archived campaigns remain", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "archived-1", name: "Old Campaign", my_role: "gm", is_archived: true, game_system: null },
    ]);

    renderDashboard();

    await waitFor(() => {
      expect(screen.getByText("No active campaigns. Archived campaigns are listed below.")).toBeInTheDocument();
    });
    expect(screen.getByText("Archived Campaigns")).toBeInTheDocument();
    expect(screen.getByText("Old Campaign")).toBeInTheDocument();
  });
});

describe("Dashboard - next-session cache dedup", () => {
  beforeEach(async () => {
    clearApiCache();
    // Unlike the suite above, this test needs fetchNextSession to actually
    // exercise the shared client's TTL cache (client.js), not just resolve a
    // canned value — so it's wired to the real implementation instead of a
    // bare mock, with `global.fetch` mocked underneath it.
    const actual = await vi.importActual("../api/campaigns.js");
    campaignsApi.fetchNextSession.mockImplementation(actual.fetchNextSession);
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "camp-1", name: "Campaign One", my_role: "gm", is_archived: false, game_system: null },
      { id: "camp-2", name: "Campaign Two", my_role: "player", is_archived: false, game_system: null },
    ]);
    global.fetch = vi.fn().mockResolvedValue({
      ok: true,
      status: 200,
      json: async () => null,
      headers: { get: () => null },
    });
  });

  afterEach(() => {
    vi.clearAllMocks();
    clearApiCache();
  });

  it("serves next-session from the client cache on a remount within the TTL", async () => {
    const first = render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );
    await screen.findByText("Campaign One");

    // Both campaigns' SessionCountdown effects fire their fetchNextSession
    // call on mount — one HTTP request each (cache miss).
    await waitFor(() => {
      expect(global.fetch).toHaveBeenCalledTimes(2);
    });
    // Flush a macrotask so the resolved responses finish writing into the
    // client's cache before we unmount and remount.
    await new Promise((resolve) => setTimeout(resolve, 0));

    first.unmount();

    render(
      <MemoryRouter>
        <Dashboard />
      </MemoryRouter>
    );
    await screen.findByText("Campaign One");
    await new Promise((resolve) => setTimeout(resolve, 0));

    // Still 2 — the second mount's fetchNextSession calls were served from
    // the client's short-TTL GET cache rather than hitting the network again.
    expect(global.fetch).toHaveBeenCalledTimes(2);
    // fetchNextSession itself is still invoked once per campaign per mount
    // (4 total) — it's the underlying HTTP request that gets deduped, not
    // the call into the api function.
    expect(campaignsApi.fetchNextSession).toHaveBeenCalledTimes(4);
  });
});

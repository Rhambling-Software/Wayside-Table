import React from "react";
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import Dashboard from "./Dashboard.jsx";
import * as campaignsApi from "../api/campaigns.js";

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

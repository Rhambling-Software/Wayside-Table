import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import Dashboard from "./Dashboard.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as gameSystemsApi from "../api/gameSystems.js";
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

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(),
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
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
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
    // Not wired to the real implementation like fetchNextSession above — it
    // stays a bare mock so it doesn't add to the global.fetch call count
    // this suite asserts on below.
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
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

// ── Game system selector (#135) ─────────────────────────────────────────────

const GAME_SYSTEMS = [
  {
    id: "sys-dnd5e",
    key: "dnd5e",
    name: "Dungeons & Dragons 5th Edition",
    short_name: "D&D 5e",
    publisher: "Wizards of the Coast",
    aliases: ["5e", "dnd 5e", "dnd", "dnd5e"],
  },
  {
    id: "sys-pf2e",
    key: "pf2e",
    name: "Pathfinder Second Edition",
    short_name: "PF2e",
    publisher: "Paizo",
    aliases: ["pf2e", "pf2"],
  },
];

describe("Dashboard - game system selector (#135)", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.fetchNextSession.mockResolvedValue(null);
    gameSystemsApi.fetchGameSystems.mockResolvedValue(GAME_SYSTEMS);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("defaults the create form to free text, with both the dropdown and the free-text input visible", async () => {
    const user = userEvent.setup();
    renderDashboard();
    await user.click(screen.getByRole("button", { name: "New Campaign" }));

    const select = await screen.findByLabelText("Game system");
    expect(select).toHaveValue("");
    expect(screen.getByText("Free text / Other")).toBeInTheDocument();
    expect(screen.getByPlaceholderText("Game system (e.g. Pathfinder 2e)")).toBeInTheDocument();
    // Both registry systems are offered as options alongside free text, once
    // the registry list has arrived (it's fetched asynchronously on mount).
    await waitFor(() => {
      expect(screen.getByRole("option", { name: "D&D 5e" })).toBeInTheDocument();
      expect(screen.getByRole("option", { name: "PF2e" })).toBeInTheDocument();
    });
  });

  it("hides the free-text input and sends game_system_id (blanking free text) when a registry system is chosen", async () => {
    const user = userEvent.setup();
    campaignsApi.createCampaign.mockResolvedValue({
      id: "camp-new",
      name: "New Camp",
      is_archived: false,
      game_system: "D&D 5e",
      game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
    });
    renderDashboard();
    await user.click(screen.getByRole("button", { name: "New Campaign" }));

    await user.type(screen.getByPlaceholderText("Campaign name"), "New Camp");
    const select = await screen.findByLabelText("Game system");
    // Wait for the registry options to arrive before selecting one.
    await waitFor(() => expect(screen.getByRole("option", { name: "D&D 5e" })).toBeInTheDocument());
    await user.selectOptions(select, "sys-dnd5e");

    expect(screen.queryByPlaceholderText("Game system (e.g. Pathfinder 2e)")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Create" }));

    expect(campaignsApi.createCampaign).toHaveBeenCalledWith(
      expect.objectContaining({ game_system_id: "sys-dnd5e", game_system: null })
    );
  });

  it("sends free text and a null game_system_id when the free-text option is used", async () => {
    const user = userEvent.setup();
    campaignsApi.createCampaign.mockResolvedValue({
      id: "camp-new", name: "New Camp", is_archived: false, game_system: "Homebrew", game_system_ref: null,
    });
    renderDashboard();
    await user.click(screen.getByRole("button", { name: "New Campaign" }));

    await user.type(screen.getByPlaceholderText("Campaign name"), "New Camp");
    await user.type(screen.getByPlaceholderText("Game system (e.g. Pathfinder 2e)"), "Homebrew");
    await user.click(screen.getByRole("button", { name: "Create" }));

    expect(campaignsApi.createCampaign).toHaveBeenCalledWith(
      expect.objectContaining({ game_system_id: null, game_system: "Homebrew" })
    );
  });

  it("shows a subtle Linked badge on a campaign card whose game system is registry-linked", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      {
        id: "camp-1", name: "Linked Campaign", my_role: "gm", is_archived: false,
        game_system: "D&D 5e", game_system_ref: { id: "sys-dnd5e", key: "dnd5e", name: "Dungeons & Dragons 5th Edition", short_name: "D&D 5e" },
      },
    ]);

    renderDashboard();

    expect(await screen.findByText("Linked Campaign")).toBeInTheDocument();
    expect(screen.getByText("Linked")).toBeInTheDocument();
  });
});

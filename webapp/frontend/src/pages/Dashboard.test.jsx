import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Dashboard from "./Dashboard.jsx";
import * as campaignsApi from "../api/campaigns.js";
import * as gameSystemsApi from "../api/gameSystems.js";
import * as usersApi from "../api/users.js";
import { clearApiCache } from "../api/client.js";

vi.mock("../api/campaigns.js", () => ({
  createCampaign: vi.fn(),
  fetchCampaigns: vi.fn(),
  fetchNextSession: vi.fn(),
  joinCampaign: vi.fn(),
  // Called on mount (#405), so unlike the action-only exports these must be
  // present here or every test in this file fails at render.
  listCampaignTrash: vi.fn(),
  undeleteCampaign: vi.fn(),
}));

vi.mock("../api/gameSystems.js", () => ({
  fetchGameSystems: vi.fn(),
}));

// The "Needs you" block (#368) calls this on mount. Mocked here rather than
// left to the real client so it never reaches `global.fetch`, which the
// next-session cache suite below counts calls on.
vi.mock("../api/users.js", () => ({
  fetchAttention: vi.fn(),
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
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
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

// ── The Join box (#643) ───────────────────────────────────────────────────────

describe("Dashboard - joining with an invite", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchNextSession.mockResolvedValue(null);
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  async function submitCode(user, text) {
    renderDashboard();
    await user.click(await screen.findByRole("button", { name: "Join" }));
    const box = screen.getByRole("textbox", { name: "Invite link or code" });
    await user.type(box, text);
    await user.click(within(box.closest("form")).getByRole("button", { name: "Join" }));
  }

  it("joins, and shows the campaign from a fresh list", async () => {
    const user = userEvent.setup();
    campaignsApi.joinCampaign.mockResolvedValue({
      outcome: "joined",
      campaign_id: "c-1",
      campaign_name: "The Lost Mine",
    });
    renderDashboard();
    await user.click(await screen.findByRole("button", { name: "Join" }));
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "c-1", name: "The Lost Mine", my_role: "player", is_archived: false, game_system: null },
    ]);
    const box = screen.getByRole("textbox", { name: "Invite link or code" });
    await user.type(box, "ABC123");
    await user.click(within(box.closest("form")).getByRole("button", { name: "Join" }));

    expect(campaignsApi.joinCampaign).toHaveBeenCalledWith("ABC123");
    expect(await screen.findByText("The Lost Mine")).toBeInTheDocument();
  });

  it("says a request is waiting, and adds no campaign card", async () => {
    const user = userEvent.setup();
    campaignsApi.joinCampaign.mockResolvedValue({
      outcome: "requested",
      campaign_id: "c-1",
      campaign_name: "The Lost Mine",
    });

    await submitCode(user, "ABC123");

    expect(await screen.findByRole("status")).toHaveTextContent(
      /Request sent\. The GM of The Lost Mine approves new members/,
    );
    expect(campaignsApi.fetchCampaigns).toHaveBeenCalledTimes(1);
  });

  it("says when you are already in the campaign", async () => {
    const user = userEvent.setup();
    campaignsApi.joinCampaign.mockResolvedValue({
      outcome: "already_member",
      campaign_id: "c-1",
      campaign_name: "The Lost Mine",
    });

    await submitCode(user, "ABC123");

    expect(await screen.findByRole("status")).toHaveTextContent("You're already in The Lost Mine.");
  });

  it("shows the one dead-invite message the backend gives", async () => {
    const user = userEvent.setup();
    campaignsApi.joinCampaign.mockRejectedValue(
      new Error("This invite link is no longer valid. Ask your GM for a new one."),
    );

    await submitCode(user, "OLD999");

    expect(
      await screen.findByText("This invite link is no longer valid. Ask your GM for a new one."),
    ).toBeInTheDocument();
  });

  it("accepts the whole link a GM copied, not just the code", async () => {
    const user = userEvent.setup();
    campaignsApi.joinCampaign.mockResolvedValue({
      outcome: "already_member",
      campaign_id: "c-1",
      campaign_name: "The Lost Mine",
    });

    await submitCode(user, "  https://quest.example/join/Ab-C_12  ");

    expect(campaignsApi.joinCampaign).toHaveBeenCalledWith("Ab-C_12");
  });
});

// ── The attention surface (#368) ────────────────────────────────────────────

describe("Dashboard - Needs you (#368)", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchNextSession.mockResolvedValue(null);
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "camp-1", name: "The Long Road", my_role: "player", is_archived: false, game_system: null },
    ]);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows no section at all when nothing is pending", async () => {
    renderDashboard();

    expect(await screen.findByText("The Long Road")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Needs you" })).not.toBeInTheDocument();
  });

  it("puts the section above the campaign list when something is pending", async () => {
    usersApi.fetchAttention.mockResolvedValue({
      items: [
        {
          kind: "rsvp",
          campaign_id: "camp-1",
          campaign_name: "The Long Road",
          session_id: "sess-1",
          title: "Friday game",
          href: "/sessions/sess-1",
          count: null,
          when: "2026-09-11T19:00:00Z",
        },
      ],
    });

    renderDashboard();

    expect(await screen.findByRole("heading", { name: "Needs you" })).toBeInTheDocument();
    // Two lists on the page, in this order: the attention rows, then the
    // campaigns. That ordering is the requirement — "above the campaign list".
    const lists = await screen.findAllByRole("list");
    expect(lists).toHaveLength(2);
    const pending = within(lists[0]).getByRole("link", { name: /Friday game/ });
    expect(pending).toHaveAttribute("href", "/sessions/sess-1");
    expect(within(lists[1]).getByText("The Long Road")).toBeInTheDocument();
  });

  it("makes the next-session countdown a link to that session", async () => {
    campaignsApi.fetchNextSession.mockResolvedValue({
      id: "sess-next",
      confirmed_time: new Date(Date.now() + 3 * 60 * 60 * 1000).toISOString(),
    });

    renderDashboard();

    // The countdown appears only after two chained loads (campaigns, then each
    // card's next session), which the default 1s findBy wait does not always
    // cover on a loaded CI runner (#645). The wait is a ceiling, not a delay.
    const link = await screen.findByRole(
      "link",
      { name: /Next session in/ },
      { timeout: 5000 }
    );
    expect(link).toHaveAttribute("href", "/sessions/sess-next");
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
    // this suite asserts on below. Same for the attention aggregate and the
    // trash list — which must be set here rather than inherited from an
    // earlier test's mock, or this test crashes when it runs on its own (#645).
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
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
    // fetchNextSession itself is still invoked at least once per campaign per
    // mount — it's the underlying HTTP request that gets deduped, not the call
    // into the api function. "At least", not exactly 4: how often a card's
    // effect runs is React's business, and an extra render under CI load made
    // an exact count flake (#645). The fetch count above is the real claim.
    expect(campaignsApi.fetchNextSession.mock.calls.length).toBeGreaterThanOrEqual(4);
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
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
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

// ── Deleted campaigns, still recoverable (#405) ─────────────────────────────

describe("Dashboard - campaign trash (#405)", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchNextSession.mockResolvedValue(null);
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("hides the deleted section when the trash is empty", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([
      { id: "c-1", name: "Live One", my_role: "gm", is_archived: false, game_system: null },
    ]);

    renderDashboard();

    expect(await screen.findByText("Live One")).toBeInTheDocument();
    expect(screen.queryByText("Deleted Campaigns")).not.toBeInTheDocument();
  });

  it("lists a deleted campaign with its countdown to permanent deletion", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.listCampaignTrash.mockResolvedValue([
      {
        id: "gone-1",
        name: "Deleted By Mistake",
        deleted_at: new Date().toISOString(),
        purge_at: new Date(Date.now() + 30 * 86400000).toISOString(),
      },
    ]);

    renderDashboard();

    expect(await screen.findByText("Deleted Campaigns")).toBeInTheDocument();
    expect(screen.getByText("Deleted By Mistake")).toBeInTheDocument();
    expect(screen.getByText(/Permanently deleted in/)).toBeInTheDocument();
  });

  it("does not render an empty countdown once the purge date has passed", async () => {
    // The purge is a daily sweep, so a campaign can sit past its date for
    // hours. formatCountdown returns null there, which must not render as a
    // dangling "Permanently deleted in ".
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.listCampaignTrash.mockResolvedValue([
      {
        id: "gone-2",
        name: "Overdue",
        deleted_at: new Date(Date.now() - 40 * 86400000).toISOString(),
        purge_at: new Date(Date.now() - 86400000).toISOString(),
      },
    ]);

    renderDashboard();

    expect(await screen.findByText("Awaiting the next purge")).toBeInTheDocument();
    expect(screen.queryByText(/Permanently deleted in/)).not.toBeInTheDocument();
  });

  it("restores a deleted campaign and takes it out of the trash list", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.listCampaignTrash.mockResolvedValue([
      {
        id: "gone-3",
        name: "Bring It Back",
        deleted_at: new Date().toISOString(),
        purge_at: new Date(Date.now() + 30 * 86400000).toISOString(),
      },
    ]);
    campaignsApi.undeleteCampaign.mockResolvedValue({ id: "gone-3", name: "Bring It Back" });

    renderDashboard();

    const button = await screen.findByRole("button", { name: "Restore" });
    await userEvent.click(button);

    await waitFor(() => {
      expect(campaignsApi.undeleteCampaign).toHaveBeenCalledWith("gone-3");
    });
    await waitFor(() => {
      expect(screen.queryByText("Deleted Campaigns")).not.toBeInTheDocument();
    });
  });

  it("surfaces a failed restore instead of silently dropping the row", async () => {
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.listCampaignTrash.mockResolvedValue([
      {
        id: "gone-4",
        name: "Stubborn",
        deleted_at: new Date().toISOString(),
        purge_at: new Date(Date.now() + 30 * 86400000).toISOString(),
      },
    ]);
    campaignsApi.undeleteCampaign.mockRejectedValue(new Error("Campaign not found"));

    renderDashboard();

    await userEvent.click(await screen.findByRole("button", { name: "Restore" }));

    expect(await screen.findByText("Campaign not found")).toBeInTheDocument();
    // Still listed — a failed restore must not look like a successful one.
    expect(screen.getByText("Stubborn")).toBeInTheDocument();
  });
});

describe("Dashboard - the help line (#390)", () => {
  beforeEach(() => {
    clearApiCache();
    campaignsApi.fetchCampaigns.mockResolvedValue([]);
    campaignsApi.fetchNextSession.mockResolvedValue(null);
    campaignsApi.listCampaignTrash.mockResolvedValue([]);
    gameSystemsApi.fetchGameSystems.mockResolvedValue([]);
    usersApi.fetchAttention.mockResolvedValue({ items: [] });
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("links to both end-user guides", async () => {
    renderDashboard();

    expect(
      await screen.findByRole("link", { name: "Running your first campaign" }),
    ).toHaveAttribute("href", "/help/gm");
    expect(screen.getByRole("link", { name: "Joining a campaign" })).toHaveAttribute(
      "href",
      "/help/player",
    );
  });
});

import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import LootLedger from "./LootLedger.jsx";
import * as lootApi from "../api/loot.js";

vi.mock("../api/loot.js", () => ({
  fetchLoot: vi.fn(),
  createLoot: vi.fn(),
  updateLoot: vi.fn(),
  transferLoot: vi.fn(),
  deleteLoot: vi.fn(),
  fetchXp: vi.fn(),
  createXp: vi.fn(),
  deleteXp: vi.fn(),
  fetchGold: vi.fn(),
  createGold: vi.fn(),
  deleteGold: vi.fn(),
  fetchLedgerTotals: vi.fn(),
}));

const MEMBERS = [
  { user_id: "user-1", display_name: "GM Gary", role: "gm" },
  { user_id: "user-2", display_name: "Player Pat", role: "player" },
];

const EMPTY_TOTALS = {
  xp: { party_xp: 0, per_member: {} },
  loot: { party_pool: { count: 0, qty: 0 }, per_holder: {} },
  gold: { total: "0", party_fund: "0", per_member: {} },
};

function buildLoot(overrides = {}) {
  return {
    id: "loot-1",
    campaign_id: "campaign-1",
    session_id: null,
    name: "Sword of Testing",
    qty: 1,
    est_value: "150",
    currency: "gp",
    holder_user_id: null,
    notes: null,
    created_by_id: "user-1",
    created_at: "2026-05-01T00:00:00Z",
    updated_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

function buildXp(overrides = {}) {
  return {
    id: "xp-1",
    campaign_id: "campaign-1",
    session_id: null,
    amount: 250,
    scope: "party",
    member_user_id: null,
    note: "Cleared the crypt",
    created_by_id: "user-1",
    created_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

function buildGold(overrides = {}) {
  return {
    id: "gold-1",
    campaign_id: "campaign-1",
    session_id: null,
    amount: "150",
    currency: "gp",
    description: "Sold gems",
    member_user_id: null,
    created_by_id: "user-1",
    created_at: "2026-05-01T00:00:00Z",
    ...overrides,
  };
}

async function renderLedger({ isGm = true, playersCanAddLoot = false, loot = [], xp = [], gold = [], totals = EMPTY_TOTALS } = {}) {
  lootApi.fetchLoot.mockResolvedValue(loot);
  lootApi.fetchXp.mockResolvedValue(xp);
  lootApi.fetchGold.mockResolvedValue(gold);
  lootApi.fetchLedgerTotals.mockResolvedValue(totals);

  render(
    <LootLedger
      campaignId="campaign-1"
      members={MEMBERS}
      isGm={isGm}
      playersCanAddLoot={playersCanAddLoot}
    />
  );

  await screen.findByText("Loot & XP");
}

describe("LootLedger", () => {
  afterEach(() => {
    vi.clearAllMocks();
  });

  it("shows an empty state and loads totals when there's nothing recorded yet", async () => {
    await renderLedger();

    expect(screen.getByText("No loot recorded yet.")).toBeInTheDocument();
    expect(screen.getByText("No gold ledger entries yet.")).toBeInTheDocument();
    expect(screen.getByText("No XP awarded yet.")).toBeInTheDocument();
    expect(screen.getByText(/Party XP pool:/)).toBeInTheDocument();
  });

  // ── Individual XP awards (#389) ────────────────────────────────────────
  //
  // XP was totals-only, so a mistyped award could be made but never unmade.

  it("lists each XP award, party and member alike", async () => {
    await renderLedger({
      xp: [
        buildXp(),
        buildXp({ id: "xp-2", amount: 100, scope: "member", member_user_id: "user-2", note: null }),
      ],
    });

    expect(screen.getByText("Cleared the crypt")).toBeInTheDocument();
    expect(screen.getByText("250 XP")).toBeInTheDocument();
    // "Player Pat" is also a holder-filter option, so scope to the row.
    const memberRow = screen.getByText("100 XP").closest("li");
    expect(within(memberRow).getByText("Player Pat")).toBeInTheDocument();
  });

  it("deletes an XP award after a confirmation that names it", async () => {
    await renderLedger({ xp: [buildXp()] });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    lootApi.deleteXp.mockResolvedValue(undefined);

    await userEvent.click(
      screen.getByRole("button", { name: "Delete 250 XP to the party — Cleared the crypt" }),
    );

    expect(confirmSpy).toHaveBeenCalledWith(
      "Delete 250 XP to the party — Cleared the crypt?",
    );
    expect(lootApi.deleteXp).toHaveBeenCalledWith("campaign-1", "xp-1");
    expect(screen.queryByText("Cleared the crypt")).not.toBeInTheDocument();
    confirmSpy.mockRestore();
  });

  it("names the member in the confirmation for a member award", async () => {
    await renderLedger({
      xp: [buildXp({ scope: "member", member_user_id: "user-2", note: null })],
    });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(false);

    await userEvent.click(
      screen.getByRole("button", { name: "Delete 250 XP to Player Pat" }),
    );

    expect(confirmSpy).toHaveBeenCalledWith("Delete 250 XP to Player Pat?");
    expect(lootApi.deleteXp).not.toHaveBeenCalled();
    confirmSpy.mockRestore();
  });

  it("keeps the award and says so when the delete fails", async () => {
    await renderLedger({ xp: [buildXp()] });
    const confirmSpy = vi.spyOn(window, "confirm").mockReturnValue(true);
    lootApi.deleteXp.mockRejectedValue(new Error("XP award not found"));

    await userEvent.click(
      screen.getByRole("button", { name: /^Delete 250 XP/ }),
    );

    expect(await screen.findByText("XP award not found")).toBeInTheDocument();
    expect(screen.getByText("Cleared the crypt")).toBeInTheDocument();
    confirmSpy.mockRestore();
  });

  it("offers a read-only player no way to delete an award", async () => {
    await renderLedger({ isGm: false, playersCanAddLoot: false, xp: [buildXp()] });

    expect(screen.queryByRole("button", { name: /^Delete 250 XP/ })).not.toBeInTheDocument();
  });

  it("renders loot rows with holder, value, and currency", async () => {
    await renderLedger({
      loot: [buildLoot({ holder_user_id: "user-2" })],
    });

    const row = screen.getByText("Sword of Testing").closest("tr");
    expect(within(row).getByText("150 gp")).toBeInTheDocument();
    expect(within(row).getByText("Player Pat")).toBeInTheDocument();
  });

  it("renders party-pool loot as 'Party pool'", async () => {
    await renderLedger({ loot: [buildLoot({ holder_user_id: null })] });

    const row = screen.getByText("Sword of Testing").closest("tr");
    expect(within(row).getByText("Party pool")).toBeInTheDocument();
  });

  it("hides add/edit/delete/transfer controls for a read-only player", async () => {
    await renderLedger({
      isGm: false,
      playersCanAddLoot: false,
      loot: [buildLoot()],
    });

    expect(screen.queryByRole("button", { name: "+ Add loot" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Transfer" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Award XP" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "+ Add gold" })).not.toBeInTheDocument();
  });

  it("shows add controls for a player when players_can_add_loot is on", async () => {
    await renderLedger({ isGm: false, playersCanAddLoot: true });

    expect(screen.getByRole("button", { name: "+ Add loot" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Award XP" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "+ Add gold" })).toBeInTheDocument();
  });

  it("creates a loot entry via the add form", async () => {
    const user = userEvent.setup();
    lootApi.createLoot.mockResolvedValue(buildLoot({ id: "loot-new", name: "Shiny Amulet" }));
    await renderLedger();

    await user.click(screen.getByRole("button", { name: "+ Add loot" }));
    await user.type(screen.getByPlaceholderText("Item name"), "Shiny Amulet");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(lootApi.createLoot).toHaveBeenCalledWith("campaign-1", expect.objectContaining({
      name: "Shiny Amulet",
      qty: 1,
      holder_user_id: null,
    }));
    expect(await screen.findByText("Shiny Amulet")).toBeInTheDocument();
  });

  it("transfers a loot entry to a member", async () => {
    const user = userEvent.setup();
    lootApi.transferLoot.mockResolvedValue(buildLoot({ holder_user_id: "user-2" }));
    await renderLedger({ loot: [buildLoot({ holder_user_id: null })] });

    await user.click(screen.getByRole("button", { name: "Transfer" }));
    await user.selectOptions(screen.getByLabelText("Transfer to"), "user-2");
    await user.click(screen.getByRole("button", { name: "Save" }));

    expect(lootApi.transferLoot).toHaveBeenCalledWith("campaign-1", "loot-1", "user-2");
  });

  it("deletes a loot entry after confirmation", async () => {
    const user = userEvent.setup();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    lootApi.deleteLoot.mockResolvedValue(null);
    await renderLedger({ loot: [buildLoot()] });

    await user.click(screen.getByRole("button", { name: "Delete" }));

    expect(lootApi.deleteLoot).toHaveBeenCalledWith("campaign-1", "loot-1");
    expect(await screen.findByText("No loot recorded yet.")).toBeInTheDocument();
  });

  it("surfaces a backend error (e.g. a 403) from the loot create form", async () => {
    const user = userEvent.setup();
    lootApi.createLoot.mockRejectedValue(new Error("Only the GM or the entry's creator may do that."));
    await renderLedger();

    await user.click(screen.getByRole("button", { name: "+ Add loot" }));
    await user.type(screen.getByPlaceholderText("Item name"), "Cursed Ring");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(await screen.findByText("Only the GM or the entry's creator may do that.")).toBeInTheDocument();
  });

  it("shows XP totals split between the party pool and named members", async () => {
    await renderLedger({
      totals: {
        ...EMPTY_TOTALS,
        xp: { party_xp: 300, per_member: { "user-2": 120 } },
      },
    });

    expect(screen.getByText("300")).toBeInTheDocument();
    const row = screen.getByText("120 XP").closest("li");
    expect(within(row).getByText("Player Pat")).toBeInTheDocument();
  });

  it("awards party XP via the form", async () => {
    const user = userEvent.setup();
    lootApi.createXp.mockResolvedValue({ id: "xp-1" });
    lootApi.fetchLedgerTotals.mockResolvedValueOnce(EMPTY_TOTALS).mockResolvedValueOnce({
      ...EMPTY_TOTALS,
      xp: { party_xp: 500, per_member: {} },
    });
    await renderLedger();

    await user.click(screen.getByRole("button", { name: "+ Award XP" }));
    await user.type(screen.getByPlaceholderText("Amount"), "500");
    await user.click(screen.getByRole("button", { name: "Award" }));

    expect(lootApi.createXp).toHaveBeenCalledWith("campaign-1", expect.objectContaining({
      amount: 500,
      scope: "party",
      member_user_id: null,
    }));
    expect(await screen.findByText("500")).toBeInTheDocument();
  });

  it("renders gold entries with a signed amount and party fund label", async () => {
    await renderLedger({ gold: [buildGold({ amount: "-40.5", member_user_id: null })] });

    expect(screen.getByText("Sold gems")).toBeInTheDocument();
    expect(screen.getByText("-40.5")).toBeInTheDocument();
    expect(screen.getByText("Party fund")).toBeInTheDocument();
  });

  it("adds a gold entry, submitting the amount as a string", async () => {
    const user = userEvent.setup();
    lootApi.createGold.mockResolvedValue(buildGold({ id: "gold-new", amount: "75", description: "Found a chest" }));
    await renderLedger();

    await user.click(screen.getByRole("button", { name: "+ Add gold" }));
    await user.type(screen.getByPlaceholderText("Amount (+/-)"), "75");
    await user.type(screen.getByPlaceholderText("Description (optional)"), "Found a chest");
    await user.click(screen.getByRole("button", { name: "Add" }));

    expect(lootApi.createGold).toHaveBeenCalledWith("campaign-1", expect.objectContaining({
      amount: "75",
      description: "Found a chest",
    }));
    expect(await screen.findByText("Found a chest")).toBeInTheDocument();
  });
});

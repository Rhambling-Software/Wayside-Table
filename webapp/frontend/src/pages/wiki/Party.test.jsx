/**
 * The party (WIKI-12, lane 8 PR P5, #734): who is in it, what it carries, XP
 * and gold, downtime, where it stands — and who may change what (D6, D236).
 */

import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import Party from "./Party.jsx";

const loot = vi.hoisted(() => ({
  createGold: vi.fn(),
  createLoot: vi.fn(),
  createXp: vi.fn(),
  deleteGold: vi.fn(),
  deleteLoot: vi.fn(),
  deleteXp: vi.fn(),
  fetchGold: vi.fn(),
  fetchLoot: vi.fn(),
  fetchXp: vi.fn(),
  restoreGold: vi.fn(),
  restoreLoot: vi.fn(),
  restoreXp: vi.fn(),
  transferLoot: vi.fn(),
  updateLoot: vi.fn(),
}));
const parties = vi.hoisted(() => ({
  addPartyMember: vi.fn(),
  approveDowntime: vi.fn(),
  createParty: vi.fn(),
  deleteDowntime: vi.fn(),
  deleteParty: vi.fn(),
  deleteReputation: vi.fn(),
  fetchDowntime: vi.fn(),
  fetchParties: vi.fn(),
  fetchReputation: vi.fn(),
  leavePartyMember: vi.fn(),
  logDowntime: vi.fn(),
  recordReputation: vi.fn(),
  restoreDowntime: vi.fn(),
  restoreReputation: vi.fn(),
  updateDowntime: vi.fn(),
  updateParty: vi.fn(),
  updatePartyMember: vi.fn(),
  updateReputation: vi.fn(),
}));
const other = vi.hoisted(() => ({
  fetchCampaign: vi.fn(),
  fetchLoreEntries: vi.fn(),
  fetchSessions: vi.fn(),
  fetchQuestPages: vi.fn(),
}));
const maps = vi.hoisted(() => ({ fetchTrail: vi.fn() }));
const who = vi.hoisted(() => ({ gm: true, user: { id: "u-dana" } }));

vi.mock("../../api/loot.js", () => loot);
vi.mock("../../api/maps.js", async (importOriginal) => ({ ...(await importOriginal()), ...maps }));
vi.mock("../../api/parties.js", () => parties);
vi.mock("../../api/campaigns.js", () => ({ fetchCampaign: other.fetchCampaign, fetchLoreEntries: other.fetchLoreEntries }));
vi.mock("../../api/sessions.js", () => ({ fetchSessions: other.fetchSessions }));
vi.mock("../../api/planning.js", () => ({ fetchQuestPages: other.fetchQuestPages }));
vi.mock("../../hooks/useCampaignRole.js", () => ({ useIsGm: () => ({ gm: who.gm, known: true }) }));
vi.mock("../../hooks/useAuth.jsx", () => ({ useAuth: () => ({ user: who.user }) }));
vi.mock("react-router", async () => {
  const actual = await vi.importActual("react-router");
  return { ...actual, useParams: () => ({ id: "c-1" }) };
});

const OSSIAN = {
  id: "ch-ossian",
  name: "Ossian Vale",
  pronouns: "he/him",
  is_active: true,
  page: null,
  player: { user_id: "u-priya", name: "Priya Raghunathan" },
};
const WREN = {
  id: "ch-wren",
  name: "Wren Halloway",
  pronouns: "she/her",
  is_active: true,
  page: null,
  player: { user_id: "u-marcus", name: "Marcus" },
};
const S13 = { id: "s-13", number: 13, title: "The Drowned Road", status: "completed" };

function member(id, character, extra = {}) {
  return {
    id,
    kind: "character",
    character,
    role: "member",
    of_character: null,
    current: true,
    joined: { session_id: null, session_number: null, at: null, reason: "joined" },
    left: null,
    place: null,
    note: null,
    ...extra,
  };
}

const MAIN = {
  id: "p-main",
  name: "The Lowmoor Irregulars",
  is_main: true,
  page: null,
  home: { id: "e-kettle", title: "Kettlebridge" },
  yours: true,
  members: [
    member("m-1", OSSIAN),
    member("m-2", WREN),
    member("m-3", { ...WREN, id: "ch-bastian", name: "Bastian Crowe", pronouns: null }, {
      current: false,
      left: { session_id: "s-13", session_number: 13, at: null, reason: "died" },
    }),
  ],
};
const WATCH = { id: "p-watch", name: "The Tuesday Watch", is_main: false, page: null, home: null, yours: false, members: [] };

function lootRow(id, name, extra = {}) {
  return {
    id,
    name,
    qty: 1,
    est_value: null,
    notes: null,
    holder: { kind: "pool", character_id: null, entry_id: null, name: null },
    party_id: null,
    page: null,
    created_by_id: "u-dana",
    ...extra,
  };
}

function setUp() {
  parties.fetchParties.mockResolvedValue([MAIN, WATCH]);
  loot.fetchLoot.mockResolvedValue([
    lootRow("l-1", "Brass split-key", {
      holder: { kind: "character", character_id: "ch-ossian", entry_id: null, name: "Ossian Vale" },
      created_by_id: "u-priya",
    }),
    lootRow("l-2", "Rope, 50 ft"),
    lootRow("l-3", "The Watch's lantern", { party_id: "p-watch" }),
  ]);
  loot.fetchXp.mockResolvedValue([
    { id: "x-1", amount: 480, scope: "party", character_id: null, party_id: null, note: "The ledge", session_id: "s-13", created_by_id: "u-dana" },
    { id: "x-2", amount: 40, scope: "member", character_id: "ch-ossian", party_id: null, note: null, session_id: null, created_by_id: "u-dana" },
  ]);
  loot.fetchGold.mockResolvedValue([
    { id: "g-1", amount: "1250", currency: "sp", character_id: null, party_id: null, description: "An abandoned camp", session_id: null, created_by_id: "u-dana" },
    { id: "g-2", amount: "-12", currency: "sp", character_id: null, party_id: null, description: "Rope", session_id: null, created_by_id: "u-dana" },
  ]);
  maps.fetchTrail.mockResolvedValue([]);
  parties.fetchReputation.mockResolvedValue({
    levels: ["Revered", "Admired", "Liked", "Ignored", "Disliked", "Hated", "Hunted"],
    tracks: [
      {
        party_id: "p-main",
        org: { id: "e-tidewatch", title: "The Tidewatch Company" },
        level_position: 5,
        level: "Disliked",
        history: [{ id: "r-1", level_position: 5, level: "Disliked", session_id: "s-13", session_number: 13, note: "The ledger", created_at: "" }],
      },
    ],
  });
  parties.fetchDowntime.mockResolvedValue({
    activities: ["Earn Income", "Retrain"],
    entries: [
      { id: "d-1", character: OSSIAN, session_id: "s-13", session_number: 13, activity: "Earn Income", days: 4, note: null, status: "pending" },
      { id: "d-2", character: WREN, session_id: "s-13", session_number: 13, activity: "Research", days: 2, note: null, status: "approved" },
    ],
    totals: [
      { session_id: "s-13", session_number: 13, character_id: "ch-ossian", days: 0, pending_days: 4 },
      { session_id: "s-13", session_number: 13, character_id: "ch-wren", days: 2, pending_days: 0 },
    ],
  });
  other.fetchQuestPages.mockResolvedValue([
    { id: "q-1", title: "The Tidewatch Ledger", status: "active", player_summary: "Find the second ledger." },
    { id: "q-2", title: "The Rigged Scale", status: "failed", player_summary: null },
  ]);
  other.fetchCampaign.mockResolvedValue({ id: "c-1", players_can_add_loot: false });
  other.fetchSessions.mockResolvedValue([S13]);
}

function renderPage() {
  return render(
    <MemoryRouter>
      <Party />
    </MemoryRouter>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  who.gm = true;
  who.user = { id: "u-dana" };
  setUp();
});

describe("The party page: where it is on the map (IS-112)", () => {
  const stop = (id, extra) => ({ id, session_id: "s-13", days_on_road: 3, marker_id: null, map_id: "m-1", place: null, ...extra });

  it("says where the party is and lists its trail, with a way onto the map", async () => {
    maps.fetchTrail.mockResolvedValue([
      stop("t-1", { marker_id: "mk-1", place: "Fogshore", days_on_road: 1 }),
      stop("t-2", { marker_id: "mk-2", place: "Saltmere" }),
    ]);
    renderPage();
    const heading = await screen.findByRole("heading", { name: "Where the party is" });
    const section = heading.closest("section") ?? heading.parentElement;
    expect(await within(section).findByText(/is at Saltmere/)).toBeInTheDocument();
    expect(maps.fetchTrail).toHaveBeenCalledWith("c-1", "p-main");
    expect(within(section).getByRole("link", { name: "See it on the map" })).toHaveAttribute(
      "href",
      "/campaigns/c-1/wiki/map?map=m-1&marker=mk-2",
    );
    const trail = within(section).getByRole("list", { name: "The Lowmoor Irregulars's trail" });
    expect(within(trail).getAllByRole("listitem")).toHaveLength(2);
    expect(within(trail).getByText(/1 day on the road/)).toBeInTheDocument();
  });

  it("is the chosen party's own trail, not the main party's (D168)", async () => {
    maps.fetchTrail.mockImplementation(async (_c, pid) =>
      pid === "p-watch" ? [stop("t-9", { marker_id: "mk-9", place: "Greywater" })] : [stop("t-1", { place: "Fogshore" })],
    );
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "The Tuesday Watch" }));
    expect(await screen.findByText(/is at Greywater/)).toBeInTheDocument();
    expect(screen.queryByText(/is at Fogshore/)).not.toBeInTheDocument();
  });

  it("says nothing when the party has no placed stop", async () => {
    renderPage();
    await screen.findByRole("heading", { level: 1, name: "The Lowmoor Irregulars" });
    expect(screen.queryByRole("heading", { name: "Where the party is" })).not.toBeInTheDocument();
  });
});

describe("The party, as the GM", () => {
  it("draws the party: home base, fund, members with pronouns, active quests", async () => {
    renderPage();
    expect(await screen.findByRole("heading", { level: 1, name: "The Lowmoor Irregulars" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Kettlebridge" })).toHaveAttribute("href", "/campaigns/c-1/wiki/e-kettle");
    // 1250 in, 12 out: the fund is the net.
    const sum = screen.getByRole("region", { name: "The Lowmoor Irregulars" });
    expect(within(sum).getByText("1,238 sp")).toBeInTheDocument();
    expect(within(sum).getByText("(he/him)")).toBeInTheDocument();
    // Active quests only; the failed one is not "active".
    expect(within(sum).getByRole("link", { name: "The Tidewatch Ledger" })).toBeInTheDocument();
    expect(within(sum).queryByText("The Rigged Scale")).not.toBeInTheDocument();
  });

  it("keeps each party's rows apart, and an unplaced row in the main party (D236)", async () => {
    renderPage();
    const table = await screen.findByRole("table", { name: /What The Lowmoor Irregulars carries/ });
    expect(within(table).getByText("Brass split-key")).toBeInTheDocument();
    expect(within(table).getByText("Rope, 50 ft")).toBeInTheDocument();
    expect(within(table).queryByText("The Watch's lantern")).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "The Tuesday Watch" }));
    const other = await screen.findByRole("table", { name: /What The Tuesday Watch carries/ });
    expect(within(other).getByText("The Watch's lantern")).toBeInTheDocument();
    expect(within(other).queryByText("Rope, 50 ft")).not.toBeInTheDocument();
  });

  it("filters the ledger by who holds it", async () => {
    renderPage();
    const table = await screen.findByRole("table", { name: /carries/ });
    await userEvent.selectOptions(screen.getByLabelText("Held by"), "The party pool");
    expect(within(table).queryByText("Brass split-key")).not.toBeInTheDocument();
    expect(within(table).getByText("Rope, 50 ft")).toBeInTheDocument();
  });

  it("removes a line with an undo, not a confirm (D12)", async () => {
    loot.deleteLoot.mockResolvedValue(undefined);
    loot.restoreLoot.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Remove Rope, 50 ft" }));
    await waitFor(() => expect(loot.deleteLoot).toHaveBeenCalledWith("c-1", "l-2"));
    expect(await screen.findByText("Rope, 50 ft was removed")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(loot.restoreLoot).toHaveBeenCalledWith("c-1", "l-2"));
    await waitFor(() => expect(screen.queryByText("Rope, 50 ft was removed")).not.toBeInTheDocument());
  });

  it("adds something to a character, in this party", async () => {
    loot.createLoot.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add something" }));
    const dialog = await screen.findByRole("dialog", { name: "Add something" });
    await userEvent.type(within(dialog).getByLabelText(/What/), "Ring of the Drowned Tide");
    await userEvent.selectOptions(within(dialog).getByLabelText("Who holds it"), "Wren Halloway");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    await waitFor(() =>
      expect(loot.createLoot).toHaveBeenCalledWith(
        "c-1",
        expect.objectContaining({
          name: "Ring of the Drowned Tide",
          party_id: "p-main",
          holder: { kind: "character", character_id: "ch-wren" },
        }),
      ),
    );
  });

  it("says where a save failed (CA-179)", async () => {
    loot.createLoot.mockRejectedValue(new Error("The server said no."));
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Add something" }));
    const dialog = await screen.findByRole("dialog", { name: "Add something" });
    await userEvent.type(within(dialog).getByLabelText(/What/), "Rope");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add it" }));
    expect(await within(dialog).findByText(/It didn’t save/)).toBeInTheDocument();
  });

  it("shows XP and gold with each character's total", async () => {
    renderPage();
    expect(await screen.findByText("480 XP")).toBeInTheDocument();
    expect(screen.getByText("Each: Ossian Vale 40")).toBeInTheDocument();
    // The entries are behind History, not on the page (#1020).
    expect(screen.queryByText("+1,250 sp")).not.toBeInTheDocument();
    expect(screen.queryByText("−12 sp")).not.toBeInTheDocument();
    expect(screen.queryByText(/The party · The ledge/)).not.toBeInTheDocument();
  });

  it("opens the full XP history in a modal, and puts focus back on its control", async () => {
    renderPage();
    const open = await screen.findByRole("button", { name: "XP history" });
    await userEvent.click(open);
    const dialog = await screen.findByRole("dialog", { name: "XP history" });
    expect(within(dialog).getByText(/The ledge/)).toBeInTheDocument();
    expect(within(dialog).getByText("480")).toBeInTheDocument();
    expect(within(dialog).getByText("40")).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "XP history" })).not.toBeInTheDocument());
    expect(open).toHaveFocus();
  });

  it("opens the full gold history in a modal, closes on Escape", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Gold history" }));
    const dialog = await screen.findByRole("dialog", { name: "Gold history" });
    expect(within(dialog).getByText("+1,250 sp")).toBeInTheDocument();
    expect(within(dialog).getByText("−12 sp")).toBeInTheDocument();
    // jsdom has no Escape-to-cancel for <dialog>; the browser fires `cancel`.
    dialog.dispatchEvent(new Event("cancel", { bubbles: true, cancelable: true }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Gold history" })).not.toBeInTheDocument());
  });

  it("lets the GM remove an XP entry from the history, and undo it", async () => {
    loot.deleteXp.mockResolvedValue({});
    loot.restoreXp.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "XP history" }));
    const dialog = await screen.findByRole("dialog", { name: "XP history" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove 40 XP" }));
    await waitFor(() => expect(loot.deleteXp).toHaveBeenCalledWith("c-1", "x-2"));
    await userEvent.click(await within(dialog).findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(loot.restoreXp).toHaveBeenCalledWith("c-1", "x-2"));
  });

  it("keeps the award and add-gold controls on the page, not in the history", async () => {
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Gold history" }));
    const dialog = await screen.findByRole("dialog", { name: "Gold history" });
    expect(within(dialog).queryByRole("button", { name: "Add gold" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Award XP" })).not.toBeInTheDocument();
  });

  it("shows no History control when there is no XP or gold history", async () => {
    loot.fetchXp.mockResolvedValue([]);
    loot.fetchGold.mockResolvedValue([]);
    renderPage();
    expect(await screen.findByText("No XP yet.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "XP history" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Gold history" })).not.toBeInTheDocument();
  });

  describe("gold totals, one per coin", () => {
    const gold = (id, amount, currency, character_id = null) => ({
      id,
      amount,
      currency,
      character_id,
      party_id: null,
      description: `Row ${id}`,
      session_id: null,
      created_by_id: "u-dana",
    });

    it("totals a single coin with its unit", async () => {
      loot.fetchGold.mockResolvedValue([gold("g-1", "1250", "sp"), gold("g-2", "-12", "sp")]);
      renderPage();
      const sum = await screen.findByRole("region", { name: "The Lowmoor Irregulars" });
      expect(within(sum).getByText("1,238 sp")).toBeInTheDocument();
      expect(screen.getByText("1,238 sp", { selector: ".pty-total b:first-of-type" })).toBeInTheDocument();
    });

    it("never adds sp and gp together", async () => {
      loot.fetchGold.mockResolvedValue([
        gold("g-1", "1250", "sp"),
        gold("g-2", "-12", "sp"),
        gold("g-3", "40", "gp"),
        gold("g-4", "15", "gp", "ch-ossian"),
      ]);
      renderPage();
      const sum = await screen.findByRole("region", { name: "The Lowmoor Irregulars" });
      // The fund leaves out Ossian's own 15 gp; "in all" counts it.
      expect(within(sum).getByText("1,238 sp · 40 gp")).toBeInTheDocument();
      const total = screen.getByText(/in the party fund/);
      expect(total).toHaveTextContent("1,238 sp · 55 gp in all; 1,238 sp · 40 gp in the party fund");
      expect(screen.getByText("Each: Ossian Vale 15 gp")).toBeInTheDocument();
      expect(screen.queryByText(/1,278|1,293/)).not.toBeInTheDocument();
    });

    it("keeps rows with no coin named apart, shown with no unit", async () => {
      loot.fetchGold.mockResolvedValue([gold("g-1", "30", null), gold("g-2", "5", ""), gold("g-3", "10", "gp"), { ...gold("g-4", "7", "gp", "ch-gone"), character_name: "Corin Vale" }]);
      renderPage();
      const sum = await screen.findByRole("region", { name: "The Lowmoor Irregulars" });
      expect(within(sum).getByText("35 · 10 gp")).toBeInTheDocument();
      // Somebody who has left the party is still named (#1725).
      expect(screen.getByText("Each: Corin Vale 7 gp")).toBeInTheDocument();
    });
  });

  it("awards XP to one character, for a session", async () => {
    loot.createXp.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Award XP" }));
    const dialog = await screen.findByRole("dialog", { name: "Award XP" });
    await userEvent.selectOptions(within(dialog).getByLabelText("To"), "Ossian Vale");
    await userEvent.type(within(dialog).getByLabelText(/^XP/), "40");
    await userEvent.selectOptions(within(dialog).getByLabelText("Session"), "Session 13");
    await userEvent.click(within(dialog).getByRole("button", { name: "Award it" }));
    await waitFor(() =>
      expect(loot.createXp).toHaveBeenCalledWith(
        "c-1",
        expect.objectContaining({ amount: 40, scope: "member", character_id: "ch-ossian", session_id: "s-13", party_id: "p-main" }),
      ),
    );
  });

  it("approves downtime waiting for a GM (IS-220)", async () => {
    parties.approveDowntime.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Approve Ossian Vale: Earn Income" }));
    await waitFor(() => expect(parties.approveDowntime).toHaveBeenCalledWith("c-1", "d-1"));
  });

  it("shows days since the latest played session, approved apart from waiting (IS-221)", async () => {
    renderPage();
    expect(await screen.findByText(/Days since Session 13:/)).toHaveTextContent(
      "Days since Session 13: Ossian Vale 0 (+4 waiting) · Wren Halloway 2",
    );
  });

  it("lets a GM edit an entry and approve it in the same step", async () => {
    parties.updateDowntime.mockResolvedValue({});
    parties.approveDowntime.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Edit Ossian Vale: Earn Income" }));
    const dialog = await screen.findByRole("dialog", { name: "Changing downtime" });
    await userEvent.clear(within(dialog).getByLabelText("Days"));
    await userEvent.type(within(dialog).getByLabelText("Days"), "3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save and approve" }));
    await waitFor(() =>
      expect(parties.updateDowntime).toHaveBeenCalledWith(
        "c-1",
        "d-1",
        expect.objectContaining({ activity: "Earn Income", days: 3 }),
      ),
    );
    await waitFor(() => expect(parties.approveDowntime).toHaveBeenCalledWith("c-1", "d-1"));
  });

  it("lets a GM remove any entry, with an Undo", async () => {
    parties.deleteDowntime.mockResolvedValue({});
    parties.restoreDowntime.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Remove Wren Halloway: Research" }));
    await waitFor(() => expect(parties.deleteDowntime).toHaveBeenCalledWith("c-1", "d-2"));
    await userEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(parties.restoreDowntime).toHaveBeenCalledWith("c-1", "d-2"));
  });

  it("moves a character to another party, with why (IS-110)", async () => {
    parties.addPartyMember.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Move Wren Halloway" }));
    const dialog = await screen.findByRole("dialog", { name: "Move Wren Halloway to another party" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Why"), "Swapped characters");
    await userEvent.click(within(dialog).getByRole("button", { name: "Move them" }));
    await waitFor(() =>
      expect(parties.addPartyMember).toHaveBeenCalledWith(
        "c-1",
        "p-watch",
        expect.objectContaining({ character_id: "ch-wren", left_reason: "swapped", joined_reason: "swapped" }),
      ),
    );
  });

  it("lists who has been in it: current, then former, with how they left", async () => {
    renderPage();
    expect(await screen.findByText("Former · 1")).toBeInTheDocument();
    expect(screen.getByText(/Died in Session 13/)).toBeInTheDocument();
  });

  it("shows where the party stands, against the scale and the session", async () => {
    renderPage();
    const side = await screen.findByRole("complementary", { name: "Where we stand" });
    expect(within(side).getByRole("link", { name: "The Tidewatch Company" })).toBeInTheDocument();
    expect(within(side).getByText("Disliked", { selector: "[aria-current=step]" })).toBeInTheDocument();
    expect(within(side).getByText("Session 13")).toBeInTheDocument();
  });

  it("says so when a section did not load, and keeps the rest", async () => {
    loot.fetchLoot.mockRejectedValue(new Error("no"));
    renderPage();
    expect(await screen.findByText("Wayside Table couldn’t load what the party carries")).toBeInTheDocument();
    expect(screen.getByText("480 XP")).toBeInTheDocument();
  });
});

describe("Where the party stands, as the GM (#1667)", () => {
  const side = () => screen.findByRole("complementary", { name: "Where we stand" });

  it("records a standing with an organization found by name", async () => {
    other.fetchLoreEntries.mockResolvedValue([{ id: "e-harbour", title: "The Harbour Guild", entry_type: "organization" }]);
    parties.recordReputation.mockResolvedValue({ id: "r-9" });
    renderPage();
    await userEvent.click(within(await side()).getByRole("button", { name: "Add an organization" }));
    const dialog = await screen.findByRole("dialog", { name: "Where the party stands" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Record it" }));
    expect(parties.recordReputation).not.toHaveBeenCalled();
    await userEvent.type(within(dialog).getByLabelText("Organization"), "Harb");
    await userEvent.click(await within(dialog).findByRole("button", { name: "Choose The Harbour Guild" }));
    expect(other.fetchLoreEntries.mock.calls.at(-1)[1]).toMatchObject({ entryType: "organization" });
    await userEvent.selectOptions(within(dialog).getByLabelText("Where they stand"), "Liked");
    await userEvent.type(within(dialog).getByLabelText("What happened"), "Paid the toll");
    await userEvent.click(within(dialog).getByRole("radio", { name: /This party/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Record it" }));
    await waitFor(() =>
      expect(parties.recordReputation).toHaveBeenCalledWith("c-1", {
        org_entry_id: "e-harbour",
        party_id: "p-main",
        level_position: 3,
        session_id: "s-13",
        note: "Paid the toll",
        audience: { kind: "party", party_id: "p-main" },
      }),
    );
    expect(parties.fetchReputation).toHaveBeenCalledTimes(2);
  });

  it("starts a new line on an organization from where it stands now", async () => {
    parties.recordReputation.mockResolvedValue({ id: "r-9" });
    renderPage();
    await userEvent.click(within(await side()).getByRole("button", { name: "Record a new standing with The Tidewatch Company" }));
    const dialog = await screen.findByRole("dialog", { name: "The standing with The Tidewatch Company" });
    expect(within(dialog).queryByLabelText("Organization")).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Where they stand")).toHaveValue("5");
    await userEvent.selectOptions(within(dialog).getByLabelText("Where they stand"), "Ignored");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record it" }));
    await waitFor(() =>
      expect(parties.recordReputation).toHaveBeenCalledWith("c-1", expect.objectContaining({ org_entry_id: "e-tidewatch", level_position: 4, audience: { kind: "table" } })),
    );
  });

  it("changes a line, and leaves who sees it alone unless that was changed", async () => {
    parties.updateReputation.mockResolvedValue({ id: "r-1" });
    renderPage();
    const open = async () => {
      await userEvent.click(within(await side()).getByRole("button", { name: "Change The Tidewatch Company: Disliked" }));
      return screen.findByRole("dialog", { name: "Change the standing with The Tidewatch Company" });
    };
    let dialog = await open();
    await userEvent.selectOptions(within(dialog).getByLabelText("Where they stand"), "Hated");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(parties.updateReputation).toHaveBeenCalledWith("c-1", "r-1", { level_position: 6, session_id: "s-13", note: "The ledger" }),
    );
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    dialog = await open();
    await userEvent.click(within(dialog).getByRole("radio", { name: /GMs only/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(parties.updateReputation.mock.calls.at(-1)[2].audience).toEqual({ kind: "gm" }));
  });

  it("removes a line, and puts it back", async () => {
    parties.deleteReputation.mockResolvedValue(null);
    parties.restoreReputation.mockResolvedValue({ id: "r-1" });
    renderPage();
    await userEvent.click(within(await side()).getByRole("button", { name: "Remove The Tidewatch Company: Disliked" }));
    expect(await screen.findByText("The Tidewatch Company: Disliked was removed")).toBeInTheDocument();
    expect(parties.deleteReputation).toHaveBeenCalledWith("c-1", "r-1");
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(parties.restoreReputation).toHaveBeenCalledWith("c-1", "r-1"));
  });

  it("says why when it didn't save, and keeps what was typed", async () => {
    parties.recordReputation.mockRejectedValue(Object.assign(new Error("Choose one of the campaign's levels."), { status: 400 }));
    renderPage();
    await userEvent.click(within(await side()).getByRole("button", { name: /Record a new standing/ }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByLabelText("What happened"), "The toll");
    await userEvent.click(within(dialog).getByRole("button", { name: "Record it" }));
    expect(await within(dialog).findByText(/Choose one of the campaign's levels/)).toBeInTheDocument();
    expect(within(dialog).getByLabelText("What happened")).toHaveValue("The toll");
  });
});

describe("Changing a party, as the GM (#1667)", () => {
  it("renames it and says where its home is", async () => {
    parties.updateParty.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Change this party" }));
    const dialog = await screen.findByRole("dialog", { name: "Change The Lowmoor Irregulars" });
    const name = within(dialog).getByLabelText(/^Name/);
    await userEvent.clear(name);
    await userEvent.type(name, "The Lowmoor Regulars");
    await userEvent.click(within(dialog).getByRole("button", { name: "Take off Kettlebridge" }));
    // The campaign's first party stays.
    expect(within(dialog).queryByRole("button", { name: "Delete the party" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(parties.updateParty).toHaveBeenCalledWith("c-1", "p-main", { name: "The Lowmoor Regulars", home_entry_id: null, lore_entry_id: null }),
    );
  });

  it("deletes one nobody has been in, after asking", async () => {
    parties.deleteParty.mockResolvedValue(null);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "The Tuesday Watch" }));
    await userEvent.click(screen.getByRole("button", { name: "Change this party" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete the party" }));
    const sure = await screen.findByRole("dialog", { name: "Delete The Tuesday Watch?" });
    expect(parties.deleteParty).not.toHaveBeenCalled();
    parties.fetchParties.mockResolvedValue([MAIN]);
    await userEvent.click(within(sure).getByRole("button", { name: "Delete the party" }));
    await waitFor(() => expect(parties.deleteParty).toHaveBeenCalledWith("c-1", "p-watch"));
    expect(await screen.findByRole("heading", { name: "The Lowmoor Irregulars" })).toBeInTheDocument();
  });

  it("keeps the record of one somebody has been in", async () => {
    parties.fetchParties.mockResolvedValue([MAIN, { ...WATCH, members: [member("m-9", WREN, { current: false })] }]);
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "The Tuesday Watch" }));
    await userEvent.click(screen.getByRole("button", { name: "Change this party" }));
    await userEvent.click(await screen.findByRole("button", { name: "Delete the party" }));
    expect(screen.queryByRole("dialog", { name: "Delete The Tuesday Watch?" })).not.toBeInTheDocument();
    expect(screen.getByText("Someone has been in this party, so its record stays.")).toBeInTheDocument();
  });

  it("corrects someone's place in it, and puts back someone who left", async () => {
    parties.updatePartyMember.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Change Wren Halloway" }));
    const dialog = await screen.findByRole("dialog", { name: "Wren Halloway in the party" });
    await userEvent.selectOptions(within(dialog).getByLabelText("In the party as"), "Companion");
    await userEvent.selectOptions(within(dialog).getByLabelText("Joined in"), "Session 13");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() =>
      expect(parties.updatePartyMember).toHaveBeenCalledWith("c-1", "p-main", "m-2", { role: "companion", joined_session_id: "s-13", note: null }),
    );
    await userEvent.click(screen.getByRole("button", { name: "Put Bastian Crowe back" }));
    await waitFor(() => expect(parties.updatePartyMember).toHaveBeenLastCalledWith("c-1", "p-main", "m-3", { current: true }));
  });
});

describe("The party, as Priya on a phone", () => {
  beforeEach(() => {
    who.gm = false;
    who.user = { id: "u-priya" };
  });

  it("changes only her own lines, and adds nothing unless the campaign allows it (D6)", async () => {
    renderPage();
    expect(await screen.findByRole("button", { name: "Remove Brass split-key" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Rope, 50 ft" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Add something" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Change (this party|Ossian|Wren|The Tide)|Add an organization|standing|Put .* back/ })).not.toBeInTheDocument();
    expect(screen.getByText("Waiting for the GM")).toBeInTheDocument();
  });

  it("adds what she carries where the campaign allows it", async () => {
    other.fetchCampaign.mockResolvedValue({ id: "c-1", players_can_add_loot: true });
    renderPage();
    expect(await screen.findByRole("button", { name: "Add something" })).toBeInTheDocument();
    // D241: gold where the campaign allows it, XP never.
    expect(screen.getByRole("button", { name: "Add gold" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Award XP" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Remove .* XP$/ })).not.toBeInTheDocument();
  });

  it("offers a player edit and remove on her own waiting entries only", async () => {
    parties.fetchDowntime.mockResolvedValue({
      activities: [],
      entries: [
        { id: "d-1", character: OSSIAN, session_id: null, session_number: null, activity: "Earn Income", days: 1, note: null, status: "pending" },
        { id: "d-3", character: OSSIAN, session_id: null, session_number: null, activity: "Retrain", days: 1, note: null, status: "approved" },
        { id: "d-4", character: WREN, session_id: null, session_number: null, activity: "Research", days: 1, note: null, status: "pending" },
      ],
      totals: [],
    });
    renderPage();
    expect(await screen.findByRole("button", { name: "Edit Ossian Vale: Earn Income" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Remove Ossian Vale: Earn Income" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Edit Ossian Vale: Retrain" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Remove Wren Halloway: Research" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save and approve" })).not.toBeInTheDocument();
  });

  it("logs downtime for her own character, picking a Pathfinder activity (IS-218, IS-219)", async () => {
    parties.logDowntime.mockResolvedValue({});
    renderPage();
    await userEvent.click(await screen.findByRole("button", { name: "Log downtime" }));
    const dialog = await screen.findByRole("dialog", { name: "Logging downtime" });
    // One character of her own: no "Who" to choose.
    expect(within(dialog).queryByLabelText("Who")).not.toBeInTheDocument();
    await userEvent.selectOptions(within(dialog).getByLabelText("What they did"), "Retrain");
    await userEvent.clear(within(dialog).getByLabelText("Days"));
    await userEvent.type(within(dialog).getByLabelText("Days"), "3");
    await userEvent.click(within(dialog).getByRole("button", { name: "Log it" }));
    await waitFor(() =>
      expect(parties.logDowntime).toHaveBeenCalledWith(
        "c-1",
        expect.objectContaining({ character_id: "ch-ossian", activity: "Retrain", days: 3 }),
      ),
    );
  });
});

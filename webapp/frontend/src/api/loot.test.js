/**
 * Tests for the party loot ledger / XP / gold API client (#112).
 *
 * `request` itself is covered by client.test.js — here we only check that
 * each function builds the right path/method/body.
 */

import { request } from "./client.js";
import {
  createGold,
  createLoot,
  createXp,
  deleteGold,
  deleteLoot,
  deleteXp,
  fetchGold,
  fetchLedgerTotals,
  fetchLoot,
  fetchSessionGold,
  fetchSessionLoot,
  fetchSessionXp,
  fetchXp,
  transferLoot,
  updateLoot,
} from "./loot.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("loot API client", () => {
  // ── Loot ──────────────────────────────────────────────────────────────

  it("fetches a campaign's loot", () => {
    fetchLoot("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot", {});
  });

  it("creates a loot entry with the given body", () => {
    const data = { name: "Sword of Testing", qty: 1, holder_user_id: null };
    createLoot("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates a loot entry", () => {
    const data = { name: "Sword of Testing +1" };
    updateLoot("campaign-1", "loot-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot/loot-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("transfers a loot entry to a member", () => {
    transferLoot("campaign-1", "loot-1", "user-2");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot/loot-1/transfer", {
      method: "POST",
      body: JSON.stringify({ holder_user_id: "user-2" }),
    });
  });

  it("transfers a loot entry back to the party pool with null", () => {
    transferLoot("campaign-1", "loot-1", null);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot/loot-1/transfer", {
      method: "POST",
      body: JSON.stringify({ holder_user_id: null }),
    });
  });

  it("deletes a loot entry", () => {
    deleteLoot("campaign-1", "loot-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot/loot-1", {
      method: "DELETE",
    });
  });

  // ── XP ────────────────────────────────────────────────────────────────

  it("fetches a campaign's XP awards", () => {
    fetchXp("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/xp", {});
  });

  it("creates a party-scope XP award", () => {
    const data = { amount: 300, scope: "party", note: "Cleared the dungeon" };
    createXp("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/xp", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("deletes an XP award", () => {
    deleteXp("campaign-1", "xp-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/xp/xp-1", {
      method: "DELETE",
    });
  });

  // ── Gold ──────────────────────────────────────────────────────────────

  it("fetches a campaign's gold ledger", () => {
    fetchGold("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/gold", {});
  });

  it("creates a gold entry with the amount passed through as-is", () => {
    const data = { amount: "150", currency: "gp", description: "Sold gems" };
    createGold("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/gold", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("creates a debit gold entry (negative string amount)", () => {
    const data = { amount: "-40.5", description: "Bought rations" };
    createGold("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/gold", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("deletes a gold entry", () => {
    deleteGold("campaign-1", "gold-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/gold/gold-1", {
      method: "DELETE",
    });
  });

  // ── Totals ────────────────────────────────────────────────────────────

  it("fetches ledger totals", () => {
    fetchLedgerTotals("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/loot-totals", {});
  });

  // ── Session-scoped reads ──────────────────────────────────────────────

  it("fetches a session's loot", () => {
    fetchSessionLoot("session-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/loot", {});
  });

  it("fetches a session's XP awards", () => {
    fetchSessionXp("session-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/xp", {});
  });

  it("fetches a session's gold entries", () => {
    fetchSessionGold("session-1");
    expect(request).toHaveBeenCalledWith("/api/sessions/session-1/gold", {});
  });
});

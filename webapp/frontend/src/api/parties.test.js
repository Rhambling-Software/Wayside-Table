/**
 * Tests for the party API client (#734). `request` itself is covered by
 * client.test.js — here we only check that each function builds the right
 * path/method/body.
 */

import { request } from "./client.js";
import {
  addPartyMember,
  approveDowntime,
  createParty,
  deleteDowntime,
  deleteParty,
  deleteReputation,
  fetchDowntime,
  fetchParties,
  fetchReputation,
  leavePartyMember,
  logDowntime,
  recordReputation,
  restoreDowntime,
  restoreReputation,
  updateDowntime,
  updateParty,
  updatePartyMember,
  updateReputation,
} from "./parties.js";

vi.mock("./client.js", () => ({
  request: vi.fn(),
}));

beforeEach(() => {
  vi.clearAllMocks();
});

describe("parties API client", () => {
  // ── Parties ───────────────────────────────────────────────────────────

  it("fetches a campaign's parties", () => {
    fetchParties("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/parties", {});
  });

  it("creates a party", () => {
    const data = { name: "The Amberwake Crew" };
    createParty("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/parties", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates a party", () => {
    const data = { name: "New name" };
    updateParty("campaign-1", "party-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/parties/party-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("deletes a party", () => {
    deleteParty("campaign-1", "party-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/parties/party-1", {
      method: "DELETE",
    });
  });

  it("adds a member to a party", () => {
    const data = { character_id: "char-1", role: "member" };
    addPartyMember("campaign-1", "party-1", data);
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/parties/party-1/members",
      { method: "POST", body: JSON.stringify(data) },
    );
  });

  it("updates a party member", () => {
    const data = { role: "companion" };
    updatePartyMember("campaign-1", "party-1", "member-1", data);
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/parties/party-1/members/member-1",
      { method: "PATCH", body: JSON.stringify(data) },
    );
  });

  it("logs a member leaving, with why", () => {
    const data = { reason: "retired", session_id: "session-1" };
    leavePartyMember("campaign-1", "party-1", "member-1", data);
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/parties/party-1/members/member-1/leave",
      { method: "POST", body: JSON.stringify(data) },
    );
  });

  // ── Reputation ────────────────────────────────────────────────────────

  it("fetches reputation for the whole campaign", () => {
    fetchReputation("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/reputation", {});
  });

  it("fetches reputation scoped to a party", () => {
    fetchReputation("campaign-1", { partyId: "party-1" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/reputation?party_id=party-1",
      {},
    );
  });

  it("records a reputation change", () => {
    const data = { org_entry_id: "org-1", level_position: 3 };
    recordReputation("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/reputation", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates a reputation change", () => {
    const data = { note: "Saved the ferry" };
    updateReputation("campaign-1", "change-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/reputation/change-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("deletes a reputation change", () => {
    deleteReputation("campaign-1", "change-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/reputation/change-1", {
      method: "DELETE",
    });
  });

  it("restores a deleted reputation change", () => {
    restoreReputation("campaign-1", "change-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/reputation/change-1/restore",
      { method: "POST" },
    );
  });

  // ── Downtime ──────────────────────────────────────────────────────────

  it("fetches downtime for the whole campaign", () => {
    fetchDowntime("campaign-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/downtime", {});
  });

  it("fetches downtime scoped to a session", () => {
    fetchDowntime("campaign-1", { sessionId: "session-1" });
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/downtime?session_id=session-1",
      {},
    );
  });

  it("logs downtime", () => {
    const data = { character_id: "char-1", activity: "Crafting", days: 3 };
    logDowntime("campaign-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/downtime", {
      method: "POST",
      body: JSON.stringify(data),
    });
  });

  it("updates downtime", () => {
    const data = { days: 4 };
    updateDowntime("campaign-1", "entry-1", data);
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/downtime/entry-1", {
      method: "PATCH",
      body: JSON.stringify(data),
    });
  });

  it("approves downtime", () => {
    approveDowntime("campaign-1", "entry-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/downtime/entry-1/approve",
      { method: "POST" },
    );
  });

  it("deletes downtime", () => {
    deleteDowntime("campaign-1", "entry-1");
    expect(request).toHaveBeenCalledWith("/api/campaigns/campaign-1/downtime/entry-1", {
      method: "DELETE",
    });
  });

  it("restores deleted downtime", () => {
    restoreDowntime("campaign-1", "entry-1");
    expect(request).toHaveBeenCalledWith(
      "/api/campaigns/campaign-1/downtime/entry-1/restore",
      { method: "POST" },
    );
  });
});

import { agoText, defaultAudience, filterOf, queryOf, rosterFromMembers, typeChip } from "./talk.js";
import { MEMBERS } from "./testData.js";

const NOW = Date.parse("2026-09-26T12:00:00Z");
const ago = (ms) => new Date(NOW - ms).toISOString();

describe("typeChip", () => {
  it("says every kind and state in words", () => {
    expect(typeChip({ kind: "question", state: "open" }).label).toBe("Question");
    expect(typeChip({ kind: "question", state: "answered" }).label).toBe("Answered");
    expect(typeChip({ kind: "rumour", state: "open" }).label).toBe("Rumour");
    expect(typeChip({ kind: "rumour", state: "confirmed" }).label).toBe("Rumour · confirmed");
    expect(typeChip({ kind: "rumour", state: "denied" }).label).toBe("Rumour · denied");
    expect(typeChip({ kind: "discussion", state: "open" }).label).toBe("Discussion");
  });
});

describe("the filters", () => {
  it("read the address, keeping only what the server answers", () => {
    expect(filterOf("?kind=rumour&state=open")).toBe("rumours");
    expect(queryOf("?kind=rumour&state=open&x=1")).toEqual({ kind: "rumour", state: "open" });
    expect(queryOf("?kind=nonsense")).toEqual({});
    expect(filterOf("")).toBe("all");
  });
});

describe("agoText", () => {
  it("says when the way a forum does", () => {
    expect(agoText(ago(20_000), NOW)).toBe("just now");
    expect(agoText(ago(20 * 60_000), NOW)).toBe("20 minutes ago");
    expect(agoText(ago(3 * 3_600_000), NOW)).toBe("3 hours ago");
  });
});

describe("the roster and the default audience", () => {
  it("names the GMs, the players with who they play, and who is outside the party", () => {
    const r = rosterFromMembers(MEMBERS, "u-priya");
    expect(r.me).toEqual({ user_id: "u-priya", name: "Priya" });
    expect(r.gms).toEqual([{ user_id: "u-dana", name: "Dana" }]);
    expect(r.players.find((p) => p.name === "Marcus").character.name).toBe("Wren Halloway");
    expect(r.characters.map((c) => c.name)).toContain("Bastian Crowe");
    expect(r.total).toBe(4);
  });

  it("never counts the GM as outside the party — every player here has a character (T10(b))", () => {
    const r = rosterFromMembers(MEMBERS, "u-priya");
    expect(r.outsideParty).toEqual([]);
  });

  it("names a player between characters as outside the party, never a GM", () => {
    const between = MEMBERS.map((m) => (m.user_id === "u-marcus" ? { ...m, characters: [] } : m));
    const r = rosterFromMembers(between, "u-priya");
    expect(r.outsideParty).toEqual(["Marcus"]);
  });

  it("starts a player at just them and the GMs, and a GM at the table (CAMP-19)", () => {
    const r = rosterFromMembers(MEMBERS, "u-priya");
    expect(defaultAudience(r, false)).toMatchObject({ kind: "mine", user: { user_id: "u-priya" } });
    expect(defaultAudience(r, true).kind).toBe("table");
  });
});

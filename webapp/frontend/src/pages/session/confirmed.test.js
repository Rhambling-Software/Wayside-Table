/**
 * A confirmed session, read one way (#730): the lead, at risk, and what
 * "just confirmed" counts. The reader is in Chicago; "now" is fixed.
 */

import {
  atRiskBody,
  atRiskTitle,
  carriedOver,
  carriedWords,
  confirmedLead,
  tallyWords,
} from "./confirmed.js";
import { daysAway } from "./sessionText.js";
import { MON, NOW, RSVPS, confirmedSession, rsvpsFrom } from "./testData.js";

process.env.TZ = "America/Chicago";

describe("how far off a day is", () => {
  it("counts the reader's calendar days, not 24-hour blocks", () => {
    // Sunday 11 PM → Monday 8 PM is "tomorrow", though under a day away.
    expect(daysAway(MON, Date.parse("2026-09-21T04:00:00Z"))).toBe("tomorrow");
    expect(daysAway(MON, Date.parse("2026-09-21T18:00:00Z"))).toBe("today");
    expect(daysAway(MON, NOW)).toBe("in five days");
    expect(daysAway(MON, Date.parse(MON) + 86_400_000 * 2)).toBeNull();
  });
});

describe("the lead", () => {
  it("says the day, how far off, and the answers there are", () => {
    expect(confirmedLead(confirmedSession(), RSVPS, NOW)).toBe(
      "Monday, in five days. Three in, one maybe.",
    );
    expect(tallyWords(rsvpsFrom({ "u-priya": "yes", "u-marcus": "maybe", "u-ines": "no" }))).toBe(
      "One in, one maybe, one out.",
    );
    expect(tallyWords(rsvpsFrom({ "u-dana": "yes" }))).toBe("Nobody has answered yet.");
  });

  it("never says nobody has answered beside a GM who has, and says nothing with no players", () => {
    const gmOnly = rsvpsFrom({ "u-dana": "yes" });
    // The reader is the GM, who has answered; players have not.
    expect(tallyWords(gmOnly, "u-dana")).toBe("No players have answered yet.");
    expect(confirmedLead(confirmedSession(), gmOnly, NOW, "u-dana")).toBe(
      "Monday, in five days. No players have answered yet.",
    );
    // Someone else reading: players exist and none has answered.
    expect(tallyWords(gmOnly, "u-priya")).toBe("Nobody has answered yet.");
    // No players at all: no count, no "nobody" line.
    const alone = gmOnly.filter((r) => r.role === "gm");
    expect(tallyWords(alone, "u-dana")).toBe("");
    expect(confirmedLead(confirmedSession(), alone, NOW, "u-dana")).toBe("Monday, in five days.");
    expect(confirmedLead({ ...confirmedSession(), confirmed_time: null }, alone, NOW)).toBeNull();
  });

  it("waits for the roster before counting it", () => {
    expect(confirmedLead(confirmedSession(), null, NOW)).toBe("Monday, in five days.");
  });
});

describe("at risk", () => {
  it("is the GM's quorum, or the campaign's, and counts the yeses", () => {
    const detail = { likely_attendance: 2, quorum_min_players: 4 };
    expect(atRiskTitle(detail, true)).toBe("At risk — below the four you set");
    expect(atRiskTitle(detail, false)).toBe("At risk — below the four this campaign needs");
    expect(atRiskBody(rsvpsFrom({ "u-priya": "yes" }))).toBe(
      "One has said yes. Nothing has been cancelled and nobody has to do anything.",
    );
    expect(atRiskBody(rsvpsFrom({}))).toMatch(/^Nobody has said yes yet\./);
  });
});

describe("just confirmed (D50)", () => {
  const fromPencilled = confirmedSession({
    scheduling_mode: "tentative",
    updated_at: "2026-09-16T15:00:00Z",
  });

  it("counts the players' answers given before it was confirmed", () => {
    const roster = rsvpsFrom({ "u-dana": "yes", "u-priya": "yes", "u-tomas": "no" }, "2026-09-15T00:00:00Z");
    expect(carriedOver(fromPencilled, roster, NOW)).toBe(2);
    expect(carriedWords(2)).toBe(
      "The two answers you had while it was pencilled in carry over. Everyone else is asked now.",
    );
  });

  it("counts nothing for a session that was voted on or set, or confirmed days ago", () => {
    const roster = rsvpsFrom({ "u-priya": "yes" }, "2026-09-15T00:00:00Z");
    expect(carriedOver(confirmedSession({ updated_at: "2026-09-16T15:00:00Z" }), roster, NOW)).toBe(0);
    expect(
      carriedOver({ ...fromPencilled, updated_at: "2026-09-12T00:00:00Z" }, roster, NOW),
    ).toBe(0);
  });
});

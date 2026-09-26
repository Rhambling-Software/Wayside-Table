import { carriedFrom, clearsIn, pinLine, spanWords, tallyLine, unpinWords } from "./prepText.js";
import { sheetFor } from "./LegacyPlanning.jsx";

const S14 = { id: "s-14", number: 14 };
const ref = (number) => ({ session_id: `s-${number}`, number, title: null });

describe("the header's tally", () => {
  it("counts who is coming and names a maybe and an out (the drawing's tally)", () => {
    const roster = [
      { role: "gm", display_name: "Dana", status: "yes" },
      { role: "player", display_name: "Ana", status: "yes" },
      { role: "player", display_name: "Bo", status: "yes" },
      { role: "player", display_name: "Cy", character_name: "Brother Tam", status: "yes" },
      { role: "player", display_name: "Dee", character_name: "Nix", status: "maybe" },
      { role: "player", display_name: "Eve", character_name: "Sister Quill", status: "no" },
    ];
    expect(tallyLine(roster)).toBe("3 coming · Nix maybe · Sister Quill is out");
  });

  it("says nothing before anybody has answered", () => {
    expect(tallyLine([{ role: "player", display_name: "Ana", status: null }])).toBeNull();
    expect(tallyLine(null)).toBeNull();
  });

  it("counts rather than names past two", () => {
    const maybes = ["A", "B", "C"].map((n) => ({ role: "player", display_name: n, status: "maybe" }));
    expect(tallyLine(maybes)).toBe("3 maybe");
  });
});

describe("a pin, in words (D39)", () => {
  it("says where a carried pin came from, and where it stopped", () => {
    expect(carriedFrom({ start: ref(11), end: null })).toBe("Carried from Session 11");
    expect(carriedFrom({ start: ref(8), end: ref(11) })).toBe("Carried from Session 8 · pinned until Session 11");
  });

  it("says what an item's pin does, where the GM is looking when they press it", () => {
    expect(pinLine({ pinned: true }, S14)).toBe("Pinned · carries to Session 15 and on");
    expect(pinLine(null, S14)).toBeNull();
  });

  it("says what Unpin kept and what it stopped", () => {
    expect(unpinWords("Pike", ref(11), S14)).toEqual({
      title: "Unpinned Pike",
      body: "Pike stays on Sessions 11 to 14 and will not be carried to Session 15.",
    });
    expect(spanWords(ref(14), S14)).toBe("Session 14");
  });
});

describe("clearing", () => {
  const now = Date.parse("2026-09-24T12:00:00Z");
  it("counts the days a run has left", () => {
    expect(clearsIn("2026-10-23T12:00:00Z", now)).toBe("clears in 29 days");
    expect(clearsIn("2026-09-25T10:00:00Z", now)).toBe("clears tomorrow");
    expect(clearsIn(null, now)).toBeNull();
  });
});

describe("old /planning links (P1)", () => {
  it("send a session's plan or beats, or the session alone, to its sheet", () => {
    expect(sheetFor("?tool=session_prep&session=s-14")).toBe("/sessions/s-14/prep#p-plan");
    expect(sheetFor("?session=s-14&tool=beats")).toBe("/sessions/s-14/prep#p-beats");
    expect(sheetFor("?session=s-14")).toBe("/sessions/s-14/prep");
  });

  it("open a margin tool's drawer on the sheet, or on the next one (PR-013)", () => {
    expect(sheetFor("?tool=names&session=s-14")).toBe("/sessions/s-14/prep?tool=names");
    expect(sheetFor("?tool=series_titles&session=s-14")).toBe("/sessions/s-14/prep?tool=series_titles");
    expect(sheetFor("?tool=rumor", "c-1")).toBe("/campaigns/c-1/prep?tool=rumor");
  });

  it("leave a bare bookmark, and the editors that have not moved, where they were", () => {
    expect(sheetFor("")).toBeNull();
    expect(sheetFor("?tool=arcs&session=s-14")).toBeNull();
    expect(sheetFor("?tool=threads", "c-1")).toBeNull();
    expect(sheetFor("?tool=session_prep", "c-1")).toBeNull();
  });
});

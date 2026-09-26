import { NOTE_VERSION_WORDS, noteVersionWord, quickNoteWhere, sessionLabel } from "./vocabulary.js";

describe("sessionLabel (#760, D86)", () => {
  it("names a session by its number", () => {
    expect(sessionLabel({ number: 14, title: "The Amberwake Council" })).toBe("Session 14");
  });

  it("reads a number of 0 as a number, not as a missing one", () => {
    // No session is ever numbered 0, but `!number` is the bug this guards.
    expect(sessionLabel({ number: 0, title: "The Salt Marshal" })).toBe("Session 0");
  });

  it("falls back to the title only when there is no number", () => {
    // An old cached response from before the number existed.
    expect(sessionLabel({ title: "The Salt Marshal" })).toBe("The Salt Marshal");
    expect(sessionLabel({ number: null, title: "The Salt Marshal" })).toBe("The Salt Marshal");
  });

  it("says Session when it has nothing else to go on", () => {
    expect(sessionLabel({ number: null, title: "" })).toBe("Session");
    expect(sessionLabel(null)).toBe("Session");
    expect(sessionLabel(undefined)).toBe("Session");
  });
});

describe("a note version's word (D97, IS-381)", () => {
  it("has a word for every source the server keeps, the quick note included", () => {
    // app.models.session_note.NOTE_VERSION_SOURCES
    for (const source of ["edit", "put_back", "legacy", "migrated", "moved", "quick_note"]) {
      expect(NOTE_VERSION_WORDS[source]).toEqual(expect.any(String));
    }
    expect(noteVersionWord("quick_note")).toBe("Quick notes at the table");
  });

  it("calls a source it does not know an edit, rather than showing the key", () => {
    expect(noteVersionWord("scribble")).toBe("An edit");
  });
});

describe("where the quick note keeps a GM's lines (D112)", () => {
  it("is the GMs' notes for the session, by its number", () => {
    expect(quickNoteWhere({ number: 14, title: "The coast road" })).toBe("Kept in the GMs’ notes for Session 14.");
  });
});

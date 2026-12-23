/**
 * The sheet's autosave rules (D40), without a page: what is dirty, what a save
 * sends, and what a read from another window does to what is on screen.
 */

import {
  dirtyFields,
  initialSheet,
  parseBeats,
  planToText,
  saveBody,
  serializeBeats,
  sheetReducer,
  shownPlan,
  textToPlan,
  valuesOf,
} from "./sheetState.js";

const SHEET = {
  session: { id: "s-14", number: 14 },
  want: "Get them to Kettlebridge.",
  beat_notes: "The coast road\nSallow Reach ferry",
  plan: null,
  plan_drafted_at: null,
  version: 3,
};

const run = (...actions) => actions.reduce(sheetReducer, initialSheet);
const loaded = (sheet = SHEET) => ({ type: "loaded", sheet });
const edit = (field, value) => ({ type: "edit", field, value });

describe("beats", () => {
  it("reads one beat a line, without the markers an old editor typed", () => {
    expect(parseBeats("- The coast road\n\n2. Sallow Reach\n* Kettlebridge  ")).toEqual([
      "The coast road",
      "Sallow Reach",
      "Kettlebridge",
    ]);
    expect(parseBeats(null)).toEqual([]);
  });

  it("writes them back one a line, and an empty beat is not a beat", () => {
    expect(serializeBeats(["The coast road", "  ", "Sallow Reach "])).toBe("The coast road\nSallow Reach");
  });
});

describe("the plan, edited one part a line", () => {
  const PLAN = {
    strong_start: "The fog lifts.",
    scenes: [{ text: "The coast road.", shelf_card_id: "card-1", on_shelf: true }],
    secrets: [{ text: "The mark is the assay office's.", shelf_card_id: null, on_shelf: false }],
    npcs: [
      { name: "Odile Marsh", note: "the surveyor", lore_entry_id: "lore-1", shelf_card_id: null, on_shelf: false },
    ],
    loose_ends: ["Who left the camp?"],
  };

  it("turns into five texts and back, keeping each part's card", () => {
    const text = planToText(PLAN);
    expect(text.npcs).toBe("Odile Marsh — the surveyor");
    const back = textToPlan({ ...text, scenes: "The coast road, in fog." }, PLAN);
    expect(back.scenes).toEqual([{ text: "The coast road, in fog.", shelf_card_id: "card-1" }]);
    expect(back.npcs[0]).toEqual({
      name: "Odile Marsh",
      note: "the surveyor",
      lore_entry_id: "lore-1",
      shelf_card_id: null,
    });
    expect(back.loose_ends).toEqual(["Who left the camp?"]);
  });

  it("lets a renamed NPC lose the article that had the old name", () => {
    const back = textToPlan({ ...planToText(PLAN), npcs: "Aldous Pellow — the clerk" }, PLAN);
    expect(back.npcs[0].lore_entry_id).toBeNull();
    expect(back.npcs[0].note).toBe("the clerk");
  });

  describe("when a line is taken out, added or moved (#1752)", () => {
    const LONG = {
      ...PLAN,
      scenes: [
        { text: "The coast road.", shelf_card_id: "card-1", on_shelf: true },
        { text: "The ferry.", shelf_card_id: "card-2", on_shelf: false },
        { text: "The camp.", shelf_card_id: null, on_shelf: false },
      ],
      npcs: [
        { name: "Odile Marsh", note: "the surveyor", lore_entry_id: "lore-1", shelf_card_id: "card-3", on_shelf: true },
        { name: "Aldous Pellow", note: "the clerk", lore_entry_id: "lore-2", shelf_card_id: null, on_shelf: false },
      ],
    };
    const cards = (scenes) => textToPlan({ ...planToText(LONG), scenes }, LONG).scenes.map((s) => s.shelf_card_id);

    it("leaves every other part its own card", () => {
      expect(cards("The ferry.\nThe camp.")).toEqual(["card-2", null]);
      expect(cards("Fog.\nThe coast road.\nThe ferry.\nThe camp.")).toEqual([null, "card-1", "card-2", null]);
      expect(cards("The camp.\nThe ferry.\nThe coast road.")).toEqual([null, "card-2", "card-1"]);
    });

    it("gives a card to one part only", () => {
      expect(cards("The coast road.\nThe coast road.\nThe ferry.\nThe camp.")).toEqual(["card-1", null, "card-2", null]);
    });

    it("leaves the next NPC its own article and card", () => {
      const [aldous] = textToPlan({ ...planToText(LONG), npcs: "Aldous Pellow — the clerk" }, LONG).npcs;
      expect(aldous).toEqual({ name: "Aldous Pellow", note: "the clerk", lore_entry_id: "lore-2", shelf_card_id: null });
    });

    it("draws what is left with its own shelf state", () => {
      const shown = shownPlan({ ...planToText(LONG), scenes: "The ferry.\nThe camp.", npcs: "Aldous Pellow" }, LONG);
      expect(shown.scenes.map((s) => s.on_shelf)).toEqual([false, false]);
      expect(shown.npcs[0].on_shelf).toBe(false);
    });
  });

  it("draws an edit with the server's shelf state, part by part", () => {
    const shown = shownPlan(planToText(PLAN), PLAN);
    expect(shown.scenes[0].on_shelf).toBe(true);
    expect(shown.secrets[0].on_shelf).toBe(false);
  });
});

describe("saving", () => {
  it("has nothing to save until something is typed", () => {
    const s = run(loaded());
    expect(dirtyFields(s)).toEqual([]);
    expect(valuesOf(s).beats).toEqual(["The coast road", "Sallow Reach ferry"]);
  });

  it("sends only what was typed, on the version it was typed on", () => {
    const s = run(loaded(), edit("beats", ["The coast road", "Kettlebridge", ""]));
    expect(saveBody(s)).toEqual({ expected_version: 3, beat_notes: "The coast road\nKettlebridge" });
  });

  it("names the draft a plan edit was made on", () => {
    const sheet = { ...SHEET, plan: { strong_start: "x", scenes: [], secrets: [], npcs: [], loose_ends: [] }, plan_drafted_at: "2026-09-24T08:31:00Z" };
    const s = run(loaded(sheet), edit("plan", { ...planToText(sheet.plan), strong_start: "y" }));
    const body = saveBody(s);
    expect(body.plan.strong_start).toBe("y");
    expect(body.plan_drafted_at).toBe("2026-09-24T08:31:00Z");
  });

  it("keeps what was typed after a save, and is clean once it lands", () => {
    const typed = run(loaded(), edit("want", "Dusk."), { type: "saveStart" });
    const saved = sheetReducer(typed, {
      type: "saveOk",
      sheet: { ...SHEET, want: "Dusk.", version: 4 },
      counts: { want: 1 },
    });
    expect(dirtyFields(saved)).toEqual([]);
    expect(saved.base.version).toBe(4);
    expect(valuesOf(saved).want).toBe("Dusk.");
  });

  it("stays dirty for typing that happened while the save was on the wire", () => {
    const s = run(loaded(), edit("want", "D"), { type: "saveStart" }, edit("want", "Dusk"));
    const saved = sheetReducer(s, { type: "saveOk", sheet: { ...SHEET, version: 4 }, counts: { want: 1 } });
    expect(dirtyFields(saved)).toEqual(["want"]);
    expect(saveBody(saved)).toEqual({ expected_version: 4, want: "Dusk" });
  });
});

describe("another window", () => {
  const theirs = { ...SHEET, want: "Theirs.", version: 4, updated_at: "2026-09-24T08:40:00Z" };

  it("is taken silently when nothing here is waiting to save (PR-068)", () => {
    const s = sheetReducer(run(loaded()), { type: "fresh", sheet: theirs, writes: 0 });
    expect(s.save).toBe("idle");
    expect(valuesOf(s).want).toBe("Theirs.");
    expect(s.base.version).toBe(4);
  });

  it("stops and asks when something here is (D40)", () => {
    const s = sheetReducer(run(loaded(), edit("want", "Mine.")), { type: "fresh", sheet: theirs, writes: 0 });
    expect(s.save).toBe("conflict");
    expect(valuesOf(s).want).toBe("Mine.");
  });

  it("ignores a read that began before a save", () => {
    const s = run(loaded(), edit("want", "Mine."), { type: "saveStart" });
    expect(sheetReducer(s, { type: "fresh", sheet: theirs, writes: 0 })).toBe(s);
  });

  it("Keep mine saves again on the other window's version", () => {
    const s = run(
      loaded(),
      edit("want", "Mine."),
      { type: "saveStart" },
      { type: "saveConflict", current: theirs, detail: "changed" },
      { type: "keepMine" },
    );
    expect(s.save).toBe("idle");
    expect(saveBody(s)).toEqual({ expected_version: 4, want: "Mine." });
  });

  it("Use the other window's takes theirs, and leaves nothing to save", () => {
    const s = run(
      loaded(),
      edit("want", "Mine."),
      { type: "saveStart" },
      { type: "saveConflict", current: theirs, detail: "changed" },
      { type: "useTheirs" },
    );
    expect(dirtyFields(s)).toEqual([]);
    expect(valuesOf(s).want).toBe("Theirs.");
  });

  it("drops a saved edit of the plan when a new draft lands", () => {
    const sheet = { ...SHEET, plan: { strong_start: "old", scenes: [], secrets: [], npcs: [], loose_ends: [] } };
    const typed = run(loaded(sheet), edit("plan", { ...planToText(sheet.plan), strong_start: "mine" }), {
      type: "saveStart",
    });
    const saved = sheetReducer(typed, { type: "saveOk", sheet: { ...sheet, version: 4 }, counts: { plan: 1 } });
    const drafted = { ...sheet, version: 4, plan: { ...sheet.plan, strong_start: "new" }, plan_drafted_at: "2026-09-24T09:00:00Z" };
    const s = sheetReducer(saved, { type: "fresh", sheet: drafted, writes: saved.writes });
    expect(valuesOf(s).plan.strong_start).toBe("new");
  });

  it("asks when a draft lands on an edit of the plan not yet saved", () => {
    const sheet = { ...SHEET, plan: { strong_start: "old", scenes: [], secrets: [], npcs: [], loose_ends: [] } };
    const typed = run(loaded(sheet), edit("plan", { ...planToText(sheet.plan), strong_start: "mine" }));
    const s = sheetReducer(typed, {
      type: "fresh",
      sheet: { ...sheet, plan_drafted_at: "2026-09-24T09:00:00Z" },
      writes: 0,
    });
    expect(s.save).toBe("conflict");
    expect(s.conflict.detail).toMatch(/new draft of the plan/);
  });
});

describe("loading", () => {
  it("tells a GM-only refusal from a missing session and a failure", () => {
    expect(sheetReducer(initialSheet, { type: "loadFailed", status: 403 }).status).toBe("blocked");
    expect(sheetReducer(initialSheet, { type: "loadFailed", status: 404 }).status).toBe("missing");
    expect(sheetReducer(initialSheet, { type: "loadFailed", status: 500 }).status).toBe("error");
  });
});

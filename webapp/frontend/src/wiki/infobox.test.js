import { describe, expect, it } from "vitest";
import { afterRowsChange, changeKindFacts, composeFacts, dismissedLabels, infoboxRows, withArticle } from "./infobox.js";
import { draftFrom, incompleteRows, rowsOnWire, savePayload } from "./editorText.js";

const KNOWN = { value: "Session 3 · The drowned bell", source: "sessions", href: "/sessions/s3" };

describe("infoboxRows", () => {
  it("walks the suggested labels, taking the stored value over the known one", () => {
    const rows = infoboxRows({
      entry_type: "npc",
      pronouns: null,
      sidebar_fields: [
        { id: "a", label: "role", value: "Captain" },
        { id: "b", label: "Status", value: "" },
        { id: "c", label: "Odd one", value: "Kept" },
      ],
      facts: {
        suggested: [
          { label: "Role" },
          { label: "Status" },
          { label: "First met", known: KNOWN },
          { label: "Home" },
        ],
      },
    });
    expect(rows.map((r) => [r.label, r.text])).toEqual([
      ["role", "Captain"],
      ["First met", KNOWN.value],
      ["Odd one", "Kept"],
    ]);
    expect(rows[1].href).toBe("/sessions/s3");
    expect(rows[1].gm).toBe(false);
  });

  it("puts pronouns first on a person, a player character or a deity, and not elsewhere", () => {
    for (const t of ["npc", "player_character", "deity"]) {
      expect(infoboxRows({ entry_type: t, pronouns: "she/her", sidebar_fields: [] })[0].label).toBe("Pronouns");
    }
    expect(infoboxRows({ entry_type: "location", pronouns: "it", sidebar_fields: [] })).toEqual([]);
  });

  it("marks a stored row for GMs only", () => {
    const [row] = infoboxRows({ entry_type: "npc", sidebar_fields: [{ id: "a", label: "True allegiance", value: "x", audience: { kind: "gm" } }] });
    expect(row.gm).toBe(true);
  });

  it("is empty for a page with no facts and no suggestions", () => {
    expect(infoboxRows({ entry_type: "npc" })).toEqual([]);
  });
});

describe("the editor's rows", () => {
  const suggested = [{ label: "Role" }, { label: "Home" }, { label: "First met", known: KNOWN }];

  it("orders stored rows by the suggestion, adds empty rows, then the rest", () => {
    const rows = composeFacts([{ id: "x", label: "Odd", value: "1" }, { id: "h", label: "home", value: "Kettlebridge" }], suggested);
    expect(rows.map((r) => r.label)).toEqual(["Role", "home", "First met", "Odd"]);
    expect(rows[2]._known).toEqual(KNOWN);
    expect(rows[1].id).toBe("h");
  });

  it("does not save an untouched suggestion and is not blocked by it", () => {
    const rows = composeFacts([], suggested);
    expect(rowsOnWire(rows, ["label", "value"])).toEqual([]);
    expect(incompleteRows(rows, [])).toEqual([]);
  });

  it("still flags a renamed suggestion with no value, as today", () => {
    const rows = composeFacts([], suggested).map((r, i) => (i === 0 ? { ...r, label: "Job" } : r));
    expect(incompleteRows(rows, [])).toEqual(["fact"]);
  });

  it("dismisses the label of a removed or renamed suggestion", () => {
    const rows = composeFacts([], suggested);
    const afterRemove = afterRowsChange(rows, rows.slice(1), []);
    expect(afterRemove).toEqual(["Role"]);
    const renamed = rows.map((r, i) => (i === 1 ? { ...r, label: "Hometown", value: "x" } : r));
    expect(dismissedLabels({ factsDismissed: afterRemove, sidebarFields: renamed })).toEqual(["Role", "Home"]);
  });

  it("sends facts_dismissed only when it changed, and the caption and map with the page", () => {
    const entry = { id: "e", version_id: "v1", entry_type: "npc", title: "T", text: "", sidebar_fields: [], facts: { suggested, dismissed: [] }, image_caption: "Old" };
    const draft = draftFrom(entry);
    expect(savePayload({ entry, draft, isGm: true })).toBeNull();
    const body = savePayload({
      entry,
      draft: { ...draft, imageCaption: "New", pictureKind: "map", imageMapId: "m1", sidebarFields: draft.sidebarFields.slice(1), factsDismissed: ["Role"] },
      isGm: true,
    });
    expect(body).toEqual({ base_version_id: "v1", image_caption: "New", image_map_id: "m1", facts_dismissed: ["Role"] });
  });

  it("clears the map when the picture is chosen instead", () => {
    const entry = { id: "e", version_id: "v1", entry_type: "npc", title: "T", text: "", sidebar_fields: [], image_map: { id: "m1", name: "Coast" } };
    const draft = { ...draftFrom(entry), pictureKind: "pic" };
    expect(savePayload({ entry, draft, isGm: true }).image_map_id).toBeNull();
  });
});

describe("changeKindFacts", () => {
  it("keeps every filled row, drops the old empty suggestions, adds the new ones under a divider", () => {
    const oldRows = composeFacts([{ id: "a", label: "Role", value: "Market town" }], [{ label: "Role" }, { label: "Ancestry" }]);
    const { rows, added } = changeKindFacts(oldRows, [{ label: "Region" }, { label: "Role" }, { label: "Size" }], "Settlement");
    expect(rows.map((r) => r.label)).toEqual(["Role", "Region", "Size"]);
    expect(rows[0].value).toBe("Market town");
    expect(rows[1]._split).toBe("Settlement");
    expect(added).toBe(2);
  });
});

describe("withArticle", () => {
  it("chooses a or an by how the word is said", () => {
    expect(withArticle("NPC")).toBe("an NPC");
    expect(withArticle("Settlement")).toBe("a Settlement");
    expect(withArticle("Organization")).toBe("an Organization");
    expect(withArticle("Player Character")).toBe("a Player Character");
  });
});

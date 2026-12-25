import { changedFields, landSave, landWhole } from "./landSave.js";

describe("landSave (#1682)", () => {
  it("takes the server's value for a field nobody touched", () => {
    const sent = { name: " Vale ", note: "" };
    expect(landSave(sent, sent, { name: "Vale", note: "" })).toEqual({ name: "Vale", note: "" });
  });

  it("keeps what was typed while the save was on its way", () => {
    const sent = { name: "Vale", days: [1, 2] };
    expect(landSave({ name: "Vale of", days: [1, 2] }, sent, { name: "Vale", days: [1] })).toEqual({
      name: "Vale of",
      days: [1],
    });
  });

  it("does the same for a whole list", () => {
    expect(landWhole([1], [1], [1, 9])).toEqual([1, 9]);
    expect(landWhole([1, 2], [1], [1, 9])).toEqual([1, 2]);
  });
});

describe("changedFields (#1633)", () => {
  it("sends what differs, lists and nothing-to-something included, and no more", () => {
    const saved = { name: "Vale", days: [1, 2], quorum: null };
    expect(changedFields(saved, { name: "Vale", days: [1, 2], quorum: 4 })).toEqual({ quorum: 4 });
    expect(changedFields(saved, { name: "Vale", days: [1], quorum: null })).toEqual({ days: [1] });
    // A field the form had no reason to send before, sent now to empty it.
    expect(changedFields(saved, { days: [1, 2], retention: null })).toEqual({ retention: null });
  });
});

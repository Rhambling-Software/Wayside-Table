import { landSave, landWhole } from "./landSave.js";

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

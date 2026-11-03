import { displayTitle } from "./cardKinds.js";

const card = (extra = {}) => ({ snapshot: { title: "Goblin" }, ...extra });

describe("displayTitle (D318)", () => {
  it("numbers the second and later copies", () => {
    expect(displayTitle(card({ copy_number: 2 }))).toBe("Goblin 2");
    expect(displayTitle(card({ copy_number: 3 }))).toBe("Goblin 3");
  });
  it("leaves copy 1 and a card without a number plain", () => {
    expect(displayTitle(card({ copy_number: 1 }))).toBe("Goblin");
    expect(displayTitle(card())).toBe("Goblin");
  });
});

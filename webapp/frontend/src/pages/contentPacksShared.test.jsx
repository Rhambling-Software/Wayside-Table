import { describe, expect, it } from "vitest";
import { plural, versionLabel } from "./contentPacksShared.jsx";

// Admin → Content packs read "9 ancestrys" and "vpf2e-8.6.1" (#1302).
describe("a pack's labels", () => {
  it("makes a consonant-and-y word plural with -ies, and leaves the rest as they were", () => {
    expect(plural(9, "ancestry")).toBe("9 ancestries");
    expect(plural(1, "ancestry")).toBe("1 ancestry");
    expect(plural(3, "day")).toBe("3 days");
    expect(plural(2, "class")).toBe("2 classes");
    expect(plural(5, "spell")).toBe("5 spells");
  });

  it("puts a v before a bare version number only", () => {
    expect(versionLabel("8.6.1")).toBe("v8.6.1");
    expect(versionLabel(2)).toBe("v2");
    expect(versionLabel("pf2e-8.6.1")).toBe("pf2e-8.6.1");
    expect(versionLabel("v2026-10-17")).toBe("v2026-10-17");
  });
});

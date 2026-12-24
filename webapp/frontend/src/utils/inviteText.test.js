import { describe, expect, it } from "vitest";
import { describeExpiry, describeUses, inviteUrl } from "./inviteText.js";

const NOW = Date.parse("2026-09-13T12:00:00Z");
const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const DAY = 24 * HOUR;
const at = (ms) => new Date(NOW + ms).toISOString();

describe("inviteUrl", () => {
  it("is the whole address, ready to paste", () => {
    expect(inviteUrl("ABC123")).toBe(`${window.location.origin}/join/ABC123`);
  });
});

describe("describeExpiry", () => {
  it.each([
    [3 * DAY + 5, "expires in 3 days"],
    [DAY + 5, "expires in 1 day"],
    [5 * HOUR + 5, "expires in 5 hours"],
    [90_000, "expires in 1 minute"],
    [30_000, "expires in under a minute"],
    [-1, "expired"],
  ])("%i ms from now reads “%s”", (ms, words) => {
    expect(describeExpiry(at(ms), NOW)).toBe(words);
  });

  it("says when a link never expires", () => {
    expect(describeExpiry(null, NOW)).toBe("never expires");
  });
});

describe("describeUses", () => {
  it("counts against a limit, or says there is none", () => {
    expect(describeUses({ use_count: 2, max_uses: 5 })).toBe("2 of 5 used");
    expect(describeUses({ use_count: 3, max_uses: null })).toBe("3 used · no limit");
  });
});

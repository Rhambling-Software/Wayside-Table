import { gap } from "./when.js";

const NOW = Date.parse("2026-12-25T12:00:00Z");
const at = (d, h, m) => gap(new Date(NOW + ((d * 24 + h) * 60 + m) * 60_000).toISOString(), NOW);

it("says the two largest units that are not zero, and only those (#1764)", () => {
  expect(at(4, 22, 5)).toBe("4 days, 22 hours");
  expect(at(4, 0, 30)).toBe("4 days");
  expect(at(0, 3, 0)).toBe("3 hours");
  expect(at(0, 1, 1)).toBe("1 hour, 1 minute");
  expect(at(0, 0, 9)).toBe("9 minutes");
  expect(at(0, 0, 0)).toBeNull();
});

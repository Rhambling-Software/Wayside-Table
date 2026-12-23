import { sameService } from "./sameService.js";

// The same cases as `same_service_address` in the backend.
it.each([
  ["", null, true],
  ["https://a.example/v1", "https://a.example", true],
  ["https://a.example/v1", "https://A.example:443/v2", true],
  ["https://a.example", "http://a.example", false],
  ["https://a.example", "https://a.example:8443", false],
  ["https://a.example", "https://b.example", false],
  ["https://a.example", "", false],
  ["not an address", "not an address", true],
  ["not an address", "another", false],
])("%j and %j", (one, other, same) => {
  expect(sameService(one, other)).toBe(same);
});

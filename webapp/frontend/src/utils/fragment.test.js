import { fragmentId } from "./fragment.js";

it("reads a fragment, and one that can't be read is taken as it stands", () => {
  expect(fragmentId("#the%20coast")).toBe("the coast");
  expect(fragmentId("#50%")).toBe("50%");
  expect(fragmentId("")).toBe("");
  expect(fragmentId(undefined)).toBe("");
});

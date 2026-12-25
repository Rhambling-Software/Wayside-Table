import { newId } from "./newId.js";

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

afterEach(() => vi.unstubAllGlobals());

it("is a UUID, on an https page and on one that is not", () => {
  expect(newId()).toMatch(UUID);
  const real = globalThis.crypto;
  vi.stubGlobal("crypto", { getRandomValues: (a) => real.getRandomValues(a) });
  expect(newId()).toMatch(UUID);
  expect(newId()).not.toBe(newId());
});

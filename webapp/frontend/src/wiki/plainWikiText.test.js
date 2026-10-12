// plainWikiText: the shared cases (the server runs the same file in
// backend/tests/test_wiki_plain_text.py), read by a path relative to the
// repository layout like sheets/conformance.test.js.
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { plainWikiText } from "./plainWikiText.js";

const FILE = resolve(
  dirname(fileURLToPath(import.meta.url)),
  "../../../backend/app/sheets/conformance/wiki_plain/cases.json",
);
const CASES = JSON.parse(readFileSync(FILE, "utf-8")).cases;

describe("plainWikiText", () => {
  it("has shared cases to run", () => {
    expect(CASES.length).toBeGreaterThan(5);
  });

  it.each(CASES.map((c) => [c.name, c]))("shared case: %s", (_name, c) => {
    expect(plainWikiText(c.text)).toBe(c.expect);
  });

  it("reads null and undefined as empty", () => {
    expect(plainWikiText(null)).toBe("");
    expect(plainWikiText(undefined)).toBe("");
  });

  it("the owner's recap reads as prose", () => {
    const out = plainWikiText(
      "The undercroft stair under [[The sea wall|the sea wall]] ended at the gate the [[The Tidewatch Ledger|ledger]] calls the first",
    );
    expect(out).toBe("The undercroft stair under the sea wall ended at the gate the ledger calls the first");
  });
});
